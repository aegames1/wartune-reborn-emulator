"""Restore Fashion Core synthesis at level 30.

Revision ID: 0180
Revises: 0179
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0180"
down_revision = "0179"
branch_labels = None
depends_on = None


def _change(old: str, new: str) -> None:
    nodes = sa.table(
        "template_nodes", sa.column("id"), sa.column("parent_id"),
        sa.column("tag"), sa.column("row_key"), sa.column("attrs"),
    )
    parent = nodes.alias("parent")
    bind = op.get_bind()
    query = (
        sa.select(nodes.c.id, nodes.c.attrs)
        .select_from(nodes.join(parent, nodes.c.parent_id == parent.c.id))
        .where(parent.c.tag == "ComposeTempInfos", parent.c.parent_id.is_(None),
               nodes.c.tag == "ComposeTempInfo", nodes.c.row_key == "219")
    )
    for node_id, attrs in bind.execute(query).all():
        row = json.loads(attrs)
        if (
            row.get("Id") == "219" and row.get("Types") == "2"
            and row.get("Material1") == "2120043" and row.get("NewMaterial") == "208020"
            and row.get("NeedMinLevel") == old
        ):
            row["NeedMinLevel"] = new
            bind.execute(nodes.update().where(nodes.c.id == node_id).values(
                attrs=json.dumps(row, ensure_ascii=False, separators=(",", ":"))
            ))


def upgrade() -> None:
    _change("46", "30")


def downgrade() -> None:
    # A level-30 row may have come from the original Turkish data.
    # Do not overwrite that historical value on downgrade.
    pass
