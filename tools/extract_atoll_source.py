"""Extract original Sylph Atoll rows from the local Turkish web archive.

Read-only; writes a small JSON evidence bundle for server-side reconstruction.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


FLOORS = {20001, 20002, 20003, 20004}


def rows(value: Any):
    if isinstance(value, dict):
        if {"Id", "CampaignId", "MasterType"} <= value.keys():
            yield value
        else:
            for child in value.values():
                yield from rows(child)
    elif isinstance(value, list):
        for child in value:
            yield from rows(child)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source", type=Path,
        default=Path(r"F:\wartune\LegendReborn-Paylasim\webroot_web\res\release\config"),
    )
    parser.add_argument("--output", type=Path, default=Path("atoll_source.json"))
    args = parser.parse_args()
    paths = [args.source] if args.source.is_file() else sorted(args.source.rglob("t_s_campaigndata*.json"))
    if not paths:
        parser.error(f"No t_s_campaigndata JSON at {args.source}")
    maps: dict[int, dict[int, dict]] = {mid: {} for mid in sorted(FLOORS)}
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        for row in rows(data):
            try:
                mid, node_id = int(row["CampaignId"]), int(row["Id"])
            except (TypeError, ValueError):
                continue
            if mid not in FLOORS:
                continue
            prior = maps[mid].get(node_id)
            if prior is not None and prior != row:
                parser.error(f"Conflicting rows for map {mid}, node {node_id}")
            maps[mid][node_id] = row
    result = {str(mid): list(nodes.values()) for mid, nodes in maps.items()}
    args.output.write_text(json.dumps({"sources": [str(p) for p in paths], "maps": result},
                                      ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for mid, nodes in maps.items():
        print(f"{mid}: {len(nodes)} nodes")
    print(f"Evidence: {args.output}")


if __name__ == "__main__":
    main()
