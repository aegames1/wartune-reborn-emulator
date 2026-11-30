"""Restore Materials for Revival (quest 680) drops to final bosses.

Each stage has one guaranteed trophy. The ordinary encounters in 0161
are not necessarily defeated in a clear. Keep the Hexed Staff changes.
The drop probabilities are emulator policy, not captured official rates.

Revision ID: 0162
Revises: 0161
"""

from __future__ import annotations

import json
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0162"
down_revision = "0161"
branch_labels = None
depends_on = None

CONTENTS = sa.table("campaign_contents", sa.column("campaign_id"), sa.column("data"))
# campaign: (item, ordinary encounter, final boss)
MOVES = {
    1202: [(2100019, "131302", "131304")],
    1203: [(2100020, "133202", "133204"), (2100020, "134202", "134204")],
    1204: [(2100021, "135202", "135204")],
}


def move_drops(data: dict[str, Any], campaign: int, reverse: bool = False) -> None:
    drops = data["drops"]
    nodes = {str(n["campDataId"]): n for m in data["maps"].values() for n in m["nodes"]}
    final_maps = {int(stage[-1]) for stage in data["stages"]}
    for item, ordinary, boss in MOVES[campaign]:
        if (boss not in data["battles"] or nodes[boss]["masterType"] != 41
                or int(boss) // 100 not in final_maps):
            raise RuntimeError(f"Expected final boss {campaign}/{boss}")
        if ordinary not in data["battles"] or nodes[ordinary]["masterType"] != 42:
            raise RuntimeError(f"Expected ordinary encounter {campaign}/{ordinary}")
        source, target = (boss, ordinary) if reverse else (ordinary, boss)
        rows = [d for d in drops.get(source, []) if int(d[0]) == item]
        if rows != [[item, 1, 1.0]]:
            raise RuntimeError(f"Unexpected quest drop {campaign}/{source}/{item}: {rows}")
        if any(int(d[0]) == item for d in drops.get(target, [])):
            raise RuntimeError(f"Quest drop already exists at {campaign}/{target}/{item}")
        drops[source] = [d for d in drops[source] if int(d[0]) != item]
        if not drops[source]:
            del drops[source]
        drops.setdefault(target, []).append([item, 1, 1.0])


def _change(reverse: bool = False) -> None:
    conn = op.get_bind()
    for campaign in MOVES:
        raw = conn.execute(sa.select(CONTENTS.c.data).where(CONTENTS.c.campaign_id == campaign)).scalar_one()
        data = json.loads(raw)
        move_drops(data, campaign, reverse)
        conn.execute(CONTENTS.update().where(CONTENTS.c.campaign_id == campaign)
                     .values(data=json.dumps(data, ensure_ascii=False)))


def upgrade() -> None:
    _change()


def downgrade() -> None:
    _change(reverse=True)
