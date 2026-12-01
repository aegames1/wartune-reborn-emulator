"""Restore the normal/nightmare Void, including its optional secret room.

Web t_s_campaigndata state 100/Param1=30 is treated as a 30% spawn chance
(inferred; historical Wartune Wiki The Void describes a random second gate).
Secret chest group 22040: guaranteed type 1 + one equally weighted type 4
row (inferred); rare type 3 not interpreted. Elite drops use corresponding
normal/nightmare bracket group 49004/49104; overlapping 49005 is unresolved.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import logging
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = '0172'
down_revision = '0171'
branch_labels = depends_on = None
spec = importlib.util.spec_from_file_location('web_summoners_0169', Path(__file__).with_name('0169_web_summoners.py'))
assert spec is not None and spec.loader is not None
summoners = importlib.util.module_from_spec(spec)
spec.loader.exec_module(summoners)
prev = summoners.prev
BACKUP = 'web_void_0172_backup'
LOG = logging.getLogger(__name__)
FAMILIES = {9004: 2071, 9104: 2081}
ITEMS = {2129003: (212, '/compose_stone_03.png'), 2040106: (204, '/stone_06.png'),
         2040107: (204, '/stone_07.png'), 2130005: (213, '/reward_005.png'),
         208012: (208, '/material_020.png'), 208008: (297, '/item_towerkey.png'),
         208014: (293, '/item_soulcrystal.png'), 2129400: (212, '/compose_40EX_stone.png')}
# All these AppearType=4 rows have Random=50 in group 22040.
CHOICES = [(2040106, 1), (2040107, 1), (2130005, 1), (2130005, 2),
           *((208012, n) for n in range(1, 6)), (208008, 1),
           *((208014, n) for n in (20, 30, 40, 50))]


def check_items(items, rewards):
    for tid, _ in rewards:
        son, icon = ITEMS[tid]
        row = items.get(tid, {})
        prev.require(str(row.get('MasterType')) == '2' and str(row.get('SonType')) == str(son)
                     and row.get('Icon') == icon, f'item identity mismatch: {tid}')


def rebuild_family(campaigns, source, templates, items, cid):
    first = FAMILIES[cid]
    second, third, final, secret = range(first + 1, first + 5)
    chain = [first, second, third, final, secret]
    old = campaigns[cid]
    prev.require(old['stages'] == [chain] and set(chain) <= set(old.get('inventado', [])),
                 'unexpected or captured Void stage')
    records = {r['map']: copy.deepcopy(r) for r in source['maps'] if r['campaign'] == cid and r['map'] in chain}
    prev.require(set(records) == set(chain), 'incomplete source stage')
    for mid in chain:
        prev.validate_source(old, records[mid], source, templates)
    gate = third * 100 + 12
    entrance = secret * 100 + 1
    gate_row = next(n for n in records[third]['nodes'] if n['Id'] == gate)
    back_row = next(n for n in records[secret]['nodes'] if n['Id'] == entrance)
    prev.require(gate_row['NodeState'] == 100 and gate_row['Param1'] == 30 and
                 gate_row['MoveToNodeIds'] == [entrance] and back_row['MoveToNodeIds'] == [gate],
                 'unexpected optional portal source')
    main_gate = next(n for n in records[third]['nodes'] if n['Id'] == third * 100 + 5)
    prev.require(main_gate['MoveToNodeIds'] == [final * 100 + 1], 'unexpected main exit')
    for mid, target in [(first, second), (second, third)]:
        prev.require(old.get('portals', {}).get(str(mid * 100 + (4 if mid == first else 5))) == target,
                     'earlier rooms not yet reconstructed')
    return_point = prev.start_of(gate_row)
    # The converter accepts a linear main path. Build the third and boss rooms
    # using the real path, and the optional room as a separate two-room path.
    current = copy.deepcopy(old)
    original_interaction = prev.copy_interaction
    original_stage = prev.stage_for
    original_quest = prev.validate_quest_stage

    def interaction(data, out, row, node, mid):
        if mid == secret and row['Id'] in (secret * 100 + 3, secret * 100 + 4):
            prev.require(row['AI'].endswith('CNTreasureBoxAi') and row['Param1'] == row['Param2'] == 0,
                         'unexpected secret chest contract')
            check_items(items, [(2129003, 1), *CHOICES])
            body = f"Open {row['NodeName_en']}?"
            node['param3'] = body
            out['confirms'][str(row['Id'])] = {'confirm': dict(title='Note', body=body, mapId=mid,
                nodeId=row['Id'], itemTempId=0, itemCount=0, type=0),
                'pick': [[[2129003, 1], [tid, count]] for tid, count in CHOICES]}
            return
        summoners.interaction(campaigns, items, original_interaction, data, out, row, node, mid)

    try:
        prev.copy_interaction = interaction
        prev.stage_for = lambda _data, mid: [third, secret] if mid == secret else [first, second, third, final]
        prev.validate_quest_stage = lambda *_args: None
        third_rec = copy.deepcopy(records[third])
        third_rec['nodes'] = [n for n in third_rec['nodes'] if n['Id'] != gate]
        current = prev.full_map(current, third_rec, templates)
        current = prev.full_map(current, records[final], templates)
        secret_rec = copy.deepcopy(records[secret])
        elite = next(n for n in secret_rec['nodes'] if n['Id'] == secret * 100 + 5)
        prev.require(elite['MasterType'] == 42 and elite['Heros'] and not elite['Soldiers'], 'unexpected secret elite')
        # Temporarily satisfy full_map's boss-room requirement; preserve the
        # source role after conversion so this optional elite cannot end a run.
        elite['MasterType'] = 41
        current = prev.full_map(current, secret_rec, templates)
        ns = prev.map_nodes(current, secret)
        ns[str(elite['Id'])]['masterType'] = 42
        ns[str(entrance)]['state'] = 1
        optional = prev.make_node(gate_row)
        optional['state'] = 16
        current['maps'][str(third)]['nodes'].append(optional)
        current['portals'][str(gate)] = secret
        current['portals'][str(entrance)] = third
        current['optional_portals'] = {str(gate): {'chance': gate_row['Param1'], 'unlock_gate': main_gate['Id']}}
        current['return_spawns'] = {str(third): return_point, str(secret): current['maps'][str(secret)]['start']}
        # Existing finish test uses the last map, so put optional map before final.
        current['stages'] = [[first, second, third, secret, final]]
        elite_rewards = [(208012, 6), (2129003, 5)] + ([(2129400, 5)] if cid == 9104 else [])
        check_items(items, elite_rewards)
        current.setdefault('drops', {}).setdefault(str(elite['Id']), []).extend([tid, n, 1.0] for tid, n in elite_rewards)
        current['web_reconstruction'][str(secret)]['interaction_rewards'] = 'web 22040 type1 + one type4 (inferred); rare type3 omitted; elite bracket group 49004/49104'
        current['web_reconstruction'][str(third)]['optional_portal'] = '30% inferred from state100/Param1=30; persistent return'
        prev.stage_for = lambda _data, _mid: chain
        original_quest(old, current, third)
        prev.require(all(old['maps'][str(m)] == current['maps'][str(m)] for m in (first, second)), 'earlier map changed')
        return current
    finally:
        prev.copy_interaction = original_interaction
        prev.stage_for = original_stage
        prev.validate_quest_stage = original_quest


def upgrade():
    conn = op.get_bind()
    originals = dict(conn.execute(sa.select(prev.CONTENTS.c.campaign_id, prev.CONTENTS.c.data)).all())
    campaigns = {cid: json.loads(raw) for cid, raw in originals.items()}
    source = prev.read_bundle()
    items = {int(r['TemplateId']): r for (raw,) in conn.execute(sa.text(
        "SELECT n.attrs FROM template_nodes n JOIN template_nodes t ON n.parent_id=t.id WHERE t.tag='ItemTempInfos'"))
        for r in [json.loads(raw)]}
    templates = prev.local_templates(lambda q, p: conn.execute(sa.text(q), p))
    backup = op.create_table(BACKUP, sa.Column('campaign_id', sa.Integer(), primary_key=True),
        sa.Column('original', sa.Text(), nullable=False), sa.Column('after_sha256', sa.String(64), nullable=False))
    for cid in FAMILIES:
        try:
            data = rebuild_family(campaigns, source, templates, items, cid)
        except prev.Incompatible as exc:
            LOG.warning('0172 %s unchanged: %s', cid, exc)
            continue
        conn.execute(backup.insert().values(campaign_id=cid, original=originals[cid], after_sha256=prev.digest(data)))
        conn.execute(prev.CONTENTS.update().where(prev.CONTENTS.c.campaign_id == cid)
                     .values(data=json.dumps(data, ensure_ascii=False)))
        LOG.warning('0172 %s: restored main path, secret room and persistent return', cid)


def downgrade():
    conn = op.get_bind()
    backup = sa.table(BACKUP, sa.column('campaign_id'), sa.column('original'), sa.column('after_sha256'))
    rows = conn.execute(sa.select(backup)).all()
    for cid, raw, expected in rows:
        current = conn.execute(sa.select(prev.CONTENTS.c.data).where(prev.CONTENTS.c.campaign_id == cid)).scalar_one()
        if prev.digest(json.loads(current)) != expected:
            raise RuntimeError(f'campaign {cid} changed after 0172; refusing rollback')
    for cid, raw, _ in rows:
        conn.execute(prev.CONTENTS.update().where(prev.CONTENTS.c.campaign_id == cid).values(data=raw))
    op.drop_table(BACKUP)
