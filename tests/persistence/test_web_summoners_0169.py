"""Use frozen source rows and synthetic generated maps; no live DB required."""
import copy
import importlib.util
import json

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from .test_web_campaigns_0166 import BUNDLE, PATH, base, map1311_fixture, rec, templates

spec = importlib.util.spec_from_file_location('web_summoners_0169', PATH.with_name('0169_web_summoners.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
CASES = [(9003, 2054, [2051, 2052, 2053, 2054]), (9004, 2072, [2071, 2072, 2073, 2074, 2075]),
         (9006, 2133, [2131, 2132, 2133]), (9009, 2192, [2191, 2192, 2193]),
         (9011, 2233, [2231, 2232, 2233]), (9104, 2082, [2081, 2082, 2083, 2084, 2085]),
         (9106, 2143, [2141, 2142, 2143]), (9109, 2202, [2201, 2202, 2203]),
         (9111, 2243, [2241, 2242, 2243]), (9005, 2114, [2111, 2112, 2114]),
         (9105, 2124, [2121, 2122, 2124])]


def items():
    return {tid: {'TemplateId': tid, 'MasterType': 2, 'SonType': 208 if tid in (208005, 208012) else 212,
                  'Icon': icon} for tid, icon in m.ICONS.items()}


def fixture(cid, mid, stage):
    r = rec(mid)
    old = {'campaign': cid, 'stages': [stage], 'inventado': [mid],
           'maps': {str(x): {'nodes': [], 'start': [1, 1], 'fog': {}} for x in stage},
           'battles': {}, 'drops': {}}
    n = next(n for n in r['nodes'] if m.prev.source_ids(n) and n['MasterType'] == 42)
    old['maps'][str(mid)]['nodes'] = [m.prev.make_node(n)]
    b = base(mid)
    b['soldiers'] = [u for u in b['soldiers'] if u['side'] == 2]
    b['battleType'] = 13
    old['battles'][str(n['Id'])] = b
    # Existing usable Silver/Mystery chest models from prior migration fixtures.
    donor = map1311_fixture()
    node = copy.deepcopy(donor['maps']['1311']['nodes'][0])
    node.update(campDataId=131109, nodeId=131109, masterType=61, sonType=2202,
                param1=-100, param2=2000, param3='Spend 2000 Gold?', param4='', param5='')
    donor['maps']['1311']['nodes'].append(node)
    donor['confirms']['131109'] = {'confirm': {'nodeId': 131109, 'mapId': 1311, 'itemTempId': 0},
                                  'drops': [[-100, 4000]]}
    return {cid: old, 1202: donor}


@pytest.mark.parametrize('cid,mid,stage', CASES)
def test_recover_real_source_record(cid, mid, stage):
    old = fixture(cid, mid, stage)
    before = copy.deepcopy(old)
    current, reports = m.retry(old, {**BUNDLE, 'maps': [rec(mid)]}, templates(), items(), {(cid, mid)})
    assert reports[0]['mode'] == 'layout', reports
    assert old == before
    c = current[cid]
    assert c['stages'] == old[cid]['stages']
    assert current[1202] == old[1202]
    ns = m.prev.map_nodes(c, mid)
    for key, node in ns.items():
        if node['sonType'] == 2122:
            target = int(node['param4'])
            cost, _, rewards = m.BARNO[target]
            assert c['confirms'][key]['confirm']['itemCount'] == cost
            assert ns[str(target)]['state'] == 9
            assert c['drops'][str(target)] == [[t, n, 1.0] for t, n in rewards]
        if node['sonType'] == 2204:
            assert c['confirms'][key]['cost'] == [-600, 2000]
            assert c['confirms'][key]['drops'] == [list(x) for x in m.VIP[int(key)][1]]
    if mid in m.ENTRY_MAPS:
        assert ns[str(mid * 100 + 1)]['masterType'] == 40
        assert ns[str(mid * 100 + 1)]['state'] == 2


def test_wrong_item_identity_is_rejected():
    cid, mid, stage = CASES[0]
    old = fixture(cid, mid, stage)
    t = items()
    t[2129002]['Icon'] = 'incorrect'
    current, reports = m.retry(old, {**BUNDLE, 'maps': [rec(mid)]}, templates(), t, {(cid, mid)})
    assert reports[0]['mode'] == 'unchanged'
    assert 'reward item identity mismatch' in reports[0]['reason']
    assert current == old


def test_upgrade_downgrade(monkeypatch):
    cid, mid, stage = CASES[0]
    old = fixture(cid, mid, stage)
    with sa.create_engine('sqlite://').begin() as conn:
        conn.exec_driver_sql('CREATE TABLE campaign_contents (campaign_id INTEGER PRIMARY KEY, data TEXT)')
        for k, data in old.items():
            conn.exec_driver_sql('INSERT INTO campaign_contents VALUES (?,?)', (k, json.dumps(data)))
        conn.exec_driver_sql('CREATE TABLE web_interactions_0168_report (campaign_id INTEGER,map_id INTEGER,mode TEXT,reason TEXT)')
        conn.exec_driver_sql('INSERT INTO web_interactions_0168_report VALUES (9003,2054,?,?)',
                             ('unchanged', 'no existing Flash interaction for sprite 2122 (CNCallNpcAi)'))
        conn.exec_driver_sql('CREATE TABLE web_campaigns_0166_report (campaign_id INTEGER,map_id INTEGER,mode TEXT,reason TEXT)')
        conn.exec_driver_sql('CREATE TABLE template_nodes (id INTEGER PRIMARY KEY,parent_id INTEGER,tag TEXT,attrs TEXT)')
        conn.exec_driver_sql('INSERT INTO template_nodes VALUES (1,NULL,?,?)', ('ItemTempInfos', '{}'))
        for row in items().values():
            conn.exec_driver_sql('INSERT INTO template_nodes(parent_id,tag,attrs) VALUES (1,?,?)', ('row', json.dumps(row)))
        monkeypatch.setattr(m, 'op', Operations(MigrationContext.configure(conn)))
        monkeypatch.setattr(m.prev, 'local_templates', lambda _: templates())
        monkeypatch.setattr(m.prev, 'read_bundle', lambda: {**BUNDLE, 'maps': [rec(mid)]})
        m.upgrade()
        assert conn.exec_driver_sql('SELECT mode FROM web_summoners_0169_report').scalar_one() == 'layout'
        assert json.loads(conn.exec_driver_sql('SELECT data FROM campaign_contents WHERE campaign_id=9003').scalar_one()) != old[cid]
        m.downgrade()
        assert conn.exec_driver_sql('SELECT data FROM campaign_contents WHERE campaign_id=9003').scalar_one() == json.dumps(old[cid])
        assert not sa.inspect(conn).has_table(m.REPORT)
