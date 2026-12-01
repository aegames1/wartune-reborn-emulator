"""Recover six maps excluded by overly strict formation/template checks.

Source: Turkish web t_s_campaigndata and Flash tempinfos.xml. The web
sentinel "0" represents an empty formation. Two documented template variants
are checked against the Flash fingerprint, including HP, not the web version.
The level-80 VIP chest uses guaranteed drop group 22980. Boss transformations
on 2253/2263 and the Chaotic Gate are deliberately not approximated here.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import logging
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = '0173'
down_revision = '0172'
branch_labels = depends_on = None
spec = importlib.util.spec_from_file_location('web_summoners_0169', Path(__file__).with_name('0169_web_summoners.py'))
assert spec is not None and spec.loader is not None
summoners = importlib.util.module_from_spec(spec)
spec.loader.exec_module(summoners)
prev = summoners.prev
BACKUP = 'web_compatibility_0173_backup'
REPORT = 'web_compatibility_0173_report'
LOG = logging.getLogger(__name__)
TARGETS = {(1407, 1712), (1602, 1893), (9012, 2251), (9012, 2252), (9112, 2261), (9112, 2262)}
summoners.VIP.update({225206: (22980, [(2129800, 3)]), 226206: (22980, [(2129800, 3)])})
summoners.ICONS[2129800] = '/compose_80EX_stone.png'


def read_bundle():
    return json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf-8'))


def normalize(rec):
    rec = copy.deepcopy(rec)
    for n in rec['nodes']:
        for k in ('Heros', 'Soldiers'):
            if n[k] == '0':
                n[k] = ''
    if rec['map'] in (1712, 1893):
        rec = summoners.interactions.arrival.repair_record(rec)
    return rec


def retry(campaigns, bundle, templates, items):
    current = copy.deepcopy(campaigns)
    reports = []
    original = prev.copy_interaction
    prev.copy_interaction = lambda *args: summoners.interaction(current, items, original, *args)
    try:
        for raw in bundle['maps']:
            cid, mid = raw['campaign'], raw['map']
            prev.require((cid, mid) in TARGETS, 'unexpected map in compatibility payload')
            try:
                data = current.get(cid)
                prev.require(data is not None and str(mid) in data['maps'], 'campaign/map missing')
                rec = normalize(raw)
                planned, report = prev.plan({cid: data}, {**bundle, 'maps': [rec]}, templates)
                row = report[0]
                if row['mode'] == 'layout':
                    new = planned[cid]
                    new['web_reconstruction'][str(mid)]['interaction_rewards'] = (
                        'Turkish tomb/VIP rewards; existing chest contracts and VIP cost approximate')
                    if mid in (1712, 1893):
                        new['web_reconstruction'][str(mid)]['template_variant'] = (
                            'Turkish Flash fingerprint; retain English template skills, stats and sprite')
                    current[cid] = new
                else:
                    row['mode'] = 'unchanged'
                    row['encounters'] = 0
            except prev.Incompatible as exc:
                row = dict(campaign_id=cid, map_id=mid, mode='unchanged', reason=str(exc), encounters=0)
            reports.append(row)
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
        sa.Column('reason', sa.Text(), nullable=False), sa.Column('encounters', sa.Integer(), nullable=False))
    for cid, data in current.items():
        if data != campaigns[cid]:
            conn.execute(backup.insert().values(campaign_id=cid, original=originals[cid], after_sha256=prev.digest(data)))
            conn.execute(prev.CONTENTS.update().where(prev.CONTENTS.c.campaign_id == cid)
                         .values(data=json.dumps(data, ensure_ascii=False)))
    if reports:
        conn.execute(report.insert(), reports)
    LOG.warning('0173 compatibility retry: %d layouts, %d unchanged',
                sum(r['mode'] == 'layout' for r in reports), sum(r['mode'] == 'unchanged' for r in reports))
    for row in reports:
        if row['mode'] != 'layout':
            LOG.warning('0173 %s/%s unchanged: %s', row['campaign_id'], row['map_id'], row['reason'])


def downgrade():
    conn = op.get_bind()
    backup = sa.table(BACKUP, sa.column('campaign_id'), sa.column('original'), sa.column('after_sha256'))
    rows = conn.execute(sa.select(backup)).all()
    for cid, raw, expected in rows:
        current = conn.execute(sa.select(prev.CONTENTS.c.data).where(prev.CONTENTS.c.campaign_id == cid)).scalar_one()
        if prev.digest(json.loads(current)) != expected:
            raise RuntimeError(f'campaign {cid} changed after 0173; refusing rollback')
    for cid, raw, expected in rows:
        conn.execute(prev.CONTENTS.update().where(prev.CONTENTS.c.campaign_id == cid).values(data=raw))
    op.drop_table(REPORT)
    op.drop_table(BACKUP)
