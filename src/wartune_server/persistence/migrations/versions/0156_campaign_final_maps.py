"""Reconstruct final maps of four repeat stages from captured siblings.

Positions and quest quantities are from the terrain-audited export.
Quest quantities are inferred, not official probabilities.
Revision ID: 0156
Revises: 0155
"""
import copy
import json
import re

import sqlalchemy as sa
from alembic import op

revision = "0156"
down_revision = "0155"
branch_labels = None
depends_on = None

CONTENTS = sa.table("campaign_contents", sa.column("campaign_id"), sa.column("data"))
BACKUP = "campaign_reconstruction_0156_backup"
PARTS = ("battles", "confirms", "wins", "drops", "chests", "portals", "plots", "switches", "maze_chests")
# node suffix, x, y, reset x/y, pixel x/y
RECIPES = (
    (1007, 1182, 1172, (80,88), [
        (6,31,52,33,54,628,1049), (4,31,24,0,0,627,488),
        (5,76,21,75,23,1529,428), (2,40,65,0,0,809,1310),
        (3,72,29,0,0,1449,588), (1,83,89,80,88,1669,1789),
    ], [(2100006, {118103:1,118104:3,118106:1,118202:2,118203:2})]),
    (1102, 1202, 1192, (26,21), [
        (4,22,77,0,0,449,1549), (5,84,23,83,25,1689,469),
        (2,66,36,0,0,1328,729), (3,69,69,0,0,1389,1390),
        (1,23,20,26,21,469,409),
    ], [(2100009, {120204:3,120202:3,120203:3,120106:12})]),
    (1106, 1262, 1252, (85,86), [
        (5,69,39,0,0,1389,789), (2,71,63,0,0,1430,1269),
        (3,29,22,0,0,591,450), (1,88,88,85,86,1769,1770),
    ], [(2100012, {126203:1}), (2100013, {126102:3,126103:3,126106:4,126108:4,126205:4,126202:4})]),
    (1201, 1302, 1292, (40,17), [
        (8,81,44,79,45,1629,890), (9,85,81,82,81,1709,1629),
        (6,69,22,0,0,1389,449), (7,70,23,0,0,1409,469),
        (4,25,82,0,0,509,1649), (5,70,22,68,24,1409,449),
        (2,55,49,0,0,1109,989), (3,67,77,0,0,1349,1549),
        (1,41,14,40,17,829,289),
    ], [(2100015, {130102:3,130103:3,130104:3,130202:2,130203:4})]),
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
    cid, mid, sibling, start, rows, quests = recipe
    first = mid - 1
    if str(first) not in data.get("reconstructed_layouts", {}):
        raise RuntimeError(f"Missing first-map reconstruction for {cid}")
    if mid not in data.get("inventado", []) or sibling in data.get("inventado", []):
        raise RuntimeError(f"Unexpected map provenance: {mid}")
    old = data["maps"][str(mid)]
    captured = data["maps"][str(sibling)]
    entry = retarget(copy.deepcopy(captured), sibling, mid)
    if "fog" in old:
        entry["fog"] = copy.deepcopy(old["fog"])
    if "cards" in old and "cards" not in entry:
        entry["cards"] = copy.deepcopy(old["cards"])
    entry["start"] = list(start)
    models = {n["campDataId"] % 100: n for n in entry["nodes"] if belongs(n["campDataId"], mid)}
    entry["nodes"] = []
    ids = set()
    for suffix, x, y, rx, ry, fx, fy in rows:
        n = models[suffix]
        camp = mid * 100 + suffix
        n.update(nodeId=camp, campDataId=camp, posX=x, posY=y, curX=x, curY=y,
                 resetX=rx, resetY=ry, fixX=fx, fixY=fy)
        entry["nodes"].append(n)
        ids.add(str(camp))
    for part in PARTS:
        section = data.get(part, {})
        copied = {str(mid * 100 + int(k) % 100): retarget(copy.deepcopy(v), sibling, mid)
                  for k, v in section.items() if belongs(k, sibling)
                  and str(mid * 100 + int(k) % 100) in ids}
        for k in list(section):
            if belongs(k, mid):
                del section[k]
        if copied:
            data.setdefault(part, {}).update(copied)
        if part == "battles":
            for b in copied.values():
                b.update(map=mid, mapTempId=mid)
                b["heroes"] = [h for h in b.get("heroes", []) if h["side"] != 1]
        if part == "confirms":
            for k, v in copied.items():
                v["confirm"]["nodeId"] = int(k)
    battles = [b for k, b in data["battles"].items() if belongs(k, mid)]
    entry["army"] = {
        "hero": sorted({h["tempId"] for b in battles for h in b.get("heroes", [])}),
        "soldier": sorted({u["tempId"] for b in battles for u in b.get("soldiers", [])
                           if u["side"] == 2} | {u["tempId"] for b in battles
                           for wave in b.get("reinforce", []) for u in wave if u["side"] == 2}),
    }
    data["maps"][str(mid)] = entry
    data["reconstructed_layouts"][str(mid)] = {
        "source": "Captured sibling layout; terrain adapted", "battle_source": sibling}
    drops = data.setdefault("drops", {})
    for item, amounts in quests:
        for k in list(drops):
            if belongs(k, mid) or belongs(k, first):
                drops[k] = [r for r in drops[k] if int(r[0]) != item]
                if not drops[k]:
                    del drops[k]
        for k, count in amounts.items():
            if str(k) not in data["battles"]:
                raise RuntimeError(f"Missing quest encounter {k}")
            drops.setdefault(str(k), []).append([item, count, 1.0])
    for n in entry["nodes"]:
        k = str(n["campDataId"])
        if n["masterType"] in (41, 42) and n["state"] == 1 and k not in data["battles"]:
            raise RuntimeError(f"Missing battle {k}")
        fields = ["preNodeIds", "nextNodeIds"]
        if n["masterType"] == 42:
            fields += ["param3", "param4"]
        for f in fields:
            for ref in str(n.get(f, "")).split("|"):
                if ref and ref != "0" and ref.split(",")[0] not in ids:
                    raise RuntimeError(f"Dangling reference {k}/{f}: {ref}")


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
