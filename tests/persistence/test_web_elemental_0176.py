"""Regression for actual Flash data (rather than the web-only fixture)."""
import copy
import importlib.util
import json

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from .test_web_elemental_0175 import BUNDLE, fixtures, items, local, PATH

spec = importlib.util.spec_from_file_location('web_elemental_0176', PATH.with_name('0176_web_elemental_flash.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def flash():
    t = local()
    for tid in m.FLASH:
        t['PawnTempInfos'][tid].update(m.flash_fingerprint(tid))
    t['GameHeroTemp'].pop(3141)
    t['GameHeroTemp'].pop(3142)
    return t


def test_flash_variant_and_missing_twins():
    t = flash(); before = copy.deepcopy(t); old = fixtures()
    new, report, added = m.retry(old, BUNDLE, t, items())
    assert [r['mode'] for r in report] == ['layout', 'layout'], report
    assert set(added) == set(range(3141,3146))
    assert added[3141]['Live'] == '3000000'
    assert added[3142]['SkillScript'] == '65998,66000'
    assert t == before
    assert new[9013]['battles']['227102']['soldiers'][0]['skillId'] == [10000]


def test_wrong_sprite_or_ai_rejected():
    old = fixtures()
    for key, val in [('Swf', 'unrelated'), ('AI', 1234)]:
        t = flash(); t['PawnTempInfos'][4131][key] = val
        new, report, added = m.retry(old, BUNDLE, t, items())
        assert report[0]['mode'] == 'unchanged' and new[9013] == old[9013] and not added
        assert report[1]['mode'] == 'layout'


def test_existing_web_fingerprint_still_works():
    _, report, added = m.retry(fixtures(), BUNDLE, local(), items())
    assert [r['mode'] for r in report] == ['layout', 'layout']
    assert set(added) == {3143,3144,3145}


def test_retry_only_failed_maps_and_rollback(monkeypatch):
    originals = fixtures()
    with sa.create_engine('sqlite://').begin() as conn:
        conn.exec_driver_sql('CREATE TABLE campaign_contents (campaign_id INTEGER PRIMARY KEY,data TEXT)')
        for cid,c in originals.items():
            conn.exec_driver_sql('INSERT INTO campaign_contents VALUES (?,?)',(cid,json.dumps(c)))
        conn.exec_driver_sql('CREATE TABLE web_elemental_0175_report (campaign_id INTEGER,map_id INTEGER,mode TEXT,reason TEXT)')
        conn.exec_driver_sql("INSERT INTO web_elemental_0175_report VALUES (9013,2271,'unchanged','template changed'), (9113,2281,'layout','')")
        conn.exec_driver_sql('CREATE TABLE template_nodes (id INTEGER PRIMARY KEY,parent_id INTEGER,position INTEGER,tag TEXT,key_name TEXT,row_key TEXT,attrs TEXT)')
        conn.exec_driver_sql("INSERT INTO template_nodes VALUES (1,NULL,0,'GameHeroTemp','TemplateId',NULL,'{}'), (2,1,0,'GameHeroTempInfo',NULL,'4133','{}'), (3,NULL,1,'ItemTempInfos','TemplateId',NULL,'{}')")
        for i,row in enumerate(items().values(),4):
            conn.exec_driver_sql('INSERT INTO template_nodes VALUES (?,3,?,\'ItemTempInfo\',NULL,?,?)',(i,i,str(row['TemplateId']),json.dumps(row)))
        monkeypatch.setattr(m,'op',Operations(MigrationContext.configure(conn)))
        monkeypatch.setattr(m.prev,'local_templates',lambda _:flash())
        m.upgrade()
        assert conn.exec_driver_sql('SELECT campaign_id,mode FROM web_elemental_0176_report').all() == [(9013,'layout')]
        assert conn.exec_driver_sql('SELECT data FROM campaign_contents WHERE campaign_id=9113').scalar_one()==json.dumps(originals[9113])
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM template_nodes WHERE row_key IN ('3141','3142','3143','3144','3145')").scalar_one()==5
        m.downgrade()
        assert conn.exec_driver_sql('SELECT data FROM campaign_contents WHERE campaign_id=9013').scalar_one()==json.dumps(originals[9013])
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM template_nodes WHERE row_key IN ('3141','3142','3143','3144','3145')").scalar_one()==0
        assert conn.exec_driver_sql('SELECT COUNT(*) FROM web_elemental_0175_report').scalar_one()==2
