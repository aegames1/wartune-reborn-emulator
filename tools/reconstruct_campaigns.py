"""Reconstruct the first four generated solo maps using Turkish layout data.

The layout source is supplied locally; English encounter mechanics and formations
come from captured sibling maps in the database. No database writes occur.

Run from the repository root:
    uv run python tools/reconstruct_campaigns.py --source campaigns.json --maps /path/to/cdn/maps --export campaign_reconstruction.json

This pilot is deliberately restricted to maps with captured same-campaign
siblings. Missing encounters, reward behavior and formations are not claimed
to be official repeat-stage data.
"""
from __future__ import annotations

import argparse
import copy
import json
import sqlite3
from pathlib import Path

import gera_masmorras as gen

# campaign, target map, captured sibling
PILOT = ((1007, 1181, 1171), (1102, 1201, 1191),
         (1106, 1261, 1251), (1201, 1301, 1291))
PARTS = ("battles", "confirms", "wins", "drops", "chests", "portals", "plots", "switches", "maze_chests")
QUEST_ENEMIES = {
    2100006: ({2072, 2073}, set()),  # Hexed Armor
    2100009: ({2092}, {1091}),
    2100012: (set(), {1131}),
    2100013: ({2131, 2132, 2133}, set()),
    2100015: ({2151}, set()),
}


def map_parts(data, mid):
    return {part: {k: copy.deepcopy(v) for k, v in data.get(part, {}).items()
                   if str(k).isdigit() and int(k) // 100 == mid}
            for part in PARTS}


def enemy_ids(battle):
    return {s["tempId"] for s in battle.get("soldiers", []) if s["side"] == 2}


def hero_ids(battle):
    return {h["tempId"] for h in battle.get("heroes", []) if h["side"] == 2}


def convert(data, layout, cid, mid, sibling, tiles):
    if mid not in data.get("inventado", []) or sibling in data.get("inventado", []):
        raise ValueError("Expected an invented target and a captured source")
    old = data["maps"][str(mid)]
    captured = data["maps"][str(sibling)]
    if (layout["campaignId"], layout["mapId"]) != (cid, mid):
        raise ValueError("Source map ID mismatch")
    if layout["width"] != 2000 or layout["height"] != 2000:
        raise ValueError("Unsupported map dimensions")
    before = {"map": copy.deepcopy(old), "parts": map_parts(data, mid)}
    source_parts = map_parts(data, sibling)
    output = {part: {} for part in PARTS}
    # Captured siblings have matching encounter IDs modulo 100, and matching
    # object templates; fail closed on differences rather than guessing.
    models = {n["campDataId"] % 100: n for n in captured["nodes"]}
    entry = copy.deepcopy(old)
    entry["start"] = [layout["startX"], layout["startY"]]
    entry["nodes"] = []
    entry.pop("plot", None)
    raw_ids = {n["campDataId"] for n in layout["nodes"]}
    if len(raw_ids) != len(layout["nodes"]):
        raise ValueError("Duplicate layout node ID")
    for raw in layout["nodes"]:
        camp = raw["campDataId"]
        if camp // 100 != mid:
            raise ValueError(f"Wrong map prefix for {camp}")
        model = models.get(camp % 100)
        if model is None or (model["masterType"], model["sonType"]) != (raw["masterType"], raw["sonType"]):
            raise ValueError(f"No compatible captured node for {camp}")
        n = gen._retarget(copy.deepcopy(model), sibling, mid)
        n.update(nodeId=camp, campDataId=camp,
                 posX=raw["posX"], posY=raw["posY"], curX=raw["posX"], curY=raw["posY"],
                 fixX=raw["posX"] * gen.TILE + 9, fixY=raw["posY"] * gen.TILE + 9,
                 preNodeIds=raw["preNodes"], nextNodeIds=raw["nextNodes"])
        # Keep English interaction semantics, names, reward currencies and
        # spawn/hidden states from captures, but use Turkish monster groups.
        if n["masterType"] == 42:
            n.update(param3=raw["param3"], param4=raw["param4"], param5=raw["param5"])
        if model.get("resetX") or model.get("resetY"):
            n["resetX"] = n["posX"] + model["resetX"] - model["posX"]
            n["resetY"] = n["posY"] + model["resetY"] - model["posY"]
        entry["nodes"].append(n)
        oldkey, key = str(model["campDataId"]), str(camp)
        for part in ("battles", "confirms", "wins", "chests"):
            if oldkey not in source_parts[part]:
                continue
            value = gen._retarget(copy.deepcopy(source_parts[part][oldkey]), sibling, mid)
            if part == "battles":
                value.update(map=mid, mapTempId=mid)
                pawn = raw["enemyPawnTemplate"]
                if n["masterType"] == 42 and pawn not in enemy_ids(value):
                    raise ValueError(f"Captured formation does not contain intended pawn {pawn} for {camp}")
            if part == "confirms":
                value["confirm"]["nodeId"] = camp
            output[part][key] = value
        # A captured tomb can have a fight outcome without its own observed
        # formation. For this pilot, reuse the same campaign's 2071-containing
        # encounter explicitly, rather than allowing the interaction to fail.
        if cid == 1007 and camp == 118106 and key not in output["battles"]:
            b = copy.deepcopy(source_parts["battles"]["117103"])
            b.update(map=mid, mapTempId=mid)
            if raw["enemyPawnTemplate"] not in enemy_ids(b):
                raise ValueError("No matching tomb enemy in captured formation")
            output["battles"][key] = b

    portals = [n for n in entry["nodes"] if n["masterType"] == 62]
    destinations = list(before["parts"]["portals"].values())
    if len(portals) != 1 or len(destinations) != 1:
        raise ValueError("Pilot expects exactly one outgoing portal")
    output["portals"][str(portals[0]["campDataId"])] = destinations[0]
    regular = [n for n in entry["nodes"] if n["masterType"] == 42 and n["state"] == 1]
    regular_ids = {n["campDataId"] for n in regular}
    for n in regular:
        if str(n["campDataId"]) not in output["battles"]:
            raise ValueError(f"Missing battle for {n['campDataId']}")
        group = {int(x) for x in n["param3"].split("|") if x}
        actions = {int(x.split(",")[0]) for x in n["param4"].split("|") if x}
        if group != regular_ids or actions != {portals[0]["campDataId"]}:
            raise ValueError("Unexpected portal unlocking group")
    for n in entry["nodes"]:
        for field in ("preNodeIds", "nextNodeIds"):
            if any(int(x) not in raw_ids for x in str(n[field]).split("|") if x and x != "0"):
                raise ValueError(f"Dangling {field} on {n['campDataId']}")
        if n["masterType"] == 61 and n["param4"]:
            if any(int(x) not in raw_ids for x in n["param4"].split("|") if x):
                raise ValueError(f"Dangling chest dependency on {n['campDataId']}")

    # Preserve every existing drop row on this map, including post-0152
    # quest rewards. Prefer mandatory battles with the correct enemy identity.
    for key, rows in before["parts"]["drops"].items():
        for row in rows:
            pawns, heroes = QUEST_ENEMIES.get(int(row[0]), (set(), set()))
            candidates = sorted(str(n["campDataId"]) for n in regular)
            matching = [k for k in candidates if
                        enemy_ids(output["battles"][k]) & pawns or
                        hero_ids(output["battles"][k]) & heroes]
            candidates = matching or candidates
            destination = key if key in candidates else min(candidates, key=lambda k: (
                len(output["drops"].get(k, [])), int(k)))
            output["drops"].setdefault(destination, []).append(copy.deepcopy(row))

    # Keep the target fog and stage structure; list only actual imported enemies.
    entry["army"] = {
        "hero": sorted(set().union(*(hero_ids(b) for b in output["battles"].values()))),
        "soldier": sorted(set().union(*(enemy_ids(b) for b in output["battles"].values()))),
    }
    positions = {n["campDataId"]: (n["posX"], n["posY"]) for n in entry["nodes"]}
    start = entry["start"][:]
    gen.repair_positions(entry, tiles)
    if entry["start"] != start:
        print(f"  start adjusted {start} -> {entry['start']}")
    for n in entry["nodes"]:
        pos = n["posX"], n["posY"]
        if pos != positions[n["campDataId"]]:
            print(f"  terrain adjustment {n['campDataId']}: {positions[n['campDataId']]} -> {pos}")
    return {"campaign": cid, "map": mid, "captured_sibling": sibling,
            "before": before, "after": {"map": entry, "parts": output}}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--maps", type=Path, required=True)
    p.add_argument("--db", type=Path, default=Path("data/wartune.db"))
    p.add_argument("--export", type=Path, required=True)
    args = p.parse_args()
    layouts = {m["mapId"]: m for m in json.loads(args.source.read_text(encoding="utf-8-sig"))}
    gen.MIRROR = args.maps
    if not args.db.is_file():
        p.error(f"Database not found: {args.db}")
    with sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        map_files = {}
        for (raw,) in conn.execute(
            "SELECT n.attrs FROM template_nodes n JOIN template_nodes c "
            "ON n.parent_id = c.id WHERE c.tag = 'MapInfos'"
        ):
            row = json.loads(raw)
            map_files[int(row["Id"])] = int(row.get("MapFileId") or row["Id"])
        patches = []
        for cid, mid, sibling in PILOT:
            (raw,) = conn.execute("SELECT data FROM campaign_contents WHERE campaign_id = ?", (cid,)).fetchone()
            print(f"Reconstructing campaign {cid}, map {mid} from captured sibling {sibling}")
            patch = convert(json.loads(raw), layouts[mid], cid, mid, sibling,
                            gen.walkable(map_files.get(mid, mid)))
            patches.append(patch)
            print(f"  {len(patch['before']['map']['nodes'])} -> {len(patch['after']['map']['nodes'])} nodes; "
                  f"{len(patch['after']['parts']['battles'])} battles")
    args.export.write_text(json.dumps(patches, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Exported {len(patches)} map reconstructions to {args.export}; database unchanged.")


if __name__ == "__main__":
    main()
