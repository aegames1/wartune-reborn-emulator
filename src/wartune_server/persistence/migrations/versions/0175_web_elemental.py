"""Recover Elemental Forest's source encounters and random final boss.

The three heroes at slot 5 are alternatives, not waves (2015/2016 guides;
7ROAD 2025 confirms symbiosis). Source normal bosses are missing in Flash;
add their web stats in the matching Flash schema and export the client XML.
Source MasterType 66 is adapted to the regular interactive monster role.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import logging
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = '0175'
down_revision = '0174'
branch_labels = depends_on = None
spec = importlib.util.spec_from_file_location('web_compatibility_0173', Path(__file__).with_name('0173_web_compatibility.py'))
assert spec is not None and spec.loader is not None
compat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compat)
prev = compat.prev
BACKUP = 'web_elemental_0175_backup'
TEMPLATE_BACKUP = 'web_elemental_0175_templates'
REPORT = 'web_elemental_0175_report'
LOG = logging.getLogger(__name__)
TARGETS = {(9013, 2271): (3141, 3142, 3143, 3144, 3145), (9113, 2281): (4131, 4132, 4133, 4134, 4135)}


def read_bundle():
    return json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf-8'))


def configure_hero(hero, bundle, templates, passives=()):
    ai = bundle['ai'][str(hero['tempId'])]
    skills = list(ai['Skills'])
    available = list(dict.fromkeys([*skills, *ai['BottomSkills'], *passives, *([ai['CrazySkill']] if ai['CrazySkill'] else [])]))
    prev.require(bool(skills) and all(int(k) in templates['SkillTempInfos'] for k in available),
                 f"missing source AI skill for {hero['tempId']}")
    hero['skillId'] = available
    hero['follow'] = skills
    hero['source_ai'] = copy.deepcopy(ai)


def reconstruct(data, raw, bundle, templates, items):
    cid, mid = raw['campaign'], raw['map']
    a, b, *alternatives = TARGETS[(cid, mid)]
    rec = compat.normalize(raw)
    nodes = {n['Id']: n for n in rec['nodes']}
    twins, gate = nodes[mid*100+4], nodes[mid*100+7]
    prev.require(twins['MasterType'] == 66 and twins['NodeState'] == 1
                 and prev.formation(twins['Heros']) == [(a, 8), (b, 4)] and not twins['Soldiers'],
                 'unexpected twin formation')
    prev.require(gate['MasterType'] == 41 and gate['Param1'] == 1
                 and prev.formation(gate['Heros']) == [(t, 5) for t in alternatives] and not gate['Soldiers'],
                 'unexpected random boss alternatives')
    # Each alternative is independently validated as a real one-slot encounter.
    for tid in alternatives:
        gate['Heros'] = f'{tid},5'
        prev.validate_source(data, rec, bundle, templates)
    gate['Heros'] = f'{alternatives[0]},5'
    twins['MasterType'] = 42
    # The existing generated map has unrelated Graveyard shadow-stone mechanics.
    # Remove only generated local switch data; all other maps remain unchanged.
    clean = copy.deepcopy(data)
    for section in ('switches', 'maze_chests'):
        clean[section] = {k: v for k, v in clean.get(section, {}).items() if not prev.belongs(k, mid)}
    out = prev.full_map(clean, rec, templates)
    tk, gk = str(twins['Id']), str(gate['Id'])
    tb = out['battles'][tk]
    th = prev.units(tb, 'heroes')
    prev.require([h['tempId'] for h in th] == [a, b], 'unexpected reconstructed twins')
    configure_hero(th[0], bundle, templates, (65998, 65999))
    configure_hero(th[1], bundle, templates, (65998, 66000))
    tb['symbiosis'] = {'physical_immune': th[0]['livingId'], 'magic_immune': th[1]['livingId']}
    variants = []
    for tid in alternatives:
        gate['Heros'] = f'{tid},5'
        variant = prev.rebuild_battle(out['battles'][gk], gate, templates, mid, {})
        hero = prev.units(variant, 'heroes')[0]
        configure_hero(hero, bundle, templates)
        variant['gpBonus'] = gate['HeroGP']
        variants.append(variant)
    out['battles'][gk] = copy.deepcopy(variants[0])
    out.setdefault('random_bosses', {})[gk] = variants
    out['maps'][str(mid)]['army']['hero'] = sorted(set(out['maps'][str(mid)]['army']['hero']) | set(alternatives))
    for tid, count, _ in bundle['drops'][tk] + bundle['final_pools'][gk]:
        prev.require(count > 0 and prev.identity_fields(items.get(tid), bundle['items'][str(tid)]), f'item identity mismatch: {tid}')
    out.setdefault('drops', {}).setdefault(tk, [])
    # Keep any pre-existing quest drops, replace only source-defined material rows.
    new_items = {r[0] for r in bundle['drops'][tk]}
    out['drops'][tk] = [r for r in out['drops'][tk] if r[0] not in new_items] + copy.deepcopy(bundle['drops'][tk])
    out.setdefault('random_boss_drops', {})[gk] = copy.deepcopy(bundle['final_pools'][gk])
    for row in rec['nodes']:
        key = str(row['Id'])
        if key in out['battles']:
            out['battles'][key]['gpBonus'] = row['HeroGP']
    out['web_reconstruction'][str(mid)]['elemental_forest'] = {
        'source': 'web node/hero/AI/drop tables; historical Elemental Forest guides',
        'twin_role': 'web MasterType 66 adapted to Flash regular monster 42',
        'random_boss': 'uniform once per party run (probabilities unavailable)',
        'rewards': 'guaranteed twin drops; one weighted choice from completion group (AppearType 4 inferred)',
        'ai': 'source rotations, HP threshold and enrage turn; specialized target/buff effects not fully implemented',
    }
    prev.validate_quest_stage(data, out, mid)
    return out


def retry(campaigns, bundle, templates, items):
    current = copy.deepcopy(campaigns)
    reports, inserted = [], {}
    original = prev.copy_interaction
    prev.copy_interaction = lambda *args: compat.summoners.interaction(current, items, original, *args)
    try:
        for raw in bundle['maps']:
            cid, mid = raw['campaign'], raw['map']
            try:
                prev.require((cid, mid) in TARGETS and cid in current, 'unexpected/missing campaign')
                local = {**templates, 'GameHeroTemp': dict(templates['GameHeroTemp'])}
                proposed = {}
                for tid in TARGETS[(cid, mid)]:
                    if tid not in local['GameHeroTemp'] and str(tid) in bundle['new_templates']:
                        row = bundle['new_templates'][str(tid)]
                        # Confirm matching local nightmare model before adding a web-only normal row.
                        prev.require(prev.identity_fields(local['GameHeroTemp'].get(tid+990), bundle['heroes'][str(tid+990)]), 'missing matching Flash model')
                        local['GameHeroTemp'][tid] = proposed[tid] = copy.deepcopy(row)
                new = reconstruct(current[cid], raw, bundle, local, items)
                current[cid] = new
                inserted.update(proposed)
                mode, reason = 'layout', ''
            except prev.Incompatible as exc:
                mode, reason = 'unchanged', str(exc)
            reports.append(dict(campaign_id=cid, map_id=mid, mode=mode, reason=reason))
    finally:
        prev.copy_interaction = original
    return current, reports, inserted


def upgrade():
    conn = op.get_bind()
    originals = dict(conn.execute(sa.select(prev.CONTENTS.c.campaign_id, prev.CONTENTS.c.data)).all())
    campaigns = {cid: json.loads(raw) for cid, raw in originals.items()}
    templates = prev.local_templates(lambda q,p: conn.execute(sa.text(q),p))
    items = {int(r['TemplateId']): r for (raw,) in conn.execute(sa.text(
        "SELECT n.attrs FROM template_nodes n JOIN template_nodes t ON n.parent_id=t.id WHERE t.tag='ItemTempInfos'")) for r in [json.loads(raw)]}
    current, reports, inserted = retry(campaigns, read_bundle(), templates, items)
    backup = op.create_table(BACKUP, sa.Column('campaign_id', sa.Integer(), primary_key=True),
        sa.Column('original', sa.Text(), nullable=False), sa.Column('after_sha256', sa.String(64), nullable=False))
    tb = op.create_table(TEMPLATE_BACKUP, sa.Column('template_id', sa.Integer(), primary_key=True),
        sa.Column('attrs_sha256', sa.String(64), nullable=False))
    report = op.create_table(REPORT, sa.Column('campaign_id', sa.Integer(), primary_key=True),
        sa.Column('map_id', sa.Integer(), primary_key=True), sa.Column('mode', sa.String(16), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False))
    if inserted:
        parent = conn.execute(sa.text("SELECT id FROM template_nodes WHERE parent_id IS NULL AND tag='GameHeroTemp' AND key_name='TemplateId'")).scalar_one()
        position = conn.execute(sa.text('SELECT MAX(position) FROM template_nodes WHERE parent_id=:p'), {'p': parent}).scalar_one()
        node_id = conn.execute(sa.text('SELECT MAX(id) FROM template_nodes')).scalar_one()
        tag = conn.execute(sa.text('SELECT tag FROM template_nodes WHERE parent_id=:p ORDER BY position LIMIT 1'), {'p': parent}).scalar_one()
        for tid, row in sorted(inserted.items()):
            node_id += 1; position += 1
            conn.execute(sa.text('INSERT INTO template_nodes (id,parent_id,position,tag,key_name,row_key,attrs) VALUES (:i,:p,:pos,:tag,NULL,:key,:attrs)'),
                         dict(i=node_id,p=parent,pos=position,tag=tag,key=str(tid),attrs=json.dumps(row,ensure_ascii=False)))
            conn.execute(tb.insert().values(template_id=tid,attrs_sha256=prev.digest(row)))
    for cid, data in current.items():
        if data != campaigns[cid]:
            conn.execute(backup.insert().values(campaign_id=cid,original=originals[cid],after_sha256=prev.digest(data)))
            conn.execute(prev.CONTENTS.update().where(prev.CONTENTS.c.campaign_id==cid).values(data=json.dumps(data,ensure_ascii=False)))
    if reports:
        conn.execute(report.insert(),reports)
    LOG.warning('0175 Elemental Forest: %d layouts, %d unchanged, %d added hero templates',
                sum(r['mode']=='layout' for r in reports),sum(r['mode']=='unchanged' for r in reports),len(inserted))
    for r in reports:
        if r['mode'] != 'layout': LOG.warning('0175 %s/%s unchanged: %s',r['campaign_id'],r['map_id'],r['reason'])
    if inserted:
        LOG.warning('0175: export updated templates and synchronize Flash CDN tempinfos.xml before playing normal Elemental Forest')


def downgrade():
    conn = op.get_bind()
    backup = sa.table(BACKUP,sa.column('campaign_id'),sa.column('original'),sa.column('after_sha256'))
    rows = conn.execute(sa.select(backup)).all()
    for cid, raw, expected in rows:
        actual = conn.execute(sa.select(prev.CONTENTS.c.data).where(prev.CONTENTS.c.campaign_id==cid)).scalar_one()
        if prev.digest(json.loads(actual))!=expected: raise RuntimeError(f'campaign {cid} changed after 0175; refusing rollback')
    template_rows = conn.execute(sa.text(f'SELECT template_id, attrs_sha256 FROM {TEMPLATE_BACKUP}')).all()
    delete = []
    for tid, expected in template_rows:
        found = conn.execute(sa.text("SELECT n.id,n.attrs FROM template_nodes n JOIN template_nodes t ON n.parent_id=t.id WHERE t.tag='GameHeroTemp' AND n.row_key=:key"),{'key':str(tid)}).one()
        if prev.digest(json.loads(found[1]))!=expected: raise RuntimeError(f'hero template {tid} changed after 0175; refusing rollback')
        delete.append(found[0])
    for cid, raw, expected in rows:
        conn.execute(prev.CONTENTS.update().where(prev.CONTENTS.c.campaign_id==cid).values(data=raw))
    for node_id in delete:
        conn.execute(sa.text('DELETE FROM template_nodes WHERE id=:id'),{'id':node_id})
    op.drop_table(REPORT);op.drop_table(TEMPLATE_BACKUP);op.drop_table(BACKUP)
