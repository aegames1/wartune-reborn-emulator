"""Read-only reconstruction of final maps of the four pilot campaigns.

Uses captured same-campaign encounters, not Turkish coordinates (unavailable
for these maps). Exports complete before/after campaign documents for review.
"""
from __future__ import annotations

import argparse
import copy
import json
import sqlite3
from pathlib import Path

import gera_masmorras as gen

PILOT = ((1007, 1181, 1182, 1172), (1102, 1201, 1202, 1192),
         (1106, 1261, 1262, 1252), (1201, 1301, 1302, 1292))
PARTS = ("battles", "confirms", "wins", "drops", "chests", "portals",
         "plots", "switches", "maze_chests")
# Provisional quest policy: one item per matching enemy in mandatory battles.
QUESTS = {
    1007: [(2100006, {2072, 2073}, set(), 6)],
    1102: [(2100009, {2092}, {1091}, 10)],
    1106: [(2100012, set(), {1131}, 1), (2100013, {2131, 2132, 2133}, set(), 40)],
    1201: [(2100015, {2151}, set(), 15)],
}


def weight(b, pawns, heroes):
    return sum(u["side"] == 2 and u["tempId"] in ids
               for units, ids in ((b.get("soldiers", []), pawns),
                                  (b.get("heroes", []), heroes),
                                  ([u for wave in b.get("reinforce", []) for u in wave], pawns))
               for u in units)


def reconstruct(data, cid, first, mid, sibling, tiles):
    before = copy.deepcopy(data)
    if first not in data.get("reconstructed_layouts", {}) and str(first) not in data.get("reconstructed_layouts", {}):
        raise ValueError("Apply migration 0155 first")
    if mid not in data.get("inventado", []) or sibling in data.get("inventado", []):
        raise ValueError("Expected generated target and captured source")
    stage = next(s for s in data["stages"] if mid in s)
    if stage != [first, mid]:
        raise ValueError(f"Unexpected stage {stage}")
    old = data["maps"][str(mid)]
    captured = data["maps"][str(sibling)]
    entry = gen._retarget(copy.deepcopy(captured), sibling, mid)
    # Preserve target fog dimensions. Captured cards and encounter mechanics
    # otherwise take precedence; the target terrain audit follows below.
    if "fog" in old:
        entry["fog"] = copy.deepcopy(old["fog"])
    source_ids = {str(n["campDataId"]) for n in captured["nodes"]
                  if n["campDataId"] // 100 == sibling}
    new_ids = {str(mid * 100 + int(k) % 100) for k in source_ids}
    old_ids = {str(n["campDataId"]) for n in old["nodes"]}
    # Remove cross-map escort nodes: the reconstructed first map has no such
    # escort. Do not delete the real first-map node or its associated data.
    entry["nodes"] = [n for n in entry["nodes"] if str(n["campDataId"]) in new_ids]
    for n in entry["nodes"]:
        n["nodeId"] = n["campDataId"]
    for part in PARTS:
        section = data.get(part, {})
        copied = {str(mid * 100 + int(k) % 100): gen._retarget(copy.deepcopy(v), sibling, mid)
                  for k, v in section.items() if k in source_ids}
        for k in list(section):
            if str(k).isdigit() and int(k) // 100 == mid:
                del section[k]
        if copied:
            data.setdefault(part, {}).update(copied)
        if part == "battles":
            for b in copied.values():
                b.update(map=mid, mapTempId=mid)
                b["heroes"] = [h for h in b.get("heroes", []) if h["side"] != 1]
        if part == "confirms":
            for k, v in copied.items():
                v["confirm"]["nodeId"] = int(k)
    # A captured optional monster with no battle is not a working encounter.
    # Omit only if it has no group, unlock or incoming reference.
    for n in list(entry["nodes"]):
        key = str(n["campDataId"])
        if n["masterType"] in (41, 42) and n["state"] == 1 and key not in data["battles"]:
            if n["masterType"] == 41 or n["param3"] or n["param4"] or any(
                key in str(other.get(f, "")).split("|")
                for other in entry["nodes"] for f in ("nextNodeIds", "preNodeIds", "param3", "param4")
                if other is not n
            ):
                raise ValueError(f"Missing required battle {key}")
            print(f"  omitted unsupported optional encounter {key}: {n['nodeName']}")
            entry["nodes"].remove(n)
    ids = {n["campDataId"] for n in entry["nodes"]}
    for n in entry["nodes"]:
        fields = ["preNodeIds", "nextNodeIds"]
        if n["masterType"] == 42:
            fields += ["param3", "param4"]
        for f in fields:
            for x in str(n.get(f, "")).split("|"):
                if x and x != "0" and int(x.split(",")[0]) not in ids:
                    raise ValueError(f"Dangling {f} on {n['campDataId']}: {x}")
    battles = [b for k, b in data["battles"].items() if int(k) // 100 == mid]
    entry["army"] = {
        "hero": sorted({h["tempId"] for b in battles for h in b.get("heroes", [])}),
        "soldier": sorted({u["tempId"] for b in battles for u in b.get("soldiers", [])
                           if u["side"] == 2} | {u["tempId"] for b in battles
                           for wave in b.get("reinforce", []) for u in wave if u["side"] == 2}),
    }
    gen.repair_positions(entry, tiles)
    data["maps"][str(mid)] = entry
    data.setdefault("reconstructed_layouts", {})[str(mid)] = {
        "source": "Captured sibling layout; terrain adapted", "battle_source": sibling}
    # Recompute provisional quest rewards only on the reconstructed stage.
    # Keep captured sibling drops for unrelated items. Do not manufacture
    # authentic probabilities from incomplete source data.
    drops = data.setdefault("drops", {})
    keys = [str(n["campDataId"]) for m in stage for n in data["maps"][str(m)]["nodes"]
            if n["masterType"] in (41, 42) and n["state"] == 1
            and str(n["campDataId"]) in data["battles"]]
    bosses = [str(n["campDataId"]) for n in entry["nodes"]
              if n["masterType"] == 41 and str(n["campDataId"]) in data["battles"]]
    if not bosses:
        raise ValueError("Missing final boss")
    for item, pawns, heroes, required in QUESTS[cid]:
        for k in list(drops):
            if int(k) // 100 in stage:
                drops[k] = [r for r in drops[k] if int(r[0]) != item]
                if not drops[k]:
                    del drops[k]
        amounts = {k: weight(data["battles"][k], pawns, heroes) for k in keys}
        # Include optional fights where the specified enemy is actually present
        # (e.g. Daradon Lair), but never make them the only source if possible.
        for k, b in data["battles"].items():
            if int(k) // 100 in stage and k not in amounts:
                amounts[k] = weight(b, pawns, heroes)
        if not any(amounts.values()):
            amounts[bosses[-1]] = required
            print(f"  quest {item}: fallback to boss; no matching enemy")
        for k, count in amounts.items():
            if count:
                drops.setdefault(k, []).append([item, count, 1.0])
        print(f"  quest {item}: {sum(amounts.values())} potential drops (inferred)")
    # Report unrelated previous generated drops that were not present in the
    # captured counterpart; this is intentional, not evidence of official loot.
    old_other = {int(r[0]) for k, rows in before.get("drops", {}).items()
                 if int(k) // 100 == mid for r in rows} - {q[0] for q in QUESTS[cid]}
    new_other = {int(r[0]) for k, rows in drops.items() if int(k) // 100 == mid for r in rows}
    if old_other - new_other:
        print(f"  removed generated-only drop IDs: {sorted(old_other - new_other)}")
    return {"campaign": cid, "map": mid, "captured_sibling": sibling,
            "before": before, "after": data}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--maps", type=Path, required=True)
    p.add_argument("--db", type=Path, default=Path("data/wartune.db"))
    p.add_argument("--export", type=Path, required=True)
    args = p.parse_args()
    gen.MIRROR = args.maps
    patches = []
    with sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        files = {}
        for (raw,) in conn.execute(
            "SELECT n.attrs FROM template_nodes n JOIN template_nodes c "
            "ON n.parent_id = c.id WHERE c.tag = 'MapInfos'"
        ):
            row = json.loads(raw)
            files[int(row["Id"])] = int(row.get("MapFileId") or row["Id"])
        for cid, first, mid, sibling in PILOT:
            (raw,) = conn.execute("SELECT data FROM campaign_contents WHERE campaign_id = ?", (cid,)).fetchone()
            print(f"Campaign {cid}: {sibling} -> {mid}")
            patches.append(reconstruct(json.loads(raw), cid, first, mid, sibling,
                                       gen.walkable(files.get(mid, mid))))
    args.export.write_text(json.dumps(patches, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Exported {len(patches)} campaigns; database unchanged.")


if __name__ == "__main__":
    main()
