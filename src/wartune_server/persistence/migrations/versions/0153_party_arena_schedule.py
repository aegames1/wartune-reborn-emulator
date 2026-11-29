"""Correct the party arena schedule to match the Daily Events panel.

Revision ID: 0153
Revises: 0152
"""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op

revision = "0153"
down_revision = "0152"
branch_labels = None
depends_on = None

SETTINGS = sa.table("game_settings", sa.column("key"), sa.column("value"), sa.column("source"))
OLD = {"hours": [12], "duration": 3600}
NEW = {"hours": [12, 18], "duration": 7200}
OLD_SOURCE = "(visto) oficial_20261023-153200-1 #2231: abre às 12:00; (dedução) dura 1 hora"
NEW_SOURCE = "Daily Events panel: 12:00-14:00 and 18:00-20:00"


def _change(before: dict, after: dict, source: str) -> None:
    conn = op.get_bind()
    row = conn.execute(sa.select(SETTINGS.c.value).where(SETTINGS.c.key == "pvp_match")).scalar_one_or_none()
    if row is not None and json.loads(row) == before:
        conn.execute(
            SETTINGS.update().where(SETTINGS.c.key == "pvp_match").values(value=json.dumps(after), source=source)
        )


def upgrade() -> None:
    _change(OLD, NEW, NEW_SOURCE)


def downgrade() -> None:
    _change(NEW, OLD, OLD_SOURCE)
