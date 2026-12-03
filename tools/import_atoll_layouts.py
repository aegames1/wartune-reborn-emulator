"""Reconstruct Sylph Atoll from extract_atoll_source.py output.

Keep captured L1 nodes (including NPCs absent from the older archive).
Use original geometry and explicit portal links for all additional floors.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "src/wartune_server/content/petisland.json"
FLOORS = (20001, 20002, 20003, 20004)
BR = {75100: 26607, 75110: 190679, 75120: 839687}
BOSS_BR = 1181126


def convert(row):
    hero = int(row["Heros"].split(",")[0]) if row["Heros"] else -1
    x, y = row["Property1"], row["Property2"]
    kind = row["MasterType"]
    br = BOSS_BR if 5101 <= hero <= 5104 else BR.get(hero // 10 * 10, 0)
    return dict(
        nodeId=row["Id"], campDataId=row["Id"], nodeName=row["NodeName_en"],
        masterType=kind, sonType=row["SonType"], preNodeIds=str(row["PreNodeIds"]),
        nextNodeIds=str(row["NextNodeIds"]), state=8 if kind == 1003 else row["NodeState"],
        refreshSpeed=row["RefreshSpeed"], posX=x, posY=y, curX=x, curY=y,
        level=row["Level"], styleType=row["StyleType"], attackTypes=row["AttackTypes"],
        nameColor=row["NameColor"], sizeType=row["SizeType"], toward=row["Toward"],
        resource=row["Resource"], resetX=row["Property3"], resetY=row["Property4"],
        fixX=row["FixX"], fixY=row["FixY"], heroTempId=hero,
        handlerRange=row["HandlerRange"], fightCapaity=br,
        param1=int(row["Param1"]), param2=int(row["Param2"]),
        param3=str(row["Param3"]), param4=str(row["Param4"]), param5=str(row["Param5"]),
    )


def reconstruct(source, existing):
    maps = existing["maps"]
    index = {}
    for mid in FLOORS:
        rows = source["maps"][str(mid)]
        if not rows:
            raise ValueError(f"Missing floor {mid}")
        for row in rows:
            if row["CampaignId"] != mid or row["Id"] in index:
                raise ValueError(f"Invalid or duplicate node {row['Id']}")
            index[row["Id"]] = (mid, row)
    for mid in FLOORS:
        rows = source["maps"][str(mid)]
        captured = maps[str(mid)]["nodes"] if mid == 20001 else []
        by_id = {n["campDataId"]: n for n in captured}
        nodes = list(captured)
        patrols, portals = {}, {}
        for row in rows:
            nid = row["Id"]
            if nid not in by_id:
                node = convert(row)
                nodes.append(node)
                by_id[nid] = node
            node = by_id[nid]
            if node["masterType"] != row["MasterType"]:
                raise ValueError(f"Role mismatch {nid}")
            if row["MasterType"] == 171:
                [target] = row["MoveToNodeIds"]
                dest, landing = index[target]
                if dest == mid or landing["MasterType"] != 171:
                    raise ValueError(f"Invalid gate {nid} -> {target}")
                portals[str(nid)] = {"map": dest, "node": target,
                                     "pos": [landing["Property3"], landing["Property4"]]}
            if row["PatrolPos"] and row["MasterType"] == 91:
                patrols[str(nid)] = [list(map(int, p.split(","))) for p in row["PatrolPos"].split("|")]
        start = maps[str(mid)]["start"] if mid == 20001 else [
            rows[0]["Property3"], rows[0]["Property4"]
        ]
        maps[str(mid)] = {"start": start, "nodes": nodes, "portals": portals, "patrol_points": patrols}
    return existing


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("--output", type=Path, default=DEST)
    args = p.parse_args()
    result = reconstruct(json.loads(args.source.read_text(encoding="utf-8-sig")),
                         json.loads(DEST.read_text(encoding="utf-8")))
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for mid, data in result["maps"].items():
        print(f"{mid}: {len(data['nodes'])} nodes, {len(data['portals'])} gates")


if __name__ == "__main__":
    main()
