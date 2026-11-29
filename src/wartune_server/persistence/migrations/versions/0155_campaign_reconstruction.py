"""Replace four generated maps with recovered layouts and captured sibling battles.

The coordinate recipes below are from the local CDN-validated reconstruction
export. Battle formations and object interactions are reconstructed, not
claimed to be captured from the repeat stage.

Revision ID: 0155
Revises: 0154
"""
from __future__ import annotations

import copy
import json
import re

import sqlalchemy as sa
from alembic import op

revision = "0155"
down_revision = "0154"
branch_labels = None
depends_on = None

CONTENTS = sa.table("campaign_contents", sa.column("campaign_id"), sa.column("data"))
BACKUP = "campaign_reconstruction_0155_backup"
PARTS = ("battles", "confirms", "wins", "drops", "chests", "portals", "plots", "switches", "maze_chests")
# node suffix, x, y, resetX, resetY, next suffix, monster group suffixes, unlock suffix
RECIPES = (
    (1007, 1181, 1171, (22, 80), [
        (1,22,80,0,0,3,(),0), (3,52,56,0,0,4,(3,4),5),
        (4,50,36,0,0,5,(3,4),5), (5,77,14,75,16,0,(),0),
        (6,31,21,32,23,0,(),0),
    ]),
    (1102, 1201, 1191, (84, 15), [
        (1,84,15,0,0,2,(),0), (2,48,26,0,0,4,(2,),4),
        (4,81,84,77,82,0,(),0), (6,46,59,46,61,0,(),0),
        (8,45,59,0,0,0,(),0), (9,59,63,0,0,0,(),0),
    ]),
    (1106, 1261, 1251, (90, 65), [
        (1,90,65,0,0,2,(),0), (2,57,79,0,0,6,(2,6,8,3),4),
        (3,42,27,0,0,4,(2,6,8,3),4), (4,82,20,79,21,0,(),0),
        (6,46,69,0,0,8,(2,6,8,3),4), (8,27,44,0,0,3,(2,6,8,3),4),
        (9,23,27,25,28,0,(),0),
    ]),
    (1201, 1301, 1291, (82, 88), [
        (1,82,88,0,0,4,(),0), (2,28,27,0,0,5,(4,3,2),5),
        (3,66,48,0,0,2,(4,3,2),5), (4,43,83,0,0,3,(4,3,2),5),
        (5,81,15,78,16,0,(),0), (6,82,41,80,43,0,(),0),
    ]),
)


def retarget(obj, old, new):
    if isinstance(obj, dict):
        return {retarget(k, old, new): retarget(v, old, new) for k, v in obj.items()}
    if isinstance(obj, list):
        return [retarget(v, old, new) for v in obj]
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, int) and old * 100 <= obj < old * 100 + 100:
        return new * 100 + obj % 100
    if isinstance(obj, str):
        return re.sub(rf"\b{old}(\d\d)\b", lambda m: f"{new}{m.group(1)}", obj)
    return obj


def belongs(key, mid):
    return str(key).isdigit() and int(key) // 100 == mid


def reconstruct(data, recipe):
    cid, mid, sibling, start, rows = recipe
    if mid not in data.get("inventado", []) or sibling in data.get("inventado", []):
        raise RuntimeError(f"Unexpected map provenance: {cid}/{mid}")
    entry = copy.deepcopy(data["maps"][str(mid)])
    captured = data["maps"][str(sibling)]
    models = {n["campDataId"] % 100: n for n in captured["nodes"]}
    output = {part: {} for part in PARTS}
    if any(v for k, v in data.get("drops", {}).items() if belongs(k, mid)):
        raise RuntimeError(f"Unexpected existing drops on {mid}; review before replacement")
    destinations = [v for k, v in data.get("portals", {}).items() if belongs(k, mid)]
    if len(destinations) != 1:
        raise RuntimeError(f"Expected one outgoing portal on {mid}")
    entry["start"] = list(start)
    entry["nodes"] = []
    entry.pop("plot", None)
    for suffix, x, y, rx, ry, nxt, group, unlock in rows:
        camp = mid * 100 + suffix
        oldkey, key = str(sibling * 100 + suffix), str(camp)
        n = retarget(copy.deepcopy(models[suffix]), sibling, mid)
        n.update(nodeId=camp, campDataId=camp, posX=x, posY=y, curX=x, curY=y,
                 fixX=x*20+9, fixY=y*20+9, resetX=rx, resetY=ry,
                 preNodeIds="0", nextNodeIds=str(mid*100+nxt) if nxt else "")
        if n["masterType"] == 42:
            n.update(param3="|".join(str(mid*100+i) for i in group),
                     param4=str(mid*100+unlock) if unlock else "", param5="")
        entry["nodes"].append(n)
        for part in ("battles", "confirms", "wins", "chests"):
            value = data.get(part, {}).get(oldkey)
            if value is not None:
                value = retarget(copy.deepcopy(value), sibling, mid)
                if part == "battles":
                    value.update(map=mid, mapTempId=mid)
                if part == "confirms":
                    value["confirm"]["nodeId"] = camp
                output[part][key] = value
        if mid == 1181 and suffix == 6 and key not in output["battles"]:
            value = copy.deepcopy(data["battles"]["117103"])
            value.update(map=mid, mapTempId=mid)
            output["battles"][key] = value
        if n["masterType"] == 62:
            output["portals"][key] = destinations[0]
    entry["army"] = {
        "hero": sorted({h["tempId"] for b in output["battles"].values()
                        for h in b.get("heroes", []) if h["side"] == 2}),
        "soldier": sorted({s["tempId"] for b in output["battles"].values()
                           for s in b.get("soldiers", []) if s["side"] == 2}),
    }
    # Keep allied escort templates in the army catalog too, even if the
    # recovered layout has no escort node. The battle builder may use them.
    entry["army"]["hero"] = sorted(set(entry["army"]["hero"]) | {
        h["tempId"] for b in output["battles"].values()
        for h in b.get("heroes", []) if h["side"] == 1})
    data["maps"][str(mid)] = entry
    for part in PARTS:
        if part in data or output[part]:
            section = data.setdefault(part, {})
            for key in list(section):
                if belongs(key, mid):
                    del section[key]
            section.update(output[part])
    # Still reconstructed formations; retain inventado and record provenance
    # separately so subsequent imports do not replace this map again.
    data.setdefault("reconstructed_layouts", {})[str(mid)] = {
        "source": "Turkish campaign layout; terrain audited", "battle_source": sibling}


def upgrade():
    conn = op.get_bind()
    backup = op.create_table(BACKUP, sa.Column("campaign_id", sa.Integer(), primary_key=True),
                             sa.Column("original", sa.Text(), nullable=False))
    for recipe in RECIPES:
        cid = recipe[0]
        raw = conn.execute(sa.select(CONTENTS.c.data).where(CONTENTS.c.campaign_id == cid)).scalar_one()
        data = json.loads(raw)
        reconstruct(data, recipe)
        conn.execute(backup.insert().values(campaign_id=cid, original=raw))
        conn.execute(CONTENTS.update().where(CONTENTS.c.campaign_id == cid)
                     .values(data=json.dumps(data, ensure_ascii=False)))


def downgrade():
    conn = op.get_bind()
    backup = sa.table(BACKUP, sa.column("campaign_id"), sa.column("original"))
    for cid, raw in conn.execute(sa.select(backup.c.campaign_id, backup.c.original)).all():
        conn.execute(CONTENTS.update().where(CONTENTS.c.campaign_id == cid).values(data=raw))
    op.drop_table(BACKUP)
