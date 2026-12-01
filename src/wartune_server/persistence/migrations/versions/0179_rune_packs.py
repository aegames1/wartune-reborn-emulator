"""Restore Holy and class-specific Rune Pack rewards.

Revision ID: 0179
Revises: 0178
"""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op

revision = "0179"
down_revision = "0178"
branch_labels = None
depends_on = None

# English ItemTempInfos: the reward items are the rune-learning runestones
# (3020003 Guardian, 3020004 Purge, 3020005 Purification), not rune EXP items.
# The descriptions specify one reward but do not disclose probabilities.
PACKS = {
    2060068: (3020003, 3020004, 3020005),  # Holy
    2131006: (3020005, 3020003),  # Archer
    2131007: (3020004, 3020003),  # Mage
    2131008: (3020005, 3020004),  # Knight
}
SOURCE = "English ItemTempInfos descriptions and rune-learning item IDs; equal weights estimated"


def _change(add: bool) -> None:
    settings = sa.table("game_settings", sa.column("key"), sa.column("value"))
    bind = op.get_bind()
    for shard in sorted({tid // 100 for tid in PACKS}):
        key = f"container_rewards.{shard}"
        current = bind.execute(sa.select(settings.c.value).where(settings.c.key == key)).scalar_one()
        bucket = json.loads(current)
        for tid, options in PACKS.items():
            if tid // 100 != shard:
                continue
            if add:
                if str(tid) in bucket:
                    raise ValueError(f"Existing reward definition for {tid}; refusing to overwrite")
                bucket[str(tid)] = {
                    "fixed": [],
                    "pools": [{"chance": [1, 1], "options": [[item, 1, 1, 1] for item in options]}],
                    "source": SOURCE,
                }
            else:
                bucket.pop(str(tid), None)
        value = json.dumps(bucket, separators=(",", ":"))
        if len(value.encode("utf-8")) > 65535:
            raise ValueError(f"Container reward bucket {shard} exceeds TEXT capacity")
        bind.execute(settings.update().where(settings.c.key == key).values(value=value))


def upgrade() -> None:
    _change(True)


def downgrade() -> None:
    _change(False)
