"""Restore Tank Trials Victory and Failure Chests from Turkish Flash rewards.

Revision ID: 0177
Revises: 0176
"""

from __future__ import annotations

import json
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "0177"
down_revision = "0176"
branch_labels = None
depends_on = None

KEY = "container_rewards.21310"


def _change(add: bool) -> None:
    definitions = json.loads(Path(__file__).with_name("0177_tank_chests.json").read_text(encoding="utf-8"))
    settings = sa.table("game_settings", sa.column("key"), sa.column("value"))
    bind = op.get_bind()
    current = bind.execute(sa.select(settings.c.value).where(settings.c.key == KEY)).scalar_one()
    bucket = json.loads(current)
    if add:
        # 0164 left both entries unresolved. Do not replace any unrelated boxes.
        for tid, definition in definitions.items():
            if tid in bucket:
                raise ValueError(f"Existing reward definition for {tid}; refusing to overwrite")
            bucket[tid] = definition
    else:
        for tid in definitions:
            bucket.pop(tid, None)
    value = json.dumps(bucket, separators=(",", ":"))
    if len(value.encode("utf-8")) > 65535:
        raise ValueError("Tank chest reward bucket exceeds TEXT capacity")
    bind.execute(settings.update().where(settings.c.key == KEY).values(value=value))


def upgrade() -> None:
    _change(True)


def downgrade() -> None:
    _change(False)
