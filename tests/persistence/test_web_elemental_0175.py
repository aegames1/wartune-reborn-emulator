"""Source layout, missing-template installation and isolated runtime rules."""
from __future__ import annotations

import copy
import importlib.util
import json
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from .test_web_campaigns_0166 import PATH, base, templates

spec = importlib.util.spec_from_file_location('web_elemental_0175', PATH.with_name('0175_web_elemental.py'))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
BUNDLE = m.read_bundle()
rs = importlib.util.spec_from_file_location('elemental_forest', PATH.parents[3] / 'game/elemental_forest.py')
rules = importlib.util.module_from_spec(rs); rs.loader.exec_module(rules)


def local():
    t = templates()
    for rec in BUNDLE['maps']:
        t['MapInfos'][rec['map']] = {'Id': rec['map'], 'CampaignId': rec['campaign'], **rec['geometry']}
    for key, f in BUNDLE['heroes'].items():
        tid = int(key)
        if key not in BUNDLE['new_templates']:
            t['GameHeroTemp'][tid] = {'TemplateId': tid, 'TemplateName': 'Hero', 'Captain': 4, 'Live': 5000000, **f}
        t['SkillTempInfos'][int(f['DefaultSkill'])] = {}
        ai = BUNDLE['ai'][key]
        for skill in [*ai['Skills'], *ai['BottomSkills'], ai['CrazySkill'], 65998,65999,66000]:
            t['SkillTempInfos'][skill] = {}
    for key, f in BUNDLE['pawns'].items():
        t['PawnTempInfos'][int(key)] = {'Live':6000000, **f}
        t['SkillTempInfos'][int(f['DefaultSkill'])] = {}
    return t


def items():
    return {int(k): {'TemplateId':int(k), **v} for k,v in BUNDLE['items'].items()}


def fixtures():
    out = {}
    for rec in BUNDLE['maps']:
        mid,cid = rec['map'],rec['campaign']; node = m.prev.make_node(m.compat.normalize(rec)['nodes'][1]); b=base(mid)
        b['battleType']=13; b['soldiers']=[u for u in b['soldiers'] if u['side']==2]
        out[cid]={'campaign':cid,'stages':[[mid]],'inventado':[mid], 'maps':{str(mid):{'nodes':[node], 'start':[1,1],'fog':{}}},'battles':{str(node['campDataId']):b},'drops':{}}
    return out


def test_reconstruct_both():
    old = fixtures(); before=copy.deepcopy(old); t=local(); current,reports,added=m.retry(old,BUNDLE,t,items())
    assert [r['mode'] for r in reports]==['layout','layout'],reports
    assert set(added)=={3143,3144,3145} and not set(added)&t['GameHeroTemp'].keys()
    for (cid,mid),ids in m.TARGETS.items():
        c=current[cid]; tw=str(mid*100+4); gate=str(mid*100+7)
        assert [h['tempId'] for h in c['battles'][tw]['heroes']]==list(ids[:2])
        assert c['battles'][tw]['symbiosis']
        assert [[(h['tempId'],h['pos']) for h in b['heroes']] for b in c['random_bosses'][gate]]==[[(tid,5)] for tid in ids[2:]]
        assert c['drops'][tw]==BUNDLE['drops'][tw] and c['random_boss_drops'][gate]==BUNDLE['final_pools'][gate]
        assert c['maps'][str(mid)]['army']['hero']==sorted(ids)
        assert all(h['follow'] for b in c['random_bosses'][gate] for h in b['heroes'])
    assert old==before


def test_reject_wrong_source():
    old=fixtures(); bundle=copy.deepcopy(BUNDLE);bundle['maps'][0]['nodes'][6]['Heros']='3143,5|3144,4|3145,5'
    current,reports,added=m.retry(old,bundle,local(),items())
    assert reports[0]['mode']=='unchanged' and current[9013]==old[9013] and not added


def test_missing_skill_rejected_without_inserting_templates():
    old=fixtures();t=local();del t['SkillTempInfos'][67622]
    new,reports,added=m.retry(old,BUNDLE,t,items())
    assert reports[0]['mode']=='unchanged' and new[9013]==old[9013] and not added


def test_choice_stable(monkeypatch):
    monkeypatch.setattr(rules.random,'randrange',lambda _:2)
    opts=[{'id':i} for i in range(3)];choices={}
    assert rules.choose_boss(opts,227107,choices)['id']==2
    monkeypatch.setattr(rules.random,'randrange',lambda _:0)
    assert rules.choose_boss(opts,227107,choices)['id']==2
    assert rules.choose_boss(opts,227107,{})['id']==0


class Unit(SimpleNamespace):
    @property
    def alive(self):return self.hp>0


def test_immunity_and_revival():
    s={'symbiosis':{'physical_immune':4,'magic_immune':5}}
    player=Unit(living_id=1,side=1,hp=1);a=Unit(living_id=4,side=2,hp=0,max_hp=300);b=Unit(living_id=5,side=2,hp=200,max_hp=300)
    assert rules.immune(s,4,False) and not rules.immune(s,4,True)
    assert rules.immune(s,5,True) and not rules.immune(s,5,False)
    assert rules.revive_twin(s,[player,a,b]) is a and a.hp==300
    a.hp=b.hp=0;assert rules.revive_twin(s,[player,a,b]) is None
    b.hp=200;player.hp=0;assert rules.revive_twin(s,[player,a,b]) is None
    assert not rules.immune({},4,False)


def test_ai_threshold():
    u=Unit(living_id=4,hp=100,max_hp=100,turn=0)
    ai=BUNDLE['ai']['3143'];s={'heroes':[{'livingId':4,'source_ai':ai}]}
    assert rules.scripted_skill(s,u)==67621
    u.turn=1;u.hp=10;assert rules.scripted_skill(s,u)==67622
    u.turn=20;assert rules.scripted_skill(s,u)==60997


def test_upgrade_and_downgrade(monkeypatch):
    old=fixtures()
    with sa.create_engine('sqlite://').begin() as conn:
        conn.exec_driver_sql('CREATE TABLE campaign_contents (campaign_id INTEGER PRIMARY KEY,data TEXT)')
        for cid,c in old.items():conn.exec_driver_sql('INSERT INTO campaign_contents VALUES (?,?)',(cid,json.dumps(c)))
        conn.exec_driver_sql('CREATE TABLE template_nodes (id INTEGER PRIMARY KEY,parent_id INTEGER,position INTEGER,tag TEXT,key_name TEXT,row_key TEXT,attrs TEXT)')
        conn.exec_driver_sql("INSERT INTO template_nodes VALUES (1,NULL,0,'GameHeroTemp','TemplateId',NULL,'{}'), (2,1,0,'GameHeroTempInfo',NULL,'4133','{}'), (3,NULL,1,'ItemTempInfos','TemplateId',NULL,'{}')")
        for i,row in enumerate(items().values(),4):conn.exec_driver_sql('INSERT INTO template_nodes VALUES (?,3,?,\'ItemTempInfo\',NULL,?,?)',(i,i,str(row['TemplateId']),json.dumps(row)))
        monkeypatch.setattr(m,'op',Operations(MigrationContext.configure(conn)))
        monkeypatch.setattr(m.prev,'local_templates',lambda _:local())
        m.upgrade()
        assert conn.exec_driver_sql('SELECT COUNT(*) FROM web_elemental_0175_report WHERE mode=\'layout\'').scalar_one()==2
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM template_nodes WHERE row_key IN ('3143','3144','3145')").scalar_one()==3
        m.downgrade()
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM template_nodes WHERE row_key IN ('3143','3144','3145')").scalar_one()==0
        assert conn.exec_driver_sql('SELECT data FROM campaign_contents WHERE campaign_id=9013').scalar_one()==json.dumps(old[9013])
