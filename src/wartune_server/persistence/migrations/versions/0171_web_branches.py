"""Reconstruct three source branching stages atomically, without changing their stage indices.

Branch selection is uniform per run, shared by a party (not a captured probability).
1563 has no encounters; 222301's Soldiers='0' is the empty arrival marker.
Source: t_s_campaigndata, t_s_map, t_s_pawntemplate, t_s_herotemplate, and
VIP drop group 22970 (also used by 223307 and 224307 in 0169).
"""
from __future__ import annotations

import copy
import importlib.util
import json
import logging
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = '0171'
down_revision = '0170'
branch_labels = depends_on = None
spec = importlib.util.spec_from_file_location('web_summoners_0169', Path(__file__).with_name('0169_web_summoners.py'))
assert spec is not None and spec.loader is not None
summoners = importlib.util.module_from_spec(spec)
spec.loader.exec_module(summoners)
prev = summoners.prev
BACKUP = 'web_branches_0171_backup'
LOG = logging.getLogger(__name__)
FAMILIES = {1307: (1561, 1562, 1563, 1564, 1565),
            9010: (2211, 2212, 2213, 2214, 2215),
            9110: (2221, 2222, 2223, 2224, 2225)}


def bundle():
    data = prev.read_bundle()
    extra = json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf-8'))
    return {**data, 'maps': data['maps'] + extra['maps'],
            **{k: {**data[k], **extra[k]} for k in ('heroes', 'pawns')}}


def rebuild_family(campaigns, source, templates, items, cid):
    chain = FAMILIES[cid]
    first, *branches, final = chain
    old = campaigns[cid]
    prev.require(set(chain) <= set(old.get('inventado', [])), 'branch stage contains non-generated map')
    prev.require(any(tuple(s) == chain for s in old['stages']), 'unexpected existing stage membership')
    records = {r['map']: copy.deepcopy(r) for r in source['maps'] if r['campaign'] == cid and r['map'] in chain}
    prev.require(set(records) == set(chain), 'incomplete source stage')
    # Source treasure room has a stale NextNodeIds pointer to absent 156302.
    # No battle or dependency is lost; the next existing node is 156303.
    if cid == 1307:
        arrival = next(n for n in records[1563]['nodes'] if n['Id'] == 156301)
        prev.require(arrival['NextNodeIds'] == '156302' and
                     not any(n['Id'] == 156302 for n in records[1563]['nodes']) and
                     any(n['Id'] == 156303 for n in records[1563]['nodes']), 'unexpected treasure-room graph')
        arrival['NextNodeIds'] = '156303'
    by_node = {n['Id']: n for r in records.values() for n in r['nodes']}
    gates = {}
    for mid in chain:
        r = records[mid]
        prev.validate_source(old, r, source, templates)
        forwards = [n for n in r['nodes'] if n['MasterType'] == 62 and n['MoveToNodeIds']]
        prev.require(len(forwards) == int(mid != final), f'unexpected source gates on {mid}')
        if mid != final:
            gate = forwards[0]
            dests = [v // 100 for v in gate['MoveToNodeIds']]
            prev.require(dests == (branches if mid == first else [final]), 'unexpected source portal graph')
            prev.require(all(v in by_node and by_node[v]['MasterType'] == 62 and by_node[v]['SonType'] == 2301
                             for v in gate['MoveToNodeIds']), 'destination is not an arrival marker')
            gates[mid] = gate
    current = copy.deepcopy(old)
    original_interaction = prev.copy_interaction
    original_stage = prev.stage_for
    original_quest = prev.validate_quest_stage
    original_vip = dict(summoners.VIP)
    summoners.VIP.update({221108: (22970, [(2129006, 5), (2129700, 2)]),
                          222108: (22970, [(2129006, 5), (2129700, 2)])})
    prev.copy_interaction = lambda *args: summoners.interaction(campaigns, items, original_interaction, *args)
    # The old converter needs a linear path to build a single room. Use the
    # actual path through that room, then restore the entire source graph.
    prev.stage_for = lambda _data, mid: [first, branches[0] if mid in (first, final) else mid, final]
    # Quest targets are checked against the union of the actual source routes
    # after the atomic rebuild; they need not be in every random branch.
    prev.validate_quest_stage = lambda *_args: None
    changed = []
    try:
        for mid in chain:
            rec = copy.deepcopy(records[mid])
            existing = current.get('web_reconstruction', {}).get(str(mid), {})
            if existing.get('mode') == 'layout' and mid == final:
                continue  # already restored boss room
            if existing.get('mode') == 'layout' and mid in branches:
                # Skip only when the existing gate already has the source destination.
                if current.get('portals', {}).get(str(gates[mid]['Id'])) == final:
                    continue
            if mid == first:
                gate = next(n for n in rec['nodes'] if n['Id'] == gates[mid]['Id'])
                gate['MoveToNodeIds'] = gate['MoveToNodeIds'][:1]
            current = prev.full_map(current, rec, templates)
            changed.append(mid)
        current['portals'][str(gates[first]['Id'])] = branches
        for mid in branches:
            prev.require(current['portals'].get(str(gates[mid]['Id'])) == final, f'branch {mid} cannot reach boss')
        prev.require(any(n['masterType'] == 41 and str(n['campDataId']) in current['battles']
                         for n in current['maps'][str(final)]['nodes']), 'missing final boss')
        current.setdefault('branch_portals', {})[str(gates[first]['Id'])] = {'targets': branches, 'selection': 'uniform per run (inferred)'}
        for mid in changed:
            current['web_reconstruction'][str(mid)]['interaction_rewards'] = 'Turkish tomb/lair/VIP outcomes; existing chest costs/rewards approximate'
        # Check the entire existing stage (including all branches) for loss of
        # required kill targets, and retain all pre-existing reward item IDs.
        prev.stage_for = lambda _data, _mid: list(chain)
        original_quest(old, current, first)
        prev.require(old['stages'] == current['stages'], 'stage index changed')
        prev.require(all(old['maps'][k] == current['maps'][k] for k in old['maps'] if int(k) not in chain), 'unrelated map changed')
        return current, changed
    finally:
        prev.copy_interaction = original_interaction
        prev.stage_for = original_stage
        prev.validate_quest_stage = original_quest
        summoners.VIP.clear()
        summoners.VIP.update(original_vip)


def upgrade():
    conn = op.get_bind()
    originals = dict(conn.execute(sa.select(prev.CONTENTS.c.campaign_id, prev.CONTENTS.c.data)).all())
    campaigns = {cid: json.loads(raw) for cid, raw in originals.items()}
    source = bundle()
    items = {int(r['TemplateId']): r for (raw,) in conn.execute(sa.text(
        "SELECT n.attrs FROM template_nodes n JOIN template_nodes t ON n.parent_id=t.id WHERE t.tag='ItemTempInfos'"))
        for r in [json.loads(raw)]}
    templates = prev.local_templates(lambda q, p: conn.execute(sa.text(q), p))
    backup = op.create_table(BACKUP, sa.Column('campaign_id', sa.Integer(), primary_key=True),
        sa.Column('original', sa.Text(), nullable=False), sa.Column('after_sha256', sa.String(64), nullable=False))
    for cid in FAMILIES:
        try:
            data, changed = rebuild_family(campaigns, source, templates, items, cid)
        except prev.Incompatible as exc:
            LOG.warning('0171 %s unchanged: %s', cid, exc)
            continue
        conn.execute(backup.insert().values(campaign_id=cid, original=originals[cid], after_sha256=prev.digest(data)))
        conn.execute(prev.CONTENTS.update().where(prev.CONTENTS.c.campaign_id == cid)
                     .values(data=json.dumps(data, ensure_ascii=False)))
        LOG.warning('0171 %s: restored branch graph; rebuilt maps %s', cid, changed)


def downgrade():
    conn = op.get_bind()
    backup = sa.table(BACKUP, sa.column('campaign_id'), sa.column('original'), sa.column('after_sha256'))
    rows = conn.execute(sa.select(backup)).all()
    for cid, raw, expected in rows:
        current = conn.execute(sa.select(prev.CONTENTS.c.data).where(prev.CONTENTS.c.campaign_id == cid)).scalar_one()
        if prev.digest(json.loads(current)) != expected:
            raise RuntimeError(f'campaign {cid} changed after 0171; refusing rollback')
    for cid, raw, _ in rows:
        conn.execute(prev.CONTENTS.update().where(prev.CONTENTS.c.campaign_id == cid).values(data=raw))
    op.drop_table(BACKUP)
