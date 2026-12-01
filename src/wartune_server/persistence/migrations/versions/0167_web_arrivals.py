"""Retry 0166 layouts rejected only at the portal arrival check.

Turkish initial-state.js uses Property1/2 for a type 62, sprite 2301
arrival marker without BornPoints. Leave all other compatibility checks intact.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import logging
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = '0167'
down_revision = '0166'
branch_labels = depends_on = None
spec = importlib.util.spec_from_file_location('web_campaigns_0166', Path(__file__).with_name('0166_web_campaigns.py'))
assert spec is not None and spec.loader is not None
prev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prev)
BACKUP = 'web_arrivals_0167_backup'
REPORT = 'web_arrivals_0167_report'
LOG = logging.getLogger(__name__)


def repair_record(rec):
    fixed = copy.deepcopy(rec)
    markers = [n for n in fixed['nodes'] if n['MasterType'] == 62
               and n['SonType'] == 2301 and not n['MoveToNodeIds'] and not n['BornPoints']]
    prev.require(len(markers) == 1, 'no unique static arrival marker')
    n = markers[0]
    n['BornPoints'] = f"{n['Property1']},{n['Property2']}"
    return fixed


def retry(campaigns, bundle, templates, rejected):
    current = copy.deepcopy(campaigns)
    reports = []
    for rec in bundle['maps']:
        cid, mid = rec['campaign'], rec['map']
        if (cid, mid) not in rejected:
            continue
        try:
            data = current[cid]
            fixed = repair_record(rec)
            prev.validate_source(data, fixed, bundle, templates)
            new = prev.full_map(data, fixed, templates)
            # Preserve any successful 0166 changes on other maps. The original
            # planner verifies capture protection and stage invariants too.
            verified, checks = prev.plan({cid: data}, {**bundle, 'maps': [fixed]}, templates)
            prev.require(checks[0]['mode'] == 'layout' and verified[cid] == new,
                         'layout did not pass planner verification')
            current[cid] = new
            mode, reason = 'layout', ''
        except prev.Incompatible as exc:
            mode, reason = 'unchanged', str(exc)
        reports.append(dict(campaign_id=cid, map_id=mid, mode=mode, reason=reason))
    return current, reports


def upgrade():
    conn = op.get_bind()
    originals = dict(conn.execute(sa.select(prev.CONTENTS.c.campaign_id, prev.CONTENTS.c.data)).all())
    campaigns = {cid: json.loads(raw) for cid, raw in originals.items()}
    rejected = {(cid, mid) for cid, mid, reason in conn.execute(sa.text(
        'SELECT campaign_id, map_id, reason FROM web_campaigns_0166_report'))
        if reason.split(';')[0] == 'invalid portal arrival point'}
    templates = prev.local_templates(lambda q, p: conn.execute(sa.text(q), p))
    current, reports = retry(campaigns, prev.read_bundle(), templates, rejected)
    backup = op.create_table(BACKUP, sa.Column('campaign_id', sa.Integer(), primary_key=True),
        sa.Column('original', sa.Text(), nullable=False), sa.Column('after_sha256', sa.String(64), nullable=False))
    report = op.create_table(REPORT, sa.Column('campaign_id', sa.Integer(), primary_key=True),
        sa.Column('map_id', sa.Integer(), primary_key=True), sa.Column('mode', sa.String(16), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False))
    for cid, data in current.items():
        if data == campaigns[cid]:
            continue
        conn.execute(backup.insert().values(campaign_id=cid, original=originals[cid], after_sha256=prev.digest(data)))
        conn.execute(prev.CONTENTS.update().where(prev.CONTENTS.c.campaign_id == cid)
                     .values(data=json.dumps(data, ensure_ascii=False)))
    if reports:
        conn.execute(report.insert(), reports)
    LOG.warning('0167 arrival retry: %d layouts, %d unchanged',
                sum(r['mode'] == 'layout' for r in reports), sum(r['mode'] == 'unchanged' for r in reports))
    for row in reports:
        if row['mode'] != 'layout':
            LOG.warning('0167 %s/%s unchanged: %s', row['campaign_id'], row['map_id'], row['reason'])


def downgrade():
    conn = op.get_bind()
    backup = sa.table(BACKUP, sa.column('campaign_id'), sa.column('original'), sa.column('after_sha256'))
    rows = conn.execute(sa.select(backup)).all()
    for cid, original, expected in rows:
        raw = conn.execute(sa.select(prev.CONTENTS.c.data).where(prev.CONTENTS.c.campaign_id == cid)).scalar_one()
        if prev.digest(json.loads(raw)) != expected:
            raise RuntimeError(f'campaign {cid} changed after 0167; refusing rollback')
    for cid, original, expected in rows:
        conn.execute(prev.CONTENTS.update().where(prev.CONTENTS.c.campaign_id == cid).values(data=original))
    op.drop_table(REPORT)
    op.drop_table(BACKUP)
