"""Persistent Mystery Shop points and credit for historical purchases.

The 1:20 and 10-per-refresh defaults are from historical Wartune documentation,
not confirmed by a capture of this specific client.
https://wartune.fandom.com/wiki/Mystery_Shop

Revision ID: 0157
Revises: 0156
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0157"
down_revision = "0156"
branch_labels = None
depends_on = None

DEFAULTS = {"mystery_balens_per_point": 20, "mystery_refresh_points": 10}
SOURCE = "Historical Wartune Wiki Mystery Shop; exact client version unconfirmed"


def _settings(conn: sa.Connection, remove: bool = False) -> dict[str, Any]:
    table = sa.table("game_settings", sa.column("key"), sa.column("value"))
    row = conn.execute(sa.select(table.c.value).where(table.c.key == "taxas")).first()
    if row is None:
        return DEFAULTS.copy()
    data = dict(row[0] if isinstance(row[0], dict) else json.loads(row[0]))
    sources = data.setdefault("source", {})
    for key, value in DEFAULTS.items():
        if remove:
            data.pop(key, None)
            sources.pop(key, None)
        else:
            data.setdefault(key, value)
            sources.setdefault(key, SOURCE)
    conn.execute(table.update().where(table.c.key == "taxas").values(value=json.dumps(data)))
    return data


def upgrade() -> None:
    with op.batch_alter_table("mystery_shops") as batch_op:
        batch_op.add_column(sa.Column("score", sa.Integer(), server_default="0", nullable=False))
    conn = op.get_bind()
    settings = _settings(conn)
    rate = max(1, int(settings["mystery_balens_per_point"]))
    refresh = max(0, int(settings["mystery_refresh_points"]))
    # Every previous paid refresh or random purchase created a mystery_shops row.
    # Round each purchase separately. No points for other shop purchases or GM credits.
    ledger = sa.table(
        "cash_ledger", sa.column("character_id"), sa.column("delta_point"),
        sa.column("delta_gift_token"), sa.column("reason"), sa.column("ref"),
    )
    balances: dict[int, int] = defaultdict(int)
    rows = conn.execute(sa.select(
        ledger.c.character_id, ledger.c.delta_point, ledger.c.delta_gift_token, ledger.c.ref,
    ).where(
        ledger.c.reason == "shop", ledger.c.ref.like("mystery:%"),
    ))
    for character_id, point, gift, ref in rows:
        if ref == "mystery:fresh":
            if point < 0 or gift < 0:
                balances[character_id] += refresh
        elif ref.removeprefix("mystery:").isdigit():
            balances[character_id] += max(0, -point) // rate
    shops = sa.table("mystery_shops", sa.column("character_id"), sa.column("score"))
    for character_id, score in balances.items():
        conn.execute(shops.update().where(shops.c.character_id == character_id).values(score=score))


def downgrade() -> None:
    _settings(op.get_bind(), remove=True)
    with op.batch_alter_table("mystery_shops") as batch_op:
        batch_op.drop_column("score")
