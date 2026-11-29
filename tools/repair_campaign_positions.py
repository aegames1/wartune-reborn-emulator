"""Audit/repair generated campaign positions in an existing SQLite database.

Run from the repository root with the server stopped:
    uv run python tools/repair_campaign_positions.py --maps /path/to/cdn/maps
    uv run python tools/repair_campaign_positions.py --maps /path/to/cdn/maps --apply

Dry run by default. Only maps marked inventado are changed. No rewards or
battle data are replaced. An apply creates a SQLite backup before writing.
"""
from __future__ import annotations

import argparse
import copy
import json
import sqlite3
from pathlib import Path

import gera_masmorras as gen


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--maps", required=True, type=Path)
    p.add_argument("--db", type=Path, default=Path("data/wartune.db"))
    p.add_argument("--apply", action="store_true")
    p.add_argument("--export", type=Path, help="Write a deterministic coordinate patch for migration 0154")
    args = p.parse_args()
    gen.MIRROR = args.maps
    if not args.db.is_file():
        p.error(f"Database not found: {args.db}")
    conn = sqlite3.connect(args.db)
    try:
        conn.execute("BEGIN IMMEDIATE" if args.apply else "BEGIN")
        map_files = {}
        for (raw,) in conn.execute(
            "SELECT n.attrs FROM template_nodes n JOIN template_nodes c "
            "ON n.parent_id = c.id WHERE c.tag = 'MapInfos'"
        ):
            row = json.loads(raw)
            map_files[int(row["Id"])] = int(row.get("MapFileId") or row["Id"])
        changes = []
        patches = []
        failures = []
        checked = changed_maps = 0
        for cid, raw in conn.execute("SELECT campaign_id, data FROM campaign_contents"):
            data = json.loads(raw)
            before = copy.deepcopy(data)
            for mid in data.get("inventado", []):
                mid = int(mid)
                entry = data["maps"][str(mid)]
                try:
                    tiles = gen.walkable(map_files.get(mid, mid))
                    gen.repair_positions(entry, tiles)
                except (OSError, ValueError, KeyError, IndexError) as exc:
                    failures.append(f"{cid}/{mid}: {exc}")
                    continue
                checked += 1
                old = before["maps"][str(mid)]
                if entry != old:
                    changed_maps += 1
                    patch = {"campaign": cid, "map": mid, "nodes": []}
                    if old["start"] != entry["start"]:
                        patch["start"] = {"before": old["start"], "after": entry["start"]}
                    patches.append(patch)
                    print(f"Campaign {cid}, map {mid}: start {old['start']} -> {entry['start']}")
                    for a, b in zip(old["nodes"], entry["nodes"]):
                        if a != b:
                            fields = ("posX", "posY", "curX", "curY", "fixX", "fixY", "resetX", "resetY")
                            keys = [k for k in fields if a.get(k) != b.get(k)]
                            patch["nodes"].append({"id": b["campDataId"],
                                "before": {k: a.get(k) for k in keys},
                                "after": {k: b.get(k) for k in keys}})
                            print(f"  {b['campDataId']} {b.get('nodeName', '')}: "
                                  f"({a['posX']}, {a['posY']}) -> ({b['posX']}, {b['posY']})")
            if data != before:
                changes.append((json.dumps(data, ensure_ascii=False), cid))
        print(f"Checked {checked} maps; {changed_maps} require changes; {len(failures)} failures.")
        for failure in failures:
            print(f"ERROR: {failure}")
        if failures:
            raise SystemExit("Audit incomplete; no changes written.")
        if args.export:
            args.export.write_text(json.dumps(sorted(patches, key=lambda x: (x["campaign"], x["map"])),
                                             indent=2) + "\n", encoding="utf-8")
            print(f"Exported {len(patches)} map patches to {args.export}")
        if args.apply and changes:
            # Separate reader avoids backing up from a connection with an active write transaction.
            backup = args.db.with_name(args.db.name + ".before-position-repair")
            if backup.exists():
                raise SystemExit(f"Backup already exists: {backup}; move it before applying again.")
            with sqlite3.connect(args.db) as source, sqlite3.connect(backup) as destination:
                source.backup(destination)
            conn.executemany("UPDATE campaign_contents SET data = ? WHERE campaign_id = ?", changes)
            conn.commit()
            print(f"Applied. Backup: {backup}")
        else:
            conn.rollback()
            print("No changes written.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
