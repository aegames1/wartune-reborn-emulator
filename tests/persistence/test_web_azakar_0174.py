"""Recover both source-defined forms and protect the existing campaign."""
import copy
import importlib.util
import json

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from .test_web_campaigns_0166 import PATH, base, map1311_fixture, templates

spec = importlib.util.spec_from_file_location('web_azakar_0174', PATH.with_name('0174_web_azakar.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
BUNDLE = m.read_bundle()
CASES = [(9012, 2253, 3123, 3124, 3000000, 2500000), (9112, 2263, 4123, 4124, 4800000, 3600000)]


def local_templates():
    t = templates()
    for r in BUNDLE['maps']:
        t['MapInfos'][r['map']] = {'Id': r['map'], 'CampaignId': r['campaign'], **r['geometry']}
    for group, cat in [('heroes', 'GameHeroTemp'), ('pawns', 'PawnTempInfos')]:
        for tid, fields in BUNDLE[group].items():
            t[cat][int(tid)] = {'TemplateId': int(tid), 'TemplateName': f'Enemy {tid}', 'Captain': 1, **fields}
            t['SkillTempInfos'][int(fields['DefaultSkill'])] = {'TemplateId': int(fields['DefaultSkill'])}
    return t


def fixture(cid, mid):
    r = next(r for r in BUNDLE['maps'] if r['map'] == mid)
    stage = [mid - 2, mid - 1, mid]
    n = m.prev.make_node(m.compat.normalize(r)['nodes'][1])
    b = base(mid)
    b['battleType'] = 13
    b['soldiers'] = [u for u in b['soldiers'] if u['side'] == 2]
    c = {'campaign': cid, 'stages': [stage], 'inventado': [mid],
         'maps': {str(x): {'nodes': [], 'start': [1, 1], 'fog': {}} for x in stage},
         'battles': {str(n['campDataId']): b}, 'drops': {}}
    c['maps'][str(mid)]['nodes'] = [n]
    return {cid: c, 1202: map1311_fixture()}, {**BUNDLE, 'maps': [r]}


@pytest.mark.parametrize('cid,mid,first,second,hp1,hp2', CASES)
def test_both_phases(cid, mid, first, second, hp1, hp2):
    old, bundle = fixture(cid, mid); before = copy.deepcopy(old)
    new, report = m.retry(old, bundle, local_templates(), {})
    assert report[0]['mode'] == 'layout', report
    c = new[cid]; parent, child = str(mid * 100 + 5), str(mid * 100 + 8)
    b = c['battles'][parent]; a = b['heroes'][0]; z = b['reinforce'][0][0]
    assert b['ordered_hero_waves'] is True
    assert (a['tempId'], a['hp'], a['pos']) == (first, hp1, 5)
    assert (z['tempId'], z['hp'], z['pos']) == (second, hp2, 5)
    assert a['livingId'] != z['livingId'] and a['heroId'] != z['heroId']
    assert child not in c['battles'] and child not in c['drops']
    assert m.prev.map_nodes(c, mid)[child]['state'] == 9
    assert c['maps'][str(mid)]['army']['hero'] == [first, second]
    assert second not in c['maps'][str(mid)]['army']['soldier']
    assert c['maps'][str(mid - 1)] == old[cid]['maps'][str(mid - 1)]
    assert old == before and new[1202] == old[1202]


def test_reject_wrong_phase_graph():
    old, bundle = fixture(9012, 2253); bundle = copy.deepcopy(bundle)
    next(n for n in bundle['maps'][0]['nodes'] if n['Id'] == 225308)['NodeState'] = 1
    new, report = m.retry(old, bundle, local_templates(), {})
    assert report[0]['mode'] == 'unchanged' and new == old


def test_reject_wrong_phase_template():
    old, bundle = fixture(9012, 2253); t = local_templates()
    t['GameHeroTemp'][3124]['Live'] -= 1
    new, report = m.retry(old, bundle, t, {})
    assert report[0]['mode'] == 'unchanged' and new == old


def test_upgrade_downgrade(monkeypatch):
    old, bundle = fixture(9012, 2253)
    with sa.create_engine('sqlite://').begin() as conn:
        conn.exec_driver_sql('CREATE TABLE campaign_contents (campaign_id INTEGER PRIMARY KEY, data TEXT)')
        for key, data in old.items():
            conn.exec_driver_sql('INSERT INTO campaign_contents VALUES (?,?)', (key, json.dumps(data)))
        conn.exec_driver_sql('CREATE TABLE template_nodes (id INTEGER PRIMARY KEY,parent_id INTEGER,tag TEXT,attrs TEXT)')
        monkeypatch.setattr(m, 'op', Operations(MigrationContext.configure(conn)))
        monkeypatch.setattr(m.prev, 'local_templates', lambda _: local_templates())
        monkeypatch.setattr(m, 'read_bundle', lambda: bundle)
        m.upgrade()
        assert conn.exec_driver_sql('SELECT mode FROM web_azakar_0174_report').scalar_one() == 'layout'
        assert json.loads(conn.exec_driver_sql('SELECT data FROM campaign_contents WHERE campaign_id=9012').scalar_one()) != old[9012]
        m.downgrade()
        assert conn.exec_driver_sql('SELECT data FROM campaign_contents WHERE campaign_id=9012').scalar_one() == json.dumps(old[9012])
        assert not sa.inspect(conn).has_table(m.REPORT)
