"""Align generated campaign map sprites and names with existing battles.

No encounter, drop, placement, progression, or client asset changes.
The evidence is a combination of captured sprites, English combat templates
and the Turkish layout export; generated compositions remain provisional.
The three Tarnis escort clones are visual-only fixes; other noncombat clones
and dynamic King tower shadows are deliberately left for separate work.

Revision ID: 0163
Revises: 0162
"""
from __future__ import annotations

import json
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "0163"
down_revision = "0162"
branch_labels = None
depends_on = None

CONTENTS = sa.table("campaign_contents", sa.column("campaign_id"), sa.column("data"))
AUDIT = Path(__file__).with_name("0163_campaign_visuals.json")


def apply_patches(data, rows, reverse=False):
    """Validate every expected node before changing only its display fields."""
    changes = []
    for cid, mid, camp, master, hero, old_sprite, new_sprite, old_name, new_name, kind, template, _ in rows:
        if data["campaign"] != cid or mid not in data.get("inventado", []):
            raise RuntimeError(f"Unexpected generated campaign/map {cid}/{mid}")
        if str(mid) in data.get("reconstructed_layouts", {}):
            raise RuntimeError(f"Refusing to modify reconstructed map {mid}")
        nodes = [n for n in data["maps"][str(mid)]["nodes"]
                 if n["campDataId"] == camp and n["masterType"] == master]
        if len(nodes) != 1:
            raise RuntimeError(f"Expected one node {cid}/{mid}/{camp}")
        node = nodes[0]
        if node["heroTempId"] != hero:
            raise RuntimeError(f"Unexpected hero at {cid}/{mid}/{camp}")
        if master in (41, 42):
            battle = data.get("battles", {}).get(str(camp), {})
            units = battle.get("heroes" if kind == "hero" else "soldiers", [])
            if not any(u["side"] == 2 and u["tempId"] == template for u in units):
                raise RuntimeError(f"Unexpected battle at {cid}/{mid}/{camp}")
        elif not (cid == 1202 and master == 61 and hero == 1161):
            raise RuntimeError(f"Refusing noncombat node {cid}/{mid}/{camp}")
        before = (new_sprite, new_name) if reverse else (old_sprite, old_name)
        after = (old_sprite, old_name) if reverse else (new_sprite, new_name)
        if (node["sonType"], node["nodeName"]) != before:
            raise RuntimeError(f"Unexpected visuals at {cid}/{mid}/{camp}")
        changes.append((node, after))
    for node, (sprite, name) in changes:
        node["sonType"], node["nodeName"] = sprite, name


def _change(reverse=False):
    conn = op.get_bind()
    rows = json.loads(AUDIT.read_text(encoding="utf-8"))["patches"]
    grouped = {}
    for row in rows:
        grouped.setdefault(row[0], []).append(row)
    updates = []
    for cid, changes in grouped.items():
        raw = conn.execute(sa.select(CONTENTS.c.data).where(CONTENTS.c.campaign_id == cid)).scalar_one()
        data = json.loads(raw)
        apply_patches(data, changes, reverse)
        updates.append((cid, json.dumps(data, ensure_ascii=False)))
    for cid, raw in updates:
        conn.execute(CONTENTS.update().where(CONTENTS.c.campaign_id == cid).values(data=raw))


def upgrade():
    _change()


def downgrade():
    _change(reverse=True)
