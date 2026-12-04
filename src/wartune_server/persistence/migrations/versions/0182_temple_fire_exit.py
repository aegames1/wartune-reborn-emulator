"""Make the Temple of Fire exit accessible after both ghost fights.

Revision ID: 0182
Revises: 0181

The source exit (84,66) may be outside the accessible English terrain.
Use the second ghost's reachable tile and a standard forward portal sprite.
Keep the existing group gate, destination, battles and rewards.
"""
from __future__ import annotations

import copy
import json

import sqlalchemy as sa
from alembic import op

revision = "0182"
down_revision = "0181"
branch_labels = None
depends_on = None

BACKUP = "temple_fire_0182_backup"
CONTENTS = sa.table("campaign_contents", sa.column("campaign_id"), sa.column("data"))


def repair(data):
    out = copy.deepcopy(data)
    nodes = {n["campDataId"]: n for n in out["maps"]["1751"]["nodes"]}
    gate = nodes[175104]
    ghosts = [nodes[175102], nodes[175103]]
    if (gate["masterType"] != 62 or out["portals"].get("175104") != 1752
            or any(n["masterType"] != 42 for n in ghosts)):
        raise ValueError("Unexpected Temple of Fire layout")
    # Use the last ghost's known encounter location; it disappears on victory.
    x, y = ghosts[1]["posX"], ghosts[1]["posY"]
    gate.update(sonType=2359, state=16, posX=x, posY=y, curX=x, curY=y,
                fixX=20*x+9, fixY=20*y+9)
    # Explicitly show and flicker the gate only once both fights are done.
    for ghost in ghosts:
        ghost.update(param3="175102|175103", param4="175104,1")
    return out


def upgrade():
    bind = op.get_bind()
    raw = bind.execute(sa.select(CONTENTS.c.data).where(
        CONTENTS.c.campaign_id == 1502)).scalar_one()
    fixed = json.dumps(repair(json.loads(raw)), ensure_ascii=False)
    backup = op.create_table(BACKUP,
        sa.Column("campaign_id", sa.Integer(), primary_key=True),
        sa.Column("original", sa.Text(), nullable=False))
    bind.execute(backup.insert().values(campaign_id=1502, original=raw))
    bind.execute(CONTENTS.update().where(CONTENTS.c.campaign_id == 1502)
                 .values(data=fixed))


def downgrade():
    bind = op.get_bind()
    backup = sa.table(BACKUP, sa.column("campaign_id"), sa.column("original"))
    raw = bind.execute(sa.select(backup.c.original).where(
        backup.c.campaign_id == 1502)).scalar_one()
    current = bind.execute(sa.select(CONTENTS.c.data).where(
        CONTENTS.c.campaign_id == 1502)).scalar_one()
    if json.loads(current) != repair(json.loads(raw)):
        raise RuntimeError("Temple of Fire changed after 0182; refusing rollback")
    bind.execute(CONTENTS.update().where(CONTENTS.c.campaign_id == 1502)
                 .values(data=raw))
    op.drop_table(BACKUP)
