"""Add the Legendary Summoner's Kit (2131023) to the existing card loot pools.

ItemTempInfos.Description specifies epic/legendary cards; the 80/20 weights
are an approximation consistent with migration 0138, not captured odds.

Revision ID: 0159
Revises: 0158
"""

from __future__ import annotations

import json
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0159"
down_revision = "0158"
branch_labels = None
depends_on = None

KIT = "2131023"
POOL = [[4, 80], [5, 20]]
SOURCE_KEY = "summoner_kits.2131023"
SOURCE = "ItemTempInfos.Description 2131023; 80/20 TODO(inventado), consistent with 0138"


def _update(conn: sa.Connection, remove: bool = False) -> None:
    table = sa.table("game_settings", sa.column("key"), sa.column("value"))
    row = conn.execute(sa.select(table.c.value).where(table.c.key == "taxas")).first()
    if row is None:
        return  # taxas.DEFAULTS covers a missing settings row
    data: dict[str, Any] = dict(row[0] if isinstance(row[0], dict) else json.loads(row[0]))
    sources = data.setdefault("source", {})
    kits = data.setdefault("summoner_kits", {
        "2131016": [[1, 80], [2, 20]],
        "2131017": [[2, 80], [3, 20]],
        "2131018": [[3, 80], [4, 20]],
    })
    if remove:
        if sources.get(SOURCE_KEY) == SOURCE:
            kits.pop(KIT, None)
            sources.pop(SOURCE_KEY, None)
    elif KIT not in kits:
        kits[KIT] = POOL
        sources[SOURCE_KEY] = SOURCE
    conn.execute(table.update().where(table.c.key == "taxas").values(value=json.dumps(data)))


def upgrade() -> None:
    _update(op.get_bind())


def downgrade() -> None:
    _update(op.get_bind(), remove=True)
