"""Check real source branch graphs on generated fixtures and shared route selection."""
import copy
import importlib.util

import pytest

from .test_web_campaigns_0166 import PATH, base, templates, map1311_fixture
from .test_web_summoners_0169 import items

spec = importlib.util.spec_from_file_location('web_branches_0171', PATH.with_name('0171_web_branches.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
route_spec = importlib.util.spec_from_file_location('campaign_routes', PATH.parents[3] / 'game/campaign_routes.py')
route = importlib.util.module_from_spec(route_spec)
route_spec.loader.exec_module(route)


def fixture(cid):
    source = m.bundle()
    t = templates()
    for r in source['maps']:
        t['MapInfos'][r['map']] = {'Id': r['map'], 'CampaignId': r['campaign'], **r['geometry']}
    for group, cat in [('heroes', 'GameHeroTemp'), ('pawns', 'PawnTempInfos')]:
        for tid, r in source[group].items():
            t[cat].setdefault(int(tid), {**r, 'TemplateId': int(tid), 'Live': 5040 if group == 'heroes' else 126000,
                                        'TemplateName': f'Enemy {tid}', 'Captain': 1})
            t['SkillTempInfos'].setdefault(int(r['DefaultSkill']), {})
    chain = list(m.FAMILIES[cid])
    data = {'campaign': cid, 'stages': [chain], 'inventado': chain, 'maps': {}, 'battles': {}, 'drops': {}}
    if cid == 1307:
        data['stages'].insert(0, [1551, 1552, 1553, 1554, 1555])
        data['maps']['1551'] = {'nodes': [], 'start': [1, 1], 'fog': {}}
    for mid in chain:
        r = next(r for r in source['maps'] if r['map'] == mid)
        nodes = [m.prev.make_node(n) for n in r['nodes']]
        data['maps'][str(mid)] = {'nodes': nodes, 'start': [1, 1], 'fog': {'fixture': True}}
        for n in r['nodes']:
            if n['MasterType'] in (41, 42, 61) and m.prev.source_ids(n):
                b = base(mid)
                if cid >= 9000:
                    b['soldiers'] = m.prev.units(b, 'soldiers')
                    b['battleType'] = 13
                data['battles'][str(n['Id'])] = b
    donor = map1311_fixture()
    for idx, sprite in [(9, 2202), (10, 2201)]:
        node = copy.deepcopy(donor['maps']['1311']['nodes'][0]); key = str(131100 + idx)
        node.update(campDataId=int(key), nodeId=int(key), masterType=61, sonType=sprite, param1=-100 if sprite == 2202 else 0,
                    param2=2000 if sprite == 2202 else 0, param3='Spend 2000 Gold?' if sprite == 2202 else '', param4='', param5='')
        donor['maps']['1311']['nodes'].append(node)
        if sprite == 2202:
            donor['confirms'][key] = {'confirm': {'nodeId': int(key), 'mapId': 1311, 'itemTempId': 0}, 'drops': [[-100, 4000]]}
        else:
            donor.setdefault('chests', {})[key] = {'drops': [[-100, 500]], 'notify': False}
    item_data = {**items(), 2040104: {}, 2040107: {}}
    return {cid: data, 1202: donor}, source, t, item_data


@pytest.mark.parametrize('cid', m.FAMILIES)
def test_all_routes_converge(cid):
    old, source, t, i = fixture(cid); before = copy.deepcopy(old)
    new, changed = m.rebuild_family(old, source, t, i, cid)
    first, *branches, final = m.FAMILIES[cid]
    assert set(changed) == set(m.FAMILIES[cid])
    assert new['stages'] == old[cid]['stages']
    assert old == before
    gates = new['branch_portals']; assert len(gates) == 1
    key = next(iter(gates)); assert new['portals'][key] == branches
    for mid in branches:
        assert [v for k, v in new['portals'].items() if m.prev.belongs(k, mid)] == [final]
    if cid == 1307:
        assert not any(m.prev.belongs(k, 1563) for k in new['battles'])
        assert new['maps']['1551'] == old[cid]['maps']['1551']
    if cid == 9110:
        assert new['battles']['222304']['heroes'][0]['tempId'] == 4103


def test_invalid_destination_leaves_family_unchanged():
    old, source, t, i = fixture(1307); before = copy.deepcopy(old)
    first = next(r for r in source['maps'] if r['map'] == 1561)
    next(n for n in first['nodes'] if n['Id'] == 156105)['MoveToNodeIds'] = [156201, 156301, 999901]
    with pytest.raises(m.prev.Incompatible):
        m.rebuild_family(old, source, t, i, 1307)
    assert old == before


def test_branch_selection_is_shared_and_stable(monkeypatch):
    choices = {}; maps = (1561, 1562, 1563, 1564, 1565)
    monkeypatch.setattr(route.random, 'choice', lambda options: options[-1])
    assert route.portal_target([1562, 1563, 1564], 156105, maps, choices) == 1564
    monkeypatch.setattr(route.random, 'choice', lambda options: pytest.fail('rerolled route'))
    assert route.portal_target([1562, 1563, 1564], 156105, maps, choices) == 1564
    assert route.portal_target([9999], 156105, maps, {}) is None
    assert route.portal_target(1565, 156408, maps, choices) == 1565


def test_upgrade_and_downgrade(monkeypatch):
    import json

    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    campaigns, source, t, i = fixture(1307)
    for cid in (9010, 9110):
        other, _, _, _ = fixture(cid)
        campaigns[cid] = other[cid]
    originals = {cid: json.dumps(data) for cid, data in campaigns.items()}
    with sa.create_engine('sqlite://').begin() as conn:
        conn.exec_driver_sql('CREATE TABLE campaign_contents (campaign_id INTEGER PRIMARY KEY, data TEXT)')
        for cid, raw in originals.items():
            conn.exec_driver_sql('INSERT INTO campaign_contents VALUES (?,?)', (cid, raw))
        conn.exec_driver_sql('CREATE TABLE template_nodes (id INTEGER PRIMARY KEY,parent_id INTEGER,tag TEXT,attrs TEXT)')
        conn.exec_driver_sql('INSERT INTO template_nodes VALUES (1,NULL,?,?)', ('ItemTempInfos', '{}'))
        for tid, item in i.items():
            conn.exec_driver_sql('INSERT INTO template_nodes(parent_id,tag,attrs) VALUES (1,?,?)', ('row', json.dumps({**item, 'TemplateId': tid})))
        monkeypatch.setattr(m, 'op', Operations(MigrationContext.configure(conn)))
        monkeypatch.setattr(m.prev, 'local_templates', lambda _: t)
        monkeypatch.setattr(m, 'bundle', lambda: source)
        m.upgrade()
        assert conn.exec_driver_sql(f'SELECT COUNT(*) FROM {m.BACKUP}').scalar_one() == 3
        for cid in m.FAMILIES:
            raw = conn.exec_driver_sql('SELECT data FROM campaign_contents WHERE campaign_id=?', (cid,)).scalar_one()
            assert json.loads(raw)['branch_portals']
        m.downgrade()
        assert dict(conn.exec_driver_sql('SELECT campaign_id,data FROM campaign_contents').all()) == originals
        assert not sa.inspect(conn).has_table(m.BACKUP)
