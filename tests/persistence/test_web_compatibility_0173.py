"""Regression tests for web empty formations and the two Flash variants."""
import copy
import importlib.util
import json

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from .test_web_campaigns_0166 import PATH, base, map1311_fixture, templates

spec = importlib.util.spec_from_file_location('web_compatibility_0173', PATH.with_name('0173_web_compatibility.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
BUNDLE = m.read_bundle()
CASES = [(1407, 1712, [1711, 1712]), (1602, 1893, [1891, 1892, 1893]),
         (9012, 2251, [2251, 2252, 2253]), (9012, 2252, [2251, 2252, 2253]),
         (9112, 2261, [2261, 2262, 2263]), (9112, 2262, [2261, 2262, 2263])]


def local_templates():
    t = templates()
    for r in BUNDLE['maps']:
        t['MapInfos'][r['map']] = {'Id': r['map'], 'CampaignId': r['campaign'], **r['geometry']}
    for group, cat in [('heroes', 'GameHeroTemp'), ('pawns', 'PawnTempInfos')]:
        for tid, fields in BUNDLE[group].items():
            t[cat][int(tid)] = {'TemplateId': int(tid), 'TemplateName': f'Enemy {tid}', 'Captain': 1,
                'Live': 50000 if group == 'heroes' else 1000000, **fields}
            t['SkillTempInfos'][int(fields['DefaultSkill'])] = {'TemplateId': int(fields['DefaultSkill'])}
    return t


def items():
    return {2129800: {'MasterType': 2, 'SonType': 212, 'Icon': '/compose_80EX_stone.png'}}


def fixture(cid, mid, stage):
    rec = next(r for r in BUNDLE['maps'] if r['map'] == mid)
    source = {**BUNDLE, 'maps': [rec]}
    n = next(n for n in m.normalize(rec)['nodes'] if n['MasterType'] == 42)
    b = base(mid)
    if cid >= 9000:
        b['battleType'] = 13
        b['soldiers'] = [u for u in b['soldiers'] if u['side'] == 2]
    old = {'campaign': cid, 'stages': [stage], 'inventado': [mid],
           'maps': {str(x): {'nodes': [], 'start': [1, 1], 'fog': {}} for x in stage},
           'battles': {str(n['Id']): b}, 'drops': {}}
    old['maps'][str(mid)]['nodes'] = [m.prev.make_node(n)]
    donor = map1311_fixture()
    silver = copy.deepcopy(donor['maps']['1311']['nodes'][0])
    silver.update(campDataId=131109, nodeId=131109, masterType=61, sonType=2202,
                  param1=-100, param2=2000, param3='Spend 2000 Gold?', param4='', param5='')
    donor['maps']['1311']['nodes'].append(silver)
    donor['confirms']['131109'] = {'confirm': {'nodeId': 131109, 'mapId': 1311, 'itemTempId': 0},
                                  'drops': [[-100, 4000]]}
    return {cid: old, 1202: donor}, source


@pytest.mark.parametrize('cid,mid,stage', CASES)
def test_layout(cid, mid, stage):
    old, source = fixture(cid, mid, stage)
    before = copy.deepcopy(old)
    new, reports = m.retry(old, source, local_templates(), items())
    assert reports[0]['mode'] == 'layout', reports
    assert old == before and new[1202] == old[1202]
    c = new[cid]
    assert c['stages'] == old[cid]['stages']
    for r in m.normalize(source['maps'][0])['nodes']:
        if m.prev.source_ids(r):
            battle = c['battles'][str(r['Id'])]
            for kind, field in [('heroes', 'Heros'), ('soldiers', 'Soldiers')]:
                assert [(u['tempId'], u['pos']) for u in m.prev.units(battle, kind)] == m.prev.formation(r[field])
    for other in stage:
        if other != mid:
            assert c['maps'][str(other)] == old[cid]['maps'][str(other)]
    if mid in (2252, 2262):
        assert c['confirms'][str(mid * 100 + 6)]['drops'] == [[2129800, 3]]
    if mid == 1712:
        assert c['battles']['171204']['heroes'][0]['skillId'] == [60131]
    if mid == 1893:
        assert c['battles']['189302']['soldiers'][-1]['tempId'] == 2453


def test_wrong_flash_fingerprint_is_rejected():
    old, source = fixture(*CASES[0])
    t = local_templates()
    t['GameHeroTemp'][1361]['Live'] = 1
    new, reports = m.retry(old, source, t, items())
    assert reports[0]['mode'] == 'unchanged'
    assert 'template changed' in reports[0]['reason']
    assert new == old


def test_upgrade_downgrade(monkeypatch):
    cid, mid, stage = CASES[3]
    old, source = fixture(cid, mid, stage)
    with sa.create_engine('sqlite://').begin() as conn:
        conn.exec_driver_sql('CREATE TABLE campaign_contents (campaign_id INTEGER PRIMARY KEY, data TEXT)')
        for key, data in old.items():
            conn.exec_driver_sql('INSERT INTO campaign_contents VALUES (?,?)', (key, json.dumps(data)))
        conn.exec_driver_sql('CREATE TABLE template_nodes (id INTEGER PRIMARY KEY,parent_id INTEGER,tag TEXT,attrs TEXT)')
        conn.exec_driver_sql('INSERT INTO template_nodes VALUES (1,NULL,?,?)', ('ItemTempInfos', '{}'))
        conn.exec_driver_sql('INSERT INTO template_nodes VALUES (2,1,?,?)', ('row', json.dumps({'TemplateId': 2129800, **items()[2129800]})))
        monkeypatch.setattr(m, 'op', Operations(MigrationContext.configure(conn)))
        monkeypatch.setattr(m.prev, 'local_templates', lambda _: local_templates())
        monkeypatch.setattr(m, 'read_bundle', lambda: source)
        m.upgrade()
        assert conn.exec_driver_sql('SELECT mode FROM web_compatibility_0173_report').scalar_one() == 'layout'
        assert json.loads(conn.exec_driver_sql('SELECT data FROM campaign_contents WHERE campaign_id=9012').scalar_one()) != old[cid]
        m.downgrade()
        assert conn.exec_driver_sql('SELECT data FROM campaign_contents WHERE campaign_id=9012').scalar_one() == json.dumps(old[cid])
        assert not sa.inspect(conn).has_table(m.REPORT)
