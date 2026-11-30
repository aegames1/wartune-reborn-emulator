"""Regression tests for generated campaign visual migration."""
import copy
import importlib.util
import json
from pathlib import Path

import pytest

VERSIONS = Path(__file__).resolve().parents[2] / "src/wartune_server/persistence/migrations/versions"
SPEC = importlib.util.spec_from_file_location("campaign_visual_migration", VERSIONS / "0163_campaign_visuals.py")
assert SPEC is not None and SPEC.loader is not None
MIG = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MIG)


def load_seed(name):
    return json.loads((VERSIONS / name).read_text(encoding="utf-8"))


def test_visual_migration_roundtrip_all_generated_seeds():
    seeds = {}
    for name in ("0099_masmorras_geradas.json", "0101_masmorras_grupo_geradas.json",
                 "0102_torres.json", "0117_floresta_elemental.json"):
        seeds.update(load_seed(name))
    audit = json.loads(MIG.AUDIT.read_text(encoding="utf-8"))
    grouped = {}
    for row in audit["patches"]:
        grouped.setdefault(str(row[0]), []).append(row)
    assert len(audit["patches"]) == 444
    for cid, rows in grouped.items():
        original = seeds[cid]
        changed = copy.deepcopy(original)
        MIG.apply_patches(changed, rows)
        expected = copy.deepcopy(original)
        for _, mid, camp, master, _, _, sprite, _, name, *_ in rows:
            node = next(n for n in expected["maps"][str(mid)]["nodes"]
                        if n["campDataId"] == camp and n["masterType"] == master)
            node.update(sonType=sprite, nodeName=name)
        assert changed == expected
        MIG.apply_patches(changed, rows, reverse=True)
        assert changed == original


def test_tarnis_all_four_nodes_and_no_battle_changes():
    data = load_seed("0099_masmorras_geradas.json")["1202"]
    original = copy.deepcopy(data)
    rows = [r for r in json.loads(MIG.AUDIT.read_text(encoding="utf-8"))["patches"] if r[0] == 1202]
    MIG.apply_patches(data, rows)
    assert data["battles"] == original["battles"]
    assert data.get("drops") == original.get("drops")
    tarnis = [n for m in data["maps"].values() for n in m["nodes"] if n["heroTempId"] == 1161]
    assert len(tarnis) == 4
    assert {n["sonType"] for n in tarnis} == {2147}


def test_visual_migration_rejects_drift_without_partial_changes():
    data = load_seed("0099_masmorras_geradas.json")["1202"]
    rows = [r for r in json.loads(MIG.AUDIT.read_text(encoding="utf-8"))["patches"] if r[0] == 1202]
    _, mid, camp, master, *_ = rows[-1]
    next(n for n in data["maps"][str(mid)]["nodes"] if n["campDataId"] == camp and
         n["masterType"] == master)["sonType"] = -99
    original = copy.deepcopy(data)
    with pytest.raises(RuntimeError, match="Unexpected visuals"):
        MIG.apply_patches(data, rows)
    assert data == original
