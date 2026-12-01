"""Retry generated layouts blocked by special interactions.

Web 121107 and captured Flash 121107 have identical outcome amounts/weights,
but web -100 corresponds to Flash -200 (Daru). Reuse that encoding for
source tombs/lairs. Chest rewards absent from the source remain approximations
using existing same-sprite contracts. No new summoner key costs are guessed.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import logging
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = '0168'
down_revision = '0167'
branch_labels = depends_on = None
spec = importlib.util.spec_from_file_location('web_arrivals_0167', Path(__file__).with_name('0167_web_arrivals.py'))
assert spec is not None and spec.loader is not None
arrival = importlib.util.module_from_spec(spec)
spec.loader.exec_module(arrival)
prev = arrival.prev
BACKUP = 'web_interactions_0168_backup'
REPORT = 'web_interactions_0168_report'
LOG = logging.getLogger(__name__)
PREFIX = 'no existing Flash interaction for sprite '


def translated_outcomes(row, item_ids, lair):
    result = []
    for entry in row['Param5'].split('|'):
        fields = entry.split(',')
        prev.require(len(fields) == 4 and all(v.lstrip('-').isdigit() for v in fields),
                     'unsupported source outcome encoding')
        kind, item, count, weight = map(int, fields)
        prev.require(weight > 0 and ((kind == -100 and item == 0 and count > 0)
                     or (kind == -300 and item in item_ids and count > 0)
                     or (kind == -500 and not lair and item == count == 0)),
                     'unsupported source outcome or missing reward item')
        if kind == -500:
            prev.require(bool(prev.source_ids(row)), 'tomb outcome lacks battle')
        result.append(f'{-200 if kind == -100 else kind},{item},{count},{weight}')
    return '|'.join(result)


def chest_donor(campaigns, data, mid, row):
    """Choose an existing usable reward contract, not just a matching sprite."""
    cid = int(data['campaign'])
    candidates = []
    for other in campaigns.values():
        oc = int(other['campaign'])
        generated = set(other.get('inventado', []))
        for m, entry in other['maps'].items():
            for n in entry['nodes']:
                if n['masterType'] != 61 or n['sonType'] != row['SonType']:
                    continue
                k = str(n['campDataId'])
                confirm = other.get('confirms', {}).get(k)
                chest = other.get('chests', {}).get(k)
                # Never copy an empty reward, battle, or unknown currency contract.
                if confirm and (confirm.get('drops') or confirm.get('pick')) and not confirm.get('cost'):
                    if n.get('param4') or n.get('param5') or n.get('param1') not in (-100, -300):
                        continue
                    if n['param1'] == -300 and (confirm['confirm'].get('itemTempId') != row['Param2'] or row['Param1'] != -300):
                        continue
                    if n['param1'] == -100 and (row['Param1'] not in (0, -100) or not n['param2']):
                        continue
                    part, contract = 'confirms', confirm
                elif chest and chest.get('drops') and row['Param1'] == row['Param2'] == 0 and not n.get('param4'):
                    part, contract = 'chests', chest
                else:
                    continue
                if k in other.get('wins', {}) or k in other.get('battles', {}):
                    continue
                score = (oc == cid, oc == cid and int(m) == mid,
                         (oc >= 9000) == (cid >= 9000), int(m) not in generated,
                         -abs(oc - cid), -int(k))
                candidates.append((score, n, part, contract))
    prev.require(bool(candidates), 'no usable same-sprite chest reward contract')
    _, node, part, contract = max(candidates, key=lambda x: x[0])
    return node, part, copy.deepcopy(contract)


def interaction(campaigns, item_ids, original, data, out, row, node, mid):
    ai = row['AI'].rsplit('.', 1)[-1]
    k = str(row['Id'])
    if ai in ('CNTombStoneAi', 'CNHoleAi'):
        lair = ai == 'CNHoleAi'
        prev.require(row['Param1'] == row['Param2'] == 0 and (lair or not row['Param4']),
                     'unsupported tomb/lair cost or dependency')
        prev.require(not lair or bool(prev.source_ids(row)), 'lair lacks initial battle')
        node['param5'] = translated_outcomes(row, item_ids, lair)
        name = row['NodeName_en'] or ('lair' if lair else 'tomb')
        body = f"You've discovered {name}! Would you like to explore?"
        node['param3'] = body
        out['confirms'][k] = {'confirm': dict(title='Note', body=body, mapId=mid, nodeId=int(k),
            itemTempId=0, itemCount=0, type=0)}
        if lair:
            out['wins'][k] = {'notify': True}
        elif '-500,0,0,' in node['param5']:
            out['confirms'][k]['notice'] = "You've startled a sentinel... begin battle!"
        return
    if ai == 'CNTreasureBoxAi' and row['SonType'] in (2201, 2202, 2203):
        donor, part, contract = chest_donor(campaigns, data, mid, row)
        for field in ('param1', 'param2', 'param3', 'param4', 'param5'):
            node[field] = copy.deepcopy(donor.get(field, node[field]))
        if part == 'confirms':
            contract['confirm'].update(nodeId=int(k), mapId=mid)
        out[part][k] = contract
        return
    # VIP, Pandora and summoners retain the original migration's checks.
    original(data, out, row, node, mid)


def retry(campaigns, bundle, templates, item_ids, rejected):
    current = copy.deepcopy(campaigns)
    reports = []
    original = prev.copy_interaction
    # This is a private module loaded for this migration, not a runtime patch.
    prev.copy_interaction = lambda *args: interaction(current, item_ids, original, *args)
    try:
        for rec in bundle['maps']:
            cid, mid = rec['campaign'], rec['map']
            if (cid, mid) not in rejected:
                continue
            data = current[cid]
            fixed = rec
            if any(n['MasterType'] == 62 and n['SonType'] == 2301 and not n['MoveToNodeIds']
                   and not n['BornPoints'] for n in rec['nodes']):
                try:
                    fixed = arrival.repair_record(rec)
                except prev.Incompatible:
                    pass  # keep the original record; planner rejects ambiguity
            planned, report = prev.plan({cid: data}, {**bundle, 'maps': [fixed]}, templates)
            row = report[0]
            if row['mode'] == 'layout':
                current[cid] = planned[cid]
                current[cid]['web_reconstruction'][str(mid)]['interaction_rewards'] = (
                    'Turkish tomb/lair outcomes; same-sprite existing chest contracts (approximate)')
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
        'SELECT campaign_id, map_id, reason FROM web_campaigns_0166_report WHERE mode != \'layout\''))
        if reason.startswith(PREFIX)}
    rejected.update((cid, mid) for cid, mid, reason in conn.execute(sa.text(
        'SELECT campaign_id, map_id, reason FROM web_arrivals_0167_report WHERE mode = \'unchanged\''))
        if reason.startswith(PREFIX))
    item_ids = {int(json.loads(raw)['TemplateId']) for (raw,) in conn.execute(sa.text(
        "SELECT n.attrs FROM template_nodes n JOIN template_nodes t ON n.parent_id=t.id WHERE t.tag='ItemTempInfos'"))}
    templates = prev.local_templates(lambda q, p: conn.execute(sa.text(q), p))
    current, reports = retry(campaigns, prev.read_bundle(), templates, item_ids, rejected)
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
    LOG.warning('0168 interaction retry: %d layouts, %d unchanged',
                sum(r['mode'] == 'layout' for r in reports), sum(r['mode'] == 'unchanged' for r in reports))
    for row in reports:
        if row['mode'] != 'layout':
            LOG.warning('0168 %s/%s unchanged: %s', row['campaign_id'], row['map_id'], row['reason'])


def downgrade():
    conn = op.get_bind()
    backup = sa.table(BACKUP, sa.column('campaign_id'), sa.column('original'), sa.column('after_sha256'))
    rows = conn.execute(sa.select(backup)).all()
    for cid, original, expected in rows:
        raw = conn.execute(sa.select(prev.CONTENTS.c.data).where(prev.CONTENTS.c.campaign_id == cid)).scalar_one()
        if prev.digest(json.loads(raw)) != expected:
            raise RuntimeError(f'campaign {cid} changed after 0168; refusing rollback')
    for cid, original, expected in rows:
        conn.execute(prev.CONTENTS.update().where(prev.CONTENTS.c.campaign_id == cid).values(data=original))
    op.drop_table(REPORT)
    op.drop_table(BACKUP)
