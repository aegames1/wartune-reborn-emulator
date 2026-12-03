"""Restore elemental Sylph seal containers and Arcane Sylph Chest.

Revision ID: 0181
Revises: 0180
"""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op

revision = "0181"
down_revision = "0180"
branch_labels = None
depends_on = None

# English ItemTempInfos.008, .012 and .013: exact fixed rewards.
# The older tooltip calls Amazon "Amazon Queen"; the current seal is Amazon.
PACKS = {
    2060402: ((3062003, 1), (3064003, 1), (3066004, 1), (208023, 15)),
    2060404: ((3062001, 1),),  # Water -> Iris
    2060405: ((3064001, 1),),  # Wind -> Pan
    2060406: ((3061001, 1),),  # Fire -> Amazon
    2060408: ((3063001, 1),),  # Electro -> Eve
}
SOURCE = "English ItemTempInfos.008/.012/.013 descriptions and exact seal IDs"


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
                    "fixed": [[item, count, count] for item, count in options],
                    "pools": [],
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
