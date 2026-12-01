"""Restore both level-80 final rooms and Azakar's source-linked second form.

The Turkish web node group explicitly links the initial boss to a hidden
hero form, with matching web and Flash template fingerprints. The server
uses ordered hero reinforcements (72) to implement this as one encounter.
No original phase-transition packet capture or AI rotation is available.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import logging
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = '0174'
down_revision = '0173'
branch_labels = depends_on = None
spec = importlib.util.spec_from_file_location('web_compatibility_0173', Path(__file__).with_name('0173_web_compatibility.py'))
assert spec is not None and spec.loader is not None
compat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compat)
prev = compat.prev
BACKUP = 'web_azakar_0174_backup'
REPORT = 'web_azakar_0174_report'
LOG = logging.getLogger(__name__)
TARGETS = {(9012, 2253): (3123, 3124), (9112, 2263): (4123, 4124)}


def read_bundle():
    return json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf-8'))


def reconstruct(data, rec, bundle, templates):
    cid, mid = rec['campaign'], rec['map']
    first, second = TARGETS[(cid, mid)]
    rec = compat.normalize(rec)
    by_id = prev.validate_source(data, rec, bundle, templates)
    parent_id, child_id = mid * 100 + 5, mid * 100 + 8
    parent, child = by_id[parent_id], by_id[child_id]
    prev.require(parent['MasterType'] == 41 and parent['NodeState'] == 1
                 and parent['AI'].endswith('CNHoleAi') and prev.ids(parent['Param4']) == [parent_id, child_id]
                 and prev.formation(parent['Heros']) == [(first, 5)] and not parent['Soldiers']
                 and child['MasterType'] == 42 and child['NodeState'] == 9 and child['BattleType'] == 6
                 and prev.formation(child['Heros']) == [(second, 5)] and not child['Soldiers'],
                 'unexpected Azakar phase graph')
    # Build both exact formations using the ordinary mapper. CNHoleAi is also
    # used for soldier-only lairs, whose validation would reject this boss.
    parent['AI'] = ''
    out = prev.full_map(data, rec, templates)
    battle = out['battles'][str(parent_id)]
    phase = out['battles'].pop(str(child_id))
    prev.require(not battle.get('reinforce') and not phase.get('reinforce')
                 and not prev.units(battle, 'soldiers') and not prev.units(phase, 'soldiers')
                 and len(prev.units(battle, 'heroes')) == len(prev.units(phase, 'heroes')) == 1
                 and not out.get('drops', {}).get(str(child_id)), 'unexpected second phase or independent reward')
    hero = copy.deepcopy(prev.units(phase, 'heroes')[0])
    used = [int(u['livingId']) for kind in ('heroes', 'soldiers') for u in battle[kind]]
    living = max(int(battle['player']['livingId']), *used) + 1
    hero.update(livingId=living, heroId=1300000000 + living)
    battle['reinforce'] = [[hero]]
    battle['ordered_hero_waves'] = True
    # Hidden source node stays in the map/army preload; it is never a second
    # interactable encounter, so there is only one boss victory/reward event.
    entry = out['maps'][str(mid)]
    entry['army']['hero'] = sorted(set(entry['army']['hero']) | {second})
    out['web_reconstruction'][str(mid)]['hero_phase'] = {
        'source_nodes': [parent_id, child_id], 'templates': [first, second],
        'runtime': 'ordered hero reinforcement after first defeat; transition protocol inferred',
    }
    prev.validate_quest_stage(data, out, mid)
    return out


def retry(campaigns, bundle, templates, items):
    current = copy.deepcopy(campaigns)
    reports = []
    original = prev.copy_interaction
    prev.copy_interaction = lambda *args: compat.summoners.interaction(current, items, original, *args)
    try:
        for rec in bundle['maps']:
            cid, mid = rec['campaign'], rec['map']
            try:
                prev.require((cid, mid) in TARGETS, 'unexpected Azakar map')
                data = current.get(cid)
                prev.require(data is not None and str(mid) in data['maps'], 'campaign/map missing')
                current[cid] = reconstruct(data, rec, bundle, templates)
                mode, reason = 'layout', ''
            except prev.Incompatible as exc:
                mode, reason = 'unchanged', str(exc)
            reports.append(dict(campaign_id=cid, map_id=mid, mode=mode, reason=reason))
    finally:
        prev.copy_interaction = original
    return current, reports


def upgrade():
    conn = op.get_bind()
    originals = dict(conn.execute(sa.select(prev.CONTENTS.c.campaign_id, prev.CONTENTS.c.data)).all())
    campaigns = {cid: json.loads(raw) for cid, raw in originals.items()}
    templates = prev.local_templates(lambda q, p: conn.execute(sa.text(q), p))
    items = {int(row['TemplateId']): row for (raw,) in conn.execute(sa.text(
        "SELECT n.attrs FROM template_nodes n JOIN template_nodes t ON n.parent_id=t.id WHERE t.tag='ItemTempInfos'"))
        for row in [json.loads(raw)]}
    current, reports = retry(campaigns, read_bundle(), templates, items)
    backup = op.create_table(BACKUP, sa.Column('campaign_id', sa.Integer(), primary_key=True),
        sa.Column('original', sa.Text(), nullable=False), sa.Column('after_sha256', sa.String(64), nullable=False))
    report = op.create_table(REPORT, sa.Column('campaign_id', sa.Integer(), primary_key=True),
        sa.Column('map_id', sa.Integer(), primary_key=True), sa.Column('mode', sa.String(16), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False))
    for cid, data in current.items():
        if data != campaigns[cid]:
            conn.execute(backup.insert().values(campaign_id=cid, original=originals[cid], after_sha256=prev.digest(data)))
            conn.execute(prev.CONTENTS.update().where(prev.CONTENTS.c.campaign_id == cid)
                         .values(data=json.dumps(data, ensure_ascii=False)))
    if reports:
        conn.execute(report.insert(), reports)
    LOG.warning('0174 Azakar: %d layouts, %d unchanged',
                sum(r['mode'] == 'layout' for r in reports), sum(r['mode'] == 'unchanged' for r in reports))
    for row in reports:
        if row['mode'] != 'layout':
            LOG.warning('0174 %s/%s unchanged: %s', row['campaign_id'], row['map_id'], row['reason'])


def downgrade():
    conn = op.get_bind()
    backup = sa.table(BACKUP, sa.column('campaign_id'), sa.column('original'), sa.column('after_sha256'))
    rows = conn.execute(sa.select(backup)).all()
    for cid, raw, expected in rows:
        current = conn.execute(sa.select(prev.CONTENTS.c.data).where(prev.CONTENTS.c.campaign_id == cid)).scalar_one()
        if prev.digest(json.loads(current)) != expected:
            raise RuntimeError(f'campaign {cid} changed after 0174; refusing rollback')
    for cid, raw, expected in rows:
        conn.execute(prev.CONTENTS.update().where(prev.CONTENTS.c.campaign_id == cid).values(data=raw))
    op.drop_table(REPORT)
    op.drop_table(BACKUP)
