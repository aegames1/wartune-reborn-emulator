"""Move ordinary collection quest fallback drops off final bosses.

Hexed Staff: PawnTempInfos 2143 (Morrigan's Avenger) uses skill 40111,
"Hexed Priest A". Both captured casters drop one staff per kill, two per
rewarded clear. Quest 680 names campaigns but no enemies: place its three
materials on normal encounters rather than treating them as boss trophies.
All quantities are emulator policy, not captured official probabilities.

Revision ID: 0161
Revises: 0160
"""

from __future__ import annotations

import json
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0161"
down_revision = "0160"
branch_labels = None
depends_on = None

CONTENTS = sa.table("campaign_contents", sa.column("campaign_id"), sa.column("data"))

# campaign: (item, old boss, old count, new encounter/count pairs)
MOVES = {
    1107: [(2100014, "127204", 4, (("127202", 1), ("127203", 1)))],
    1202: [(2100019, "131304", 1, (("131302", 1),))],
    1203: [
        (2100020, "133204", 1, (("133202", 1),)),
        (2100020, "134204", 1, (("134202", 1),)),
    ],
    1204: [(2100021, "135204", 1, (("135202", 1),))],
}


def move_drops(data: dict[str, Any], campaign: int, reverse: bool = False) -> None:
    drops = data["drops"]
    nodes = {str(n["campDataId"]): n for m in data["maps"].values() for n in m["nodes"]}
    for item, boss, count, ordinary in MOVES[campaign]:
        old = ((boss, count),)
        for key, _ in ordinary:
            if key not in data["battles"] or nodes[key]["masterType"] != 42:
                raise RuntimeError(f"Expected ordinary encounter {key}")
        if boss not in data["battles"] or nodes[boss]["masterType"] != 41:
            raise RuntimeError(f"Expected final boss {boss}")
        if campaign == 1107:
            for key, qty in ordinary:
                actual = sum(
                    int(u["side"]) == 2 and int(u["tempId"]) == 2143
                    for u in data["battles"][key]["soldiers"]
                )
                if actual != qty:
                    raise RuntimeError(f"Unexpected priest count in encounter {key}")
        source, target = (ordinary, old) if reverse else (old, ordinary)
        # Validate the exact source rows and refuse to overwrite an existing drop.
        for key, qty in source:
            rows = [d for d in drops.get(key, []) if int(d[0]) == item]
            if rows != [[item, qty, 1.0]]:
                raise RuntimeError(f"Unexpected quest drop {campaign}/{key}/{item}: {rows}")
        for key, _ in target:
            if any(int(d[0]) == item for d in drops.get(key, [])):
                raise RuntimeError(f"Quest drop already exists at {campaign}/{key}/{item}")
        for key, _ in source:
            drops[key] = [d for d in drops[key] if int(d[0]) != item]
            if not drops[key]:
                del drops[key]
        for key, qty in target:
            drops.setdefault(key, []).append([item, qty, 1.0])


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
