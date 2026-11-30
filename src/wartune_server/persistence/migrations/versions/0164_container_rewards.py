"""Seed ID-based SonType 206 reward tables reconstructed from the English client.

Revision ID: 0164
Revises: 0163
"""

from __future__ import annotations

import json
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "0164"
down_revision = "0163"
branch_labels = None
depends_on = None

KEY = "container_rewards"


def upgrade() -> None:
    audit = json.loads(Path(__file__).with_name("0164_container_rewards.json").read_text(encoding="utf-8"))
    settings = sa.table("game_settings", sa.column("key"), sa.column("value"), sa.column("source"))
    # MySQL TEXT supports only 64 KiB. Keep each 100-ID bucket in its own row.
    buckets: dict[int, dict[str, object]] = {}
    for tid, definition in audit["catalog"].items():
        buckets.setdefault(int(tid) // 100, {})[tid] = definition
    rows = []
    for bucket, definitions in sorted(buckets.items()):
        value = json.dumps(definitions, separators=(",", ":"))
        if len(value.encode("utf-8")) > 65535:
            raise ValueError(f"Container reward bucket {bucket} exceeds TEXT capacity")
        rows.append({
            "key": f"{KEY}.{bucket}",
            "value": value,
            "source": audit["source"] + "; uniform weights/ranges are estimates where not disclosed",
        })
    op.bulk_insert(settings, rows)


def downgrade() -> None:
    settings = sa.table("game_settings", sa.column("key"))
    op.execute(settings.delete().where(settings.c.key.like(KEY + '.%')))
