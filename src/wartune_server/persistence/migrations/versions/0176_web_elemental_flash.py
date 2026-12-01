"""Retry Elemental Forest using the actual Flash pawn fingerprints.

Web and Turkish Flash agree on identity/AI but not DefaultSkill or Live.
Preserve installed Flash stats/skills; do not substitute a web HP scale.
Add normal twins only if missing, using web t_s_herotemplate and the same
schema/model validation as 0175. No successful 0175 map is retried.
"""
from __future__ import annotations

import copy
import importlib.util
import logging
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = '0176'
down_revision = '0175'
branch_labels = depends_on = None
spec = importlib.util.spec_from_file_location('elemental_0175_retry', Path(__file__).with_name('0175_web_elemental.py'))
assert spec is not None and spec.loader is not None
old = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)
prev = old.prev
LOG = logging.getLogger(__name__)
# Isolated module: reuse the identical backup/report/rollback implementation.
old.BACKUP = 'web_elemental_0176_backup'
old.TEMPLATE_BACKUP = 'web_elemental_0176_templates'
old.REPORT = 'web_elemental_0176_report'
read_original = old.read_bundle
retry_original = old.retry

# Verified directly against Turkish Flash tempinfos.xml. In nightmare the
# SonType remains the normal-mode ID, whereas TemplateId is 5131/5132.
FLASH = {
    4131: ('monster036', 4122, 4131), 4132: ('monster031', 5132, 4132),
    5131: ('monster036', 4122, 4131), 5132: ('monster031', 5132, 4132),
}


def flash_fingerprint(tid):
    swf, ai, son = FLASH[tid]
    return dict(TemplateId=tid, Swf=swf, Level=80, DefaultSkill=10000,
                AI=ai, SonType=son, MasterType=101)


def adapt(bundle, templates):
    out = copy.deepcopy(bundle)
    for tid in FLASH:
        fp = flash_fingerprint(tid)
        if prev.identity_fields(templates['PawnTempInfos'].get(tid), fp):
            out['pawns'][str(tid)] = fp
    # The Turkish Flash export also lacks 3141/3142. Reconstruct those rows
    # from web source, retaining 0175's existing nightmare model check.
    for tid, name, passive in ((3141, 'Physical Immune · Cylon', 65999),
                              (3142, 'Magic Immune · Cylon', 66000)):
        row = copy.deepcopy(out['new_templates']['3143'])
        row.update(TemplateId=str(tid), AI=str(tid), TemplateName=name,
                   AddName='Twin of Water', Live='3000000', ResPath='boss035',
                   Icon='/head_boss035.jpg', SkillScript=f'65998,{passive}')
        out['new_templates'][str(tid)] = row
    return out


def retry(campaigns, bundle, templates, items):
    current, reports, added = retry_original(campaigns, adapt(bundle, templates), templates, items)
    for r in reports:
        if r['mode'] == 'layout':
            current[r['campaign_id']]['web_reconstruction'][str(r['map_id'])]['template_variant'] = (
                'Turkish Flash pawn fingerprint or original web fingerprint; installed Flash skills/HP retained; missing normal twins sourced from web')
    return current, reports, added


def upgrade():
    conn = op.get_bind()
    targets = set(conn.execute(sa.text(
        "SELECT campaign_id,map_id FROM web_elemental_0175_report WHERE mode='unchanged'"
    )).all())
    bundle = read_original()
    bundle['maps'] = [r for r in bundle['maps'] if (r['campaign'], r['map']) in targets]
    old.op = op
    old.read_bundle = lambda: bundle
    old.retry = retry
    try:
        old.upgrade()
        report = conn.execute(sa.text(f"SELECT campaign_id,map_id,mode,reason FROM {old.REPORT}")).all()
        LOG.warning("0176 Flash compatibility: %d layouts, %d unchanged",
                    sum(r.mode == 'layout' for r in report), sum(r.mode != 'layout' for r in report))
        for r in report:
            if r.mode != 'layout':
                LOG.warning("0176 %s/%s unchanged: %s", r.campaign_id, r.map_id, r.reason)
    finally:
        old.read_bundle = read_original
        old.retry = retry_original


def downgrade():
    old.op = op
    old.downgrade()
