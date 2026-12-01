"""Restore source summoners, VIP chest rewards and type-40 arrival markers.

Revision 0169, after 0168. Source: Turkish web t_s_campaign,
t_s_campaigndata, t_s_dropcondition, t_s_dropitem, t_s_itemtemplate.
Summoner costs: https://wartune.fandom.com/wiki/Hall_of_Heroes (level
bracket), corroborated by English captures 9001/9002. VIP chest cost:
2000 Kyanite from Turkish capture 201110 (0084); approximation for new tiers.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import logging
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = '0169'
down_revision = '0168'
branch_labels = depends_on = None
spec = importlib.util.spec_from_file_location('web_interactions_0168', Path(__file__).with_name('0168_web_interactions.py'))
assert spec is not None and spec.loader is not None
interactions = importlib.util.module_from_spec(spec)
spec.loader.exec_module(interactions)
prev = interactions.prev
BACKUP = 'web_summoners_0169_backup'
REPORT = 'web_summoners_0169_report'
LOG = logging.getLogger(__name__)

# Condition type 4 (battle node), DropId, each row AppearType=1, Random=100.
# Source explicitly uses the same groups for certain regular bosses.
BARNO = {
    205407: (3, 49003, [(208012, 5), (2129002, 7), (2129003, 1)]),
    207207: (4, 49004, [(208012, 6), (2129003, 5)]),
    208207: (4, 49104, [(208012, 6), (2129003, 5), (2129400, 5)]),
    213307: (5, 49006, [(208012, 8), (2129004, 5)]),
    214307: (5, 49106, [(208012, 8), (2129004, 5), (2129500, 5)]),
    219208: (6, 49009, [(208012, 11), (2129005, 7), (2129006, 1)]),
    220208: (6, 49109, [(208012, 11), (2129005, 7), (2129600, 7), (2129006, 2)]),
}
# Condition type 22 (VIP node). Include the two maps with a type-40 arrival.
VIP = {
    211406: (22940, [(2129003, 5), (2129400, 2)]),
    212406: (22940, [(2129003, 5), (2129400, 2)]),
    223307: (22970, [(2129006, 5), (2129700, 2)]),
    224307: (22970, [(2129006, 5), (2129700, 2)]),
}
# Identity verified between Turkish Flash tempinfos and web item templates.
ICONS = {208005: '/item_key.png', 208012: '/material_020.png',
         **{2129000+i: f'/compose_stone_0{i}.png' for i in range(2, 7)},
         2129400: '/compose_40EX_stone.png', 2129500: '/compose_50EX_stone.png',
         2129600: '/compose_60EX_stone.png', 2129700: '/compose_70EX_stone.png'}
ENTRY_MAPS = {2114, 2124}


def check_items(items, rewards):
    for tid, count in rewards:
        row = items.get(tid, {})
        prev.require(count > 0 and str(row.get('MasterType')) == '2'
                     and str(row.get('SonType')) == ('208' if tid in (208005, 208012) else '212')
                     and row.get('Icon') == ICONS[tid], f'reward item identity mismatch: {tid}')


def interaction(campaigns, items, original, data, out, row, node, mid):
    ai = row['AI'].rsplit('.', 1)[-1]
    k = str(row['Id'])
    if ai == 'CNCallNpcAi':
        target = int(row['Param4']) if row['Param4'].isdigit() else 0
        prev.require(row['SonType'] == 2122 and row['Param1'] == -300 and row['Param2'] == 208005
                     and target in BARNO and target//100 == mid, 'unsupported summoner contract')
        count, _, rewards = BARNO[target]
        check_items(items, [(208005, count), *rewards])
        body = f'Use {count} Skeleton Keys to summon the mysterious BOSS?'
        node['param3'] = body
        out['confirms'][k] = {'confirm': dict(title='Activate Hints', body=body, mapId=mid,
            nodeId=int(k), itemTempId=208005, itemCount=count, type=0)}
        return
    if ai == 'CNVIPNodeAi' and int(k) in VIP:
        prev.require(row['SonType'] == 2204 and row['Param4'] == '1', 'unsupported VIP chest contract')
        _, rewards = VIP[int(k)]
        check_items(items, rewards)
        # Preserve any existing explicit cost; otherwise use the captured 0084 cost.
        donor = prev.donor_for(data, mid, row, 'confirms')
        cost = data['confirms'][str(donor['campDataId'])].get('cost') if donor else None
        cost = cost if cost and cost[0] == -600 and cost[1] > 0 else [-600, 2000]
        body = f'Are you sure you want to spend {cost[1]} Kyanite to open this VIP Treasure Chest?'
        node.update(param1=-700, param2=cost[1], param3=body, param5='')
        out['confirms'][k] = {'confirm': dict(title='Activate Hints', body=body, mapId=mid,
            nodeId=int(k), itemTempId=0, itemCount=1, type=0), 'cost': cost,
            'drops': [list(r) for r in rewards], 'notify': False}
        return
    interactions.interaction(campaigns, set(items), original, data, out, row, node, mid)


def retry(campaigns, bundle, templates, items, rejected):
    current = copy.deepcopy(campaigns)
    reports = []
    original = prev.copy_interaction
    prev.copy_interaction = lambda *args: interaction(current, items, original, *args)
    try:
        for rec in bundle['maps']:
            cid, mid = rec['campaign'], rec['map']
            if (cid, mid) not in rejected:
                continue
            data = current[cid]
            fixed = copy.deepcopy(rec)
            marker = None
            if mid in ENTRY_MAPS:
                # 2114/2124 have an actual type-40 spawn even though they are
                # entered from another map. Adapt only the planner's input.
                candidates = [n for n in fixed['nodes'] if n['MasterType'] == 40 and n['SonType'] == 2301]
                if len(candidates) == 1:
                    marker = candidates[0]
                    marker['MasterType'] = 62
                    marker['BornPoints'] = f"{marker['Property1']},{marker['Property2']}"
            planned, report = prev.plan({cid: data}, {**bundle, 'maps': [fixed]}, templates)
            row = report[0]
            if row['mode'] == 'layout':
                new = planned[cid]
                nodes = prev.map_nodes(new, mid)
                if marker:
                    nodes[str(marker['Id'])]['masterType'] = 40
                for n in nodes.values():
                    target = n['campDataId']
                    if n['sonType'] == 2177 and target in BARNO:
                        _, _, rewards = BARNO[target]
                        # All source rows are guaranteed per rewarded victory.
                        new.setdefault('drops', {})[str(target)] = [[t, c, 1.0] for t, c in rewards]
                new['web_reconstruction'][str(mid)]['interaction_rewards'] = (
                    'Turkish web tomb/lair/Barno/VIP rewards; historical Barno key costs; chest/VIP costs approximate')
                current[cid] = new
            else:
                row['mode'] = 'unchanged'
            reports.append(row)
    finally:
        prev.copy_interaction = original
    return current, reports


def upgrade():
    conn = op.get_bind()
    originals = dict(conn.execute(sa.select(prev.CONTENTS.c.campaign_id, prev.CONTENTS.c.data)).all())
    campaigns = {cid: json.loads(raw) for cid, raw in originals.items()}
    rejected = {(cid, mid) for cid, mid, reason in conn.execute(sa.text(
        "SELECT campaign_id, map_id, reason FROM web_interactions_0168_report WHERE mode='unchanged'"))
        if reason.startswith(('no existing Flash interaction for sprite 2122 ', 'no existing Flash interaction for sprite 2204 '))}
    rejected.update((cid, mid) for cid, mid, reason in conn.execute(sa.text(
        "SELECT campaign_id, map_id, reason FROM web_campaigns_0166_report WHERE mode!='layout'"))
        if mid in ENTRY_MAPS and reason.startswith('ambiguous entry marker'))
    items = {int(r['TemplateId']): r for (raw,) in conn.execute(sa.text(
        "SELECT n.attrs FROM template_nodes n JOIN template_nodes t ON n.parent_id=t.id WHERE t.tag='ItemTempInfos'"))
        for r in [json.loads(raw)]}
    templates = prev.local_templates(lambda q, p: conn.execute(sa.text(q), p))
    current, reports = retry(campaigns, prev.read_bundle(), templates, items, rejected)
    backup = op.create_table(BACKUP, sa.Column('campaign_id', sa.Integer(), primary_key=True),
        sa.Column('original', sa.Text(), nullable=False), sa.Column('after_sha256', sa.String(64), nullable=False))
    report = op.create_table(REPORT, sa.Column('campaign_id', sa.Integer(), primary_key=True),
        sa.Column('map_id', sa.Integer(), primary_key=True), sa.Column('mode', sa.String(16), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False), sa.Column('encounters', sa.Integer(), nullable=False))
    for cid, data in current.items():
        if data != campaigns[cid]:
            conn.execute(backup.insert().values(campaign_id=cid, original=originals[cid], after_sha256=prev.digest(data)))
            conn.execute(prev.CONTENTS.update().where(prev.CONTENTS.c.campaign_id == cid)
                         .values(data=json.dumps(data, ensure_ascii=False)))
    if reports:
        conn.execute(report.insert(), reports)
    LOG.warning('0169 summoner/arrival retry: %d layouts, %d unchanged',
                sum(r['mode'] == 'layout' for r in reports), sum(r['mode'] == 'unchanged' for r in reports))
    for row in reports:
        if row['mode'] != 'layout':
            LOG.warning('0169 %s/%s unchanged: %s', row['campaign_id'], row['map_id'], row['reason'])


def downgrade():
    conn = op.get_bind()
    backup = sa.table(BACKUP, sa.column('campaign_id'), sa.column('original'), sa.column('after_sha256'))
    rows = conn.execute(sa.select(backup)).all()
    for cid, original, expected in rows:
        raw = conn.execute(sa.select(prev.CONTENTS.c.data).where(prev.CONTENTS.c.campaign_id == cid)).scalar_one()
        if prev.digest(json.loads(raw)) != expected:
            raise RuntimeError(f'campaign {cid} changed after 0169; refusing rollback')
    for cid, original, expected in rows:
        conn.execute(prev.CONTENTS.update().where(prev.CONTENTS.c.campaign_id == cid).values(data=original))
    op.drop_table(REPORT)
    op.drop_table(BACKUP)
