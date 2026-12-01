"""Normalize legacy clothing identification skills, preserving earned stars.

Revision ID: 0178
Revises: 0177
"""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op

revision = "0178"
down_revision = "0177"
branch_labels = None
depends_on = None

BASES = {"111": 5200, "110": 5250, "109": 5300, "112": 5350}


def upgrade() -> None:
    bind = op.get_bind()
    books = sa.table("fashion_books", sa.column("id"), sa.column("template_id"), sa.column("appraisal_skill"))
    nodes = sa.table("template_nodes", sa.column("id"), sa.column("parent_id"), sa.column("tag"), sa.column("attrs"))
    parent = nodes.alias("parent")
    rows = bind.execute(sa.select(books.c.id, books.c.template_id, books.c.appraisal_skill)
                        .where(books.c.appraisal_skill != 0)).all()
    if not rows:
        return
    items = {}
    skills = {}
    query = (sa.select(parent.c.tag, nodes.c.attrs)
             .select_from(nodes.join(parent, nodes.c.parent_id == parent.c.id))
             .where(parent.c.parent_id.is_(None), parent.c.tag.in_(("ItemTempInfos", "SkillTempInfos"))))
    for category, attrs in bind.execute(query):
        row = json.loads(attrs)
        if category == "ItemTempInfos":
            items.setdefault(row.get("TemplateId"), row)
        else:
            skills.setdefault(row.get("TemplateId"), row)
    # Templates may not yet be imported on a fresh installation. Login repair
    # performs the same normalization using the actual loaded templates.
    for book_id, template_id, old_skill in rows:
        item = items.get(str(template_id), {})
        old = skills.get(str(old_skill), {})
        base = BASES.get(item.get("SonType"))
        rank = int(item.get("TransformId") or 0)
        stars = int(old.get("Grades") or 0)
        if item.get("MasterType") != "1" or base is None or not 1 <= rank <= 5 or not 1 <= stars <= 5:
            continue
        target = base + (rank - 1) * 5 + stars - 1
        if target != old_skill and int(skills.get(str(target), {}).get("Grades") or 0) == stars:
            bind.execute(books.update().where(books.c.id == book_id).values(appraisal_skill=target))


def downgrade() -> None:
    # Original erroneous random skill IDs cannot be recovered from corrected IDs.
    # Never undo valid earned stars or recreate the invalid combinations.
    pass
