"""Regression tests for web interaction recovery."""
import copy
import importlib.util

import pytest

from .test_web_campaigns_0166 import BUNDLE, PATH, base, map1311_fixture, rec, templates

spec = importlib.util.spec_from_file_location('web_interactions_0168', PATH.with_name('0168_web_interactions.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def test_tomb_currency_translation():
    row = next(n for n in rec(1602)['nodes'] if n['Id'] == 160205)
    assert m.translated_outcomes(row, set(), False) == '-200,0,25000,25|-200,0,15000,25|-500,0,0,50'


def test_lair_restores_three_waves_without_donor():
    old = map1311_fixture()
    del old['confirms']['131106']
    before = copy.deepcopy(old)
    current, report = m.retry({1202: old}, {**BUNDLE, 'maps': [rec(1311)]}, templates(), {2040104}, {(1202, 1311)})
    assert report[0]['mode'] == 'layout', report
    c = current[1202]
    n = m.prev.map_nodes(c, 1311)['131106']
    assert n['param5'] == '-300,2040104,1,50|-200,0,15000,50'
    assert len(c['battles']['131106']['reinforce']) == 2
    assert c['wins']['131106'] == {'notify': True}
    assert c['confirms']['131106']['confirm']['nodeId'] == 131106
    assert old == before


def test_missing_item_rejects_lair():
    row = next(n for n in rec(1311)['nodes'] if n['Id'] == 131106)
    with pytest.raises(m.prev.Incompatible):
        m.translated_outcomes(row, set(), True)


def test_chest_cross_campaign_preserves_key_and_reward():
    donor = map1311_fixture()
    row = next(n for n in rec(1311)['nodes'] if n['Id'] == 131105)
    old = {'campaign': 1203, 'maps': {}}
    node = m.prev.make_node(row)
    out = {'confirms': {}, 'chests': {}}
    m.interaction({1202: donor}, set(), m.prev.copy_interaction, old, out, row, node, 1311)
    assert out['confirms']['131105']['confirm']['itemTempId'] == 208005
    assert out['confirms']['131105']['drops'] == [[2130005, 1]]
    assert out['confirms']['131105']['confirm']['mapId'] == 1311
    assert donor['confirms']['131105']['confirm']['mapId'] == 3417


def test_only_retry_requested_maps():
    old = map1311_fixture()
    new, report = m.retry({1202: old}, {**BUNDLE, 'maps': [rec(1311)]}, templates(), set(), set())
    assert new == {1202: old} and not report


def test_real_final_map_after_arrival_fix():
    r = rec(1602)
    old = {'campaign': 1401, 'stages': [[1601, 1602]], 'inventado': [1602],
           'maps': {'1601': {'nodes': []}, '1602': {'nodes': [m.prev.make_node(n) for n in r['nodes']],
                    'start': [1, 1], 'fog': {}}}, 'battles': {'160202': base(1602, 2301)}, 'drops': {}}
    new, report = m.retry({1401: old}, {**BUNDLE, 'maps': [r]}, templates(), set(), {(1401, 1602)})
    assert report[0]['mode'] == 'layout', report
    c = new[1401]
    assert c['maps']['1602']['start'] == m.prev.start_of(m.arrival.repair_record(r)['nodes'][0])
    assert c['confirms']['160205']['notice']
    assert '160205' in c['battles']
    assert c['maps']['1601'] == old['maps']['1601']


def test_upgrade_downgrade(monkeypatch):
    import json
    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    old = map1311_fixture()
    del old['confirms']['131106']
    raw = json.dumps(old)
    with sa.create_engine('sqlite://').begin() as conn:
        conn.exec_driver_sql('CREATE TABLE campaign_contents (campaign_id INTEGER PRIMARY KEY, data TEXT)')
        conn.exec_driver_sql('INSERT INTO campaign_contents VALUES (?,?)', (1202, raw))
        conn.exec_driver_sql('CREATE TABLE web_campaigns_0166_report (campaign_id INTEGER,map_id INTEGER,mode TEXT,reason TEXT)')
        conn.exec_driver_sql('CREATE TABLE web_arrivals_0167_report (campaign_id INTEGER,map_id INTEGER,mode TEXT,reason TEXT)')
        conn.exec_driver_sql('INSERT INTO web_campaigns_0166_report VALUES (1202,1311,?,?)', ('formations', m.PREFIX + '2345'))
        conn.exec_driver_sql('CREATE TABLE template_nodes (id INTEGER PRIMARY KEY,parent_id INTEGER,tag TEXT,attrs TEXT)')
        conn.exec_driver_sql('INSERT INTO template_nodes VALUES (1,NULL,?,?)', ('ItemTempInfos', '{}'))
        conn.exec_driver_sql('INSERT INTO template_nodes VALUES (2,1,?,?)', ('row', json.dumps({'TemplateId': 2040104})))
        monkeypatch.setattr(m, 'op', Operations(MigrationContext.configure(conn)))
        monkeypatch.setattr(m.prev, 'local_templates', lambda _: templates())
        monkeypatch.setattr(m.prev, 'read_bundle', lambda: {**BUNDLE, 'maps': [rec(1311)]})
        m.upgrade()
        assert conn.exec_driver_sql('SELECT mode FROM web_interactions_0168_report').scalar_one() == 'layout'
        assert conn.exec_driver_sql('SELECT data FROM campaign_contents').scalar_one() != raw
        m.downgrade()
        assert conn.exec_driver_sql('SELECT data FROM campaign_contents').scalar_one() == raw
        assert not sa.inspect(conn).has_table(m.REPORT)
