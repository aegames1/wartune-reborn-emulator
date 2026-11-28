"""Make ordinary campaign collection quests completable in one rewarded stage.

Quest requirements are from QuestCondictionInfos in the decoded client.
Quantities are an intentional emulator balance policy, not official drop rates.
If a generated stage lacks its intended enemy, use its final boss instead.

Revision ID: 0152
Revises: 0151
"""
from __future__ import annotations

import json
import logging

import sqlalchemy as sa
from alembic import op

revision = "0152"
down_revision = "0151"
branch_labels = None
depends_on = None

# campaign, quest, item, required, enemy pawn IDs, enemy hero IDs
REQUIREMENTS = (
    (1001, 90, 2100001, 8, (2011,), ()),
    (1003, 190, 2100003, 5, (2031, 2032, 2033), ()),
    (1005, 270, 2100004, 10, (2051, 2052, 2053), ()),
    (1006, 300, 2100005, 1, (), (1061,)),
    (1007, 360, 2100006, 6, (), ()),  # prefer existing 0151 entries
    (9001, 370, 2100007, 1, (), (3013,)),
    (1101, 400, 2100008, 10, (2082,), ()),
    (1102, 420, 2100009, 10, (2092,), (1091,)),
    (1104, 460, 2100010, 2, (), (1111,)),
    (1106, 500, 2100012, 1, (), (1131,)),
    (1106, 520, 2100013, 40, (2131, 2132, 2133), ()),
    (9002, 540, 2100011, 2, (), (3023,)),
    (1107, 570, 2100014, 4, (), ()),  # Hexed Priest absent
    (1201, 610, 2100015, 15, (2151,), ()),
    (1202, 640, 2100016, 20, (2163,), ()),
    (1202, 680, 2100019, 1, (), ()),
    (1203, 680, 2100020, 1, (), ()),
    (1204, 680, 2100021, 1, (), ()),
    (9003, 690, 2100017, 2, (), (3033,)),
    (1203, 710, 2100018, 20, (2172, 2173), ()),
)

LOG = logging.getLogger(__name__)
CONTENTS = sa.table("campaign_contents", sa.column("campaign_id"), sa.column("data"))
BACKUP_NAME = "campaign_quest_drops_0152_backup"


def stage_nodes(data, stage):
    return [
        node for mid in stage
        for node in data["maps"][str(mid)]["nodes"]
        if str(node["campDataId"]) in data["battles"]
    ]


def enemy_weight(battle, pawns, heroes):
    return sum(
        int(unit.get("side", 0)) == 2 and int(unit["tempId"]) in ids
        for group, ids in (("soldiers", pawns), ("heroes", heroes))
        for unit in battle.get(group, [])
    )


def fallback(nodes, stage):
    last_map = int(stage[-1])
    final = [n for n in nodes if int(n["campDataId"]) // 100 == last_map]
    bosses = [n for n in final if int(n.get("masterType", 0)) == 41
              and not str(n.get("nodeName", "")).startswith("[Elite]")]
    candidates = bosses or [n for n in final if int(n.get("masterType", 0)) == 42]
    if not candidates:
        raise RuntimeError(f"No final-map battle for stage {stage}")
    return str(max(candidates, key=lambda n: int(n["campDataId"]))["campDataId"])


def apply_requirement(data, quest, item, required, pawns, heroes):
    drops = data.setdefault("drops", {})
    for stage in data["stages"]:
        nodes = stage_nodes(data, stage)
        if not nodes:
            raise RuntimeError(f"Quest {quest}: no battles in stage {stage}")
        keys = [str(n["campDataId"]) for n in nodes]
        # Keep existing rewards, including captured quantities and probabilities.
        guaranteed = sum(int(n) for k in keys for t, n, chance in drops.get(k, [])
                         if int(t) == item and float(chance) >= 1.0)
        missing = required - guaranteed
        weights = {k: enemy_weight(data["battles"][k], pawns, heroes) for k in keys}
        weights = {k: w for k, w in weights.items() if w}
        # Regular enemies drop one quest item per matching enemy.
        if pawns and weights:
            for k in keys:
                entries = drops.get(k, [])
                entries[:] = [d for d in entries if int(d[0]) != item]

                if weights.get(k, 0):
                    drops.setdefault(k, []).append(
                        [item, weights[k], 1.0]
                    )
            continue
        if not weights:
            weights = {k: 1 for k in keys if any(int(d[0]) == item for d in drops.get(k, []))}
        if not weights:
            k = fallback(nodes, stage)
            weights = {k: 1}
            LOG.warning("Quest %s stage %s: fallback to battle %s (intended enemy not found or unspecified)",
                        quest, stage, k)
        # Integer proportional allocation; deterministic remainder by largest fraction.
        total = sum(weights.values())
        amounts = {k: missing * w // total for k, w in weights.items()}
        remainder = missing - sum(amounts.values())
        order = sorted(weights, key=lambda k: (-(missing * weights[k] % total), int(k)))
        for k in order[:remainder]:
            amounts[k] += 1
        for k, count in amounts.items():
            if count:
                entries = drops.setdefault(k, [])
                # Merge with an existing guaranteed row rather than adding a duplicate.
                existing = next((d for d in entries if int(d[0]) == item and float(d[2]) >= 1.0), None)
                if existing is None:
                    entries.append([item, count, 1.0])
                else:
                    existing[1] += count


def upgrade():
    conn = op.get_bind()
    backup = op.create_table(BACKUP_NAME,
        sa.Column("campaign_id", sa.Integer(), primary_key=True),
        sa.Column("original_drops", sa.Text(), nullable=False),
    )
    for cid in sorted({r[0] for r in REQUIREMENTS}):
        row = conn.execute(sa.select(CONTENTS.c.data).where(CONTENTS.c.campaign_id == cid)).first()
        if row is None:
            raise RuntimeError(f"Missing campaign {cid}")
        data = json.loads(row[0])
        original = json.dumps({"present": "drops" in data, "drops": data.get("drops")}, ensure_ascii=False)
        conn.execute(backup.insert().values(campaign_id=cid, original_drops=original))
        for campaign, quest, item, required, pawns, heroes in REQUIREMENTS:
            if campaign == cid:
                apply_requirement(data, quest, item, required, pawns, heroes)
        conn.execute(CONTENTS.update().where(CONTENTS.c.campaign_id == cid)
                     .values(data=json.dumps(data, ensure_ascii=False)))


def downgrade():
    conn = op.get_bind()
    backup = sa.table(BACKUP_NAME, sa.column("campaign_id"), sa.column("original_drops"))
    for cid, original in conn.execute(sa.select(backup.c.campaign_id, backup.c.original_drops)).all():
        row = conn.execute(sa.select(CONTENTS.c.data).where(CONTENTS.c.campaign_id == cid)).first()
        if row is None:
            raise RuntimeError(f"Missing campaign {cid}")
        data = json.loads(row[0])
        saved = json.loads(original)
        if saved["present"]:
            data["drops"] = saved["drops"]
        else:
            data.pop("drops", None)
        conn.execute(CONTENTS.update().where(CONTENTS.c.campaign_id == cid)
                     .values(data=json.dumps(data, ensure_ascii=False)))
    op.drop_table(BACKUP_NAME)
