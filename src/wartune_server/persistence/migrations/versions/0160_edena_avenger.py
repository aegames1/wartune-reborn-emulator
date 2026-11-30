"""Restore the optional Ibalize's Avenger encounter in Edena Village.

The node is captured in 0098 but its battle is missing. The boss stats and
skill lists are from GameHeroTemp 1132 and HeroAis 61412. Formation and EXP
are inferred from the captured Eletos and elite Wyvern encounters.

Revision ID: 0160
Revises: 0159
"""

from __future__ import annotations

import copy
import json

import sqlalchemy as sa
from alembic import op

revision = "0160"
down_revision = "0159"
branch_labels = None
depends_on = None

CONTENTS = sa.table("campaign_contents", sa.column("campaign_id"), sa.column("data"))
CAMPAIGN = 1106
AVENGER = "125204"
ELETOS = "125203"
SKILLS = [60141, 60147, 60141, 60144, 60141, 60141, 60146, 60141, 60141, 60147, 60144, 60146, 60141]


def restore(data: dict) -> None:
    node = next(n for n in data["maps"]["1252"]["nodes"] if str(n["campDataId"]) == AVENGER)
    if node["masterType"] != 42 or node["heroTempId"] != 1132:
        raise RuntimeError("Unexpected Ibalize's Avenger node")
    if AVENGER in data["battles"]:
        raise RuntimeError("Ibalize's Avenger battle already exists")
    # Use the same map's captured solo boss packet structure, not its enemy.
    battle = copy.deepcopy(data["battles"][ELETOS])
    boss = next(h for h in battle["heroes"] if h["side"] == 2)
    boss.update(tempId=1132, nickName=node["nodeName"], grade=27, res="boss006",
                maxHp=10230, initHp=10230, hp=10230, captain=2, skillId=list(SKILLS))
    battle["gpBonus"] = 1323  # captured elite Wyvern reward; exact Avenger EXP unknown
    data["battles"][AVENGER] = battle
    # No invented item drops, and no change to Eletos or the quest drops.


def _change(reverse: bool = False) -> None:
    conn = op.get_bind()
    raw = conn.execute(sa.select(CONTENTS.c.data).where(CONTENTS.c.campaign_id == CAMPAIGN)).scalar_one()
    data = json.loads(raw)
    if reverse:
        del data["battles"][AVENGER]
    else:
        restore(data)
    conn.execute(CONTENTS.update().where(CONTENTS.c.campaign_id == CAMPAIGN)
                 .values(data=json.dumps(data, ensure_ascii=False)))


def upgrade() -> None:
    _change()


def downgrade() -> None:
    _change(reverse=True)
