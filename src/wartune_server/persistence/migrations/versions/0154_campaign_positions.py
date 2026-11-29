"""Repair unreachable and overlapping generated campaign nodes.

Coordinates were audited against the original client .titles collision data.
No CDN files are needed when applying this migration.

Revision ID: 0154
Revises: 0153
"""
from __future__ import annotations

import json
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "0154"
down_revision = "0153"
branch_labels = None
depends_on = None

CONTENTS = sa.table("campaign_contents", sa.column("campaign_id"), sa.column("data"))
PATCH = Path(__file__).with_name("0154_campaign_positions.json")


def apply_patches(data, patches, reverse=False):
    source, target = ("after", "before") if reverse else ("before", "after")
    for patch in patches:
        mid = patch["map"]
        if mid not in data.get("inventado", []):
            raise RuntimeError(f"Map {mid} is not marked as generated")
        entry = data["maps"][str(mid)]
        if "start" in patch:
            change = patch["start"]
            if entry["start"] != change[source]:
                raise RuntimeError(f"Unexpected start coordinates for map {mid}")
            entry["start"] = change[target]
        for change in patch["nodes"]:
            matches = [n for n in entry["nodes"] if n["campDataId"] == change["id"]]
            if len(matches) != 1:
                raise RuntimeError(f"Expected one node {change['id']} in map {mid}")
            node = matches[0]
            if any(node.get(k) != v for k, v in change[source].items()):
                raise RuntimeError(f"Unexpected coordinates for node {change['id']}")
            for k, v in change[target].items():
                if v is None:
                    node.pop(k, None)
                else:
                    node[k] = v


def _change(reverse=False):
    conn = op.get_bind()
    patches = json.loads(PATCH.read_text(encoding="utf-8"))
    grouped = {}
    for patch in patches:
        grouped.setdefault(patch["campaign"], []).append(patch)
    updates = []
    for cid, changes in grouped.items():
        raw = conn.execute(sa.select(CONTENTS.c.data).where(CONTENTS.c.campaign_id == cid)).scalar_one()
        data = json.loads(raw)
        apply_patches(data, changes, reverse)
        updates.append((cid, json.dumps(data, ensure_ascii=False)))
    for cid, raw in updates:
        conn.execute(CONTENTS.update().where(CONTENTS.c.campaign_id == cid).values(data=raw))


def upgrade():
    _change()


def downgrade():
    _change(reverse=True)
