"""Restore Roaring Wetlands' generated second-stage entrance and Daradon Lair.

Source 120106/120108/120109 contains 2+4+6 pawn 2092. Keep the existing
one quest item per matching pawn policy; award all waves on victory.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import logging
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = '0170'
down_revision = '0169'
branch_labels = depends_on = None
spec = importlib.util.spec_from_file_location('web_interactions_0168', Path(__file__).with_name('0168_web_interactions.py'))
assert spec is not None and spec.loader is not None
interactions = importlib.util.module_from_spec(spec)
spec.loader.exec_module(interactions)
prev = interactions.prev
CID, MID, LAIR, ITEM, PAWN = 1102, 1201, '120106', 2100009, 2092
BACKUP = 'web_lair_0170_backup'
LOG = logging.getLogger(__name__)


def retry(campaigns, bundle, templates, item_ids):
    original = prev.redistribute_drops

    def redistribute(old, new, mid):
        if mid != MID or int(old['campaign']) != CID:
            return original(old, new, mid)
        # This is an explicit exception for a known quest and source lair,
        # not a generic fallback that moves unrelated drops across maps.
        prev.require(any(int(r[0]) == ITEM for k, rows in old.get('drops', {}).items()
                         if prev.belongs(k, MID) for r in rows), 'expected existing collection drop missing')
        cleaned = copy.deepcopy(old)
        for key, rows in cleaned['drops'].items():
            if prev.belongs(key, MID):
                cleaned['drops'][key] = [r for r in rows if int(r[0]) != ITEM]
        original(cleaned, new, mid)
        b = new['battles'].get(LAIR, {})
        waves = [prev.units(b, 'soldiers'), *b.get('reinforce', [])]
        counts = [sum(int(u['side']) == 2 and int(u['tempId']) == PAWN for u in wave) for wave in waves]
        prev.require(counts == [2, 4, 6] and LAIR in new.get('wins', {}), 'unexpected source lair waves')
        new.setdefault('drops', {}).setdefault(LAIR, []).append([ITEM, sum(counts), 1.0])

    prev.redistribute_drops = redistribute
    try:
        return interactions.retry(campaigns, bundle, templates, item_ids, {(CID, MID)})
    finally:
        prev.redistribute_drops = original


def upgrade():
    conn = op.get_bind()
    originals = dict(conn.execute(sa.select(prev.CONTENTS.c.campaign_id, prev.CONTENTS.c.data)).all())
    campaigns = {cid: json.loads(raw) for cid, raw in originals.items()}
    backup = op.create_table(BACKUP, sa.Column('campaign_id', sa.Integer(), primary_key=True),
        sa.Column('original', sa.Text(), nullable=False), sa.Column('after_sha256', sa.String(64), nullable=False))
    item_ids = {int(json.loads(raw)['TemplateId']) for (raw,) in conn.execute(sa.text(
        "SELECT n.attrs FROM template_nodes n JOIN template_nodes t ON n.parent_id=t.id WHERE t.tag='ItemTempInfos'"))}
    templates = prev.local_templates(lambda q, p: conn.execute(sa.text(q), p))
    current, reports = retry(campaigns, prev.read_bundle(), templates, item_ids)
    if reports and reports[0]['mode'] == 'layout':
        data = current[CID]
        conn.execute(backup.insert().values(campaign_id=CID, original=originals[CID], after_sha256=prev.digest(data)))
        conn.execute(prev.CONTENTS.update().where(prev.CONTENTS.c.campaign_id == CID)
                     .values(data=json.dumps(data, ensure_ascii=False)))
        LOG.warning('0170 restored %s/%s: 12 quest items on complete lair victory', CID, MID)
    else:
        LOG.warning('0170 unchanged: %s', reports)


def downgrade():
    conn = op.get_bind()
    backup = sa.table(BACKUP, sa.column('campaign_id'), sa.column('original'), sa.column('after_sha256'))
    for cid, raw, expected in conn.execute(sa.select(backup)).all():
        current = conn.execute(sa.select(prev.CONTENTS.c.data).where(prev.CONTENTS.c.campaign_id == cid)).scalar_one()
        if prev.digest(json.loads(current)) != expected:
            raise RuntimeError(f'campaign {cid} changed after 0170; refusing rollback')
        conn.execute(prev.CONTENTS.update().where(prev.CONTENTS.c.campaign_id == cid).values(data=raw))
    op.drop_table(BACKUP)
