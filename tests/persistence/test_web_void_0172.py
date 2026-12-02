"""Verify actual source graph with synthetic prior generated data."""
import copy
import importlib.util
import json

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from .test_web_campaigns_0166 import PATH, base, rec, templates, BUNDLE, map1311_fixture
from .test_web_branches_0171 import route

spec = importlib.util.spec_from_file_location('web_void_0172', PATH.with_name('0172_web_void.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def fixture(cid):
    first = m.FAMILIES[cid]; chain = list(range(first, first + 5))
    data = {'campaign': cid, 'stages': [chain], 'inventado': chain, 'maps': {}, 'battles': {}, 'drops': {},
            'portals': {str(first * 100 + 4): first + 1, str((first + 1) * 100 + 5): first + 2}}
    for mid in chain:
        r = rec(mid)
        data['maps'][str(mid)] = {'nodes': [m.prev.make_node(n) for n in r['nodes']], 'start': [1, 1], 'fog': {}}
        for n in r['nodes']:
            if m.prev.source_ids(n):
                b = base(mid); b['soldiers'] = m.prev.units(b, 'soldiers'); b['battleType'] = 13
                data['battles'][str(n['Id'])] = b
    donor = map1311_fixture()
    items = {tid: {'TemplateId': tid, 'MasterType': 2, 'SonType': son, 'Icon': icon} for tid, (son, icon) in m.ITEMS.items()}
    return {cid: data, 1202: donor}, items


@pytest.mark.parametrize('cid', m.FAMILIES)
def test_source_graph_and_return(cid):
    campaigns, items = fixture(cid); before = copy.deepcopy(campaigns)
    new = m.rebuild_family(campaigns, BUNDLE, templates(), items, cid)
    first = m.FAMILIES[cid]; third, final, secret = first + 2, first + 3, first + 4
    gate = third * 100 + 12
    assert new['stages'] == [[first, first + 1, third, secret, final]]
    assert new['portals'][str(gate)] == secret
    assert new['portals'][str(secret * 100 + 1)] == third
    assert new['portals'][str(third * 100 + 5)] == final
    assert new['optional_portals'][str(gate)]['chance'] == 30
    assert m.prev.map_nodes(new, third)[str(gate)]['state'] == 16
    assert m.prev.map_nodes(new, secret)[str(secret * 100 + 5)]['masterType'] == 42
    assert m.prev.map_nodes(new, final)[str(final * 100 + 5)]['masterType'] == 41
    assert new['confirms'][str(secret * 100 + 3)]['pick'][0] == [[2129003, 1], [2040106, 1]]
    assert new['maps'][str(first)] == campaigns[cid]['maps'][str(first)]
    assert campaigns == before


@pytest.mark.parametrize('roll,available', [(29, True), (30, False)])
def test_shared_optional_roll(monkeypatch, roll, available):
    choices = {}; rules = {'207312': {'chance': 30, 'unlock_gate': 207305}}
    nodes = {207312: {'masterType': 62, 'state': 16}, 207302: {'masterType': 42, 'param4': '207305'}}
    other = copy.deepcopy(nodes)
    monkeypatch.setattr(route.random, 'randrange', lambda _: roll)
    route.enable_optional_portals(nodes, rules, choices)
    monkeypatch.setattr(route.random, 'randrange', lambda _: pytest.fail('rerolled portal'))
    route.enable_optional_portals(other, rules, choices)
    assert nodes == other
    assert ('207312' in nodes[207302]['param4']) == available
    assert nodes[207312]['state'] == 16


def test_rollback(monkeypatch):
    campaigns, items = fixture(9004); other, _ = fixture(9104); campaigns[9104] = other[9104]
    originals = {cid: json.dumps(data) for cid, data in campaigns.items()}
    with sa.create_engine('sqlite://').begin() as conn:
        conn.exec_driver_sql('CREATE TABLE campaign_contents (campaign_id INTEGER PRIMARY KEY, data TEXT)')
        for cid, raw in originals.items():
            conn.exec_driver_sql('INSERT INTO campaign_contents VALUES (?,?)', (cid, raw))
        conn.exec_driver_sql('CREATE TABLE template_nodes (id INTEGER PRIMARY KEY,parent_id INTEGER,tag TEXT,attrs TEXT)')
        conn.exec_driver_sql('INSERT INTO template_nodes VALUES (1,NULL,?,?)', ('ItemTempInfos', '{}'))
        for item in items.values():
            conn.exec_driver_sql('INSERT INTO template_nodes(parent_id,tag,attrs) VALUES (1,?,?)', ('row', json.dumps(item)))
        monkeypatch.setattr(m, 'op', Operations(MigrationContext.configure(conn)))
        monkeypatch.setattr(m.prev, 'local_templates', lambda _: templates())
        m.upgrade()
        assert conn.exec_driver_sql(f'SELECT COUNT(*) FROM {m.BACKUP}').scalar_one() == 2
        m.downgrade()
        assert dict(conn.exec_driver_sql('SELECT campaign_id,data FROM campaign_contents').all()) == originals


def test_return_preserves_all_state_and_isolated_runs():
    from types import SimpleNamespace

    content = {'return_spawns': {'2073': [87, 58], '2075': [17, 83]}}
    run = SimpleNamespace(visited_maps={}); other = SimpleNamespace(visited_maps={})
    current = SimpleNamespace(map_id=2073, pos=(80, 12), nodes={207302: {'state': 8}},
                              talked={207306}, fallen={'1': [(208012, 6)]}, buffs=[1701])
    room = SimpleNamespace(map_id=2075, pos=(20, 20), nodes={207505: {'state': 8}}, talked={207503, 207504})
    route.remember_map(run, content, current)
    route.remember_map(run, content, room)
    assert route.revisit_map(run, content, 2073) is current
    assert current.pos == (87, 58)
    assert current.nodes[207302]['state'] == 8 and current.talked == {207306}
    assert current.fallen and current.buffs == [1701]
    assert route.revisit_map(run, content, 2075) is room
    assert room.nodes[207505]['state'] == 8 and room.talked == {207503, 207504}
    assert route.revisit_map(other, content, 2073) is None
    route.remember_map(run, content, SimpleNamespace(map_id=2074))
    assert route.revisit_map(run, content, 2074) is None
