"""Regression tests for source-based campaign reconstruction, no client assets needed."""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH=Path(__file__).resolve().parents[2]/'src/wartune_server/persistence/migrations/versions/0166_web_campaigns.py'
spec=importlib.util.spec_from_file_location('web_campaigns_0166',PATH)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
BUNDLE=m.read_bundle()


def rec(mid):
    return next(r for r in BUNDLE['maps'] if r['map']==mid)


def templates():
    result={"MapInfos":{},"GameHeroTemp":{},"PawnTempInfos":{},"SkillTempInfos":{}}
    for r in BUNDLE['maps']:
        result['MapInfos'][r['map']]={'Id':r['map'],'CampaignId':r['campaign'],**r['geometry']}
    # Test-only template rows use exact frozen identity fingerprints; HP
    # values below are fixtures, not production template data.
    for group,cat in [('heroes','GameHeroTemp'),('pawns','PawnTempInfos')]:
        for tid,r in BUNDLE[group].items():
            tid=int(tid);result[cat][tid]={**r,'TemplateId':tid,'Live':5040 if group=='heroes' else 126000,'TemplateName':f'Enemy {tid}','Captain':1}
            skill=int(r['DefaultSkill']);result['SkillTempInfos'][skill]={'TemplateId':skill}
    result['PawnTempInfos'][2162]['Live']=582000
    result['PawnTempInfos'][2163]['Live']=484000
    return result


def base(mid,pawn=2163,slots=(5,9,3)):
    friendly=[dict(livingId=2,tempId=10326,type=1,side=1,pos=1,initHp=2093,hp=2093,qteTime=0,castTime=4000,skillId=[30,31]),
              dict(livingId=3,tempId=10326,type=1,side=1,pos=7,initHp=2093,hp=2093,qteTime=0,castTime=4000,skillId=[30,31])]
    enemies=[dict(livingId=i+5,tempId=pawn,type=1,side=2,pos=pos,initHp=4840,hp=4840,qteTime=0,castTime=6000,skillId=[40121]) for i,pos in enumerate(slots)]
    return dict(battleType=18,mapTempId=mid,attackModel=2,soldiers=friendly+enemies,heroes=[],player={'livingId':1,'pos':6},map=mid,gpBonus=448,strategyBonus=73,battleScene=3)


def map1311_fixture():
    # Shape, old formations, source IDs and interaction contracts from the
    # fork's 0165 payload for campaign 1202/map 1311. Fog is irrelevant to
    # conversion, and the other stage maps are minimal test sentinels.
    r=rec(1311);nodes=[m.make_node(n) for n in r['nodes']]
    lair=next(n for n in nodes if n['campDataId']==131106)
    lair['nodeName']='Worg Lair';lair['param3']="You've discovered a Worg Lair! It may be dangerous inside... would you like to explore?"
    chest=next(n for n in nodes if n['campDataId']==131105);chest['param3']='Are you sure you want to use 1 Skeleton Key to open this Mystery Box?'
    lb=base(1311,2162,(2,8));lb['attackModel']=1;lb['gpBonus']=2100
    lb['reinforce']=[[dict(u,livingId=7+i*2+j) for j,u in enumerate(m.units(lb,'soldiers'))] for i in range(2)]
    c={'campaign':1202,'stages':[[1311,1312,1313]],'inventado':[1311,1312,1313],
       'maps':{'1311':{'nodes':nodes,'start':[35,11],'fog':{'fixture':True},'army':{'hero':[],'soldier':[2162,2163]}},'1312':{'nodes':[]},'1313':{'nodes':[]}},
       'battles':{'131102':base(1311),'131103':base(1311),'131106':lb},
       'confirms':{'131105':{'confirm':{'title':'Activate Hints','body':chest['param3'],'mapId':3417,'nodeId':131105,'itemTempId':208005,'itemCount':1,'type':0},'drops':[[2130005,1]],'notify':False},
                   '131106':{'confirm':{'title':'Note','body':lair['param3'],'mapId':3735,'nodeId':131106,'itemTempId':0,'itemCount':0,'type':0}}},
       'wins':{'131106':{'drops':[[-300,10000]],'notify':True}},
       'drops':{'131102':[[2100016,3,1]],'131103':[[2100016,3,1]]},'portals':{'131104':1312}}
    return c


def subset(*maps):
    return {**BUNDLE,'maps':[rec(mid) for mid in maps]}


def test_frozen_payload_counts_and_slots():
    assert len(BUNDLE['maps'])==129
    assert sum(len(r['nodes']) for r in BUNDLE['maps'])==807
    assert sum(bool(m.source_ids(n)) for r in BUNDLE['maps'] for n in r['nodes'])==487
    assert len({(r['campaign'],r['map']) for r in BUNDLE['maps']})==129
    for r in BUNDLE['maps']:
        for n in r['nodes']:
            positions=[p for _,p in m.formation(n['Heros'])+m.formation(n['Soldiers'])]
            assert len(positions)==len(set(positions))


def test_restore_real_1311_layout_and_reinforcement():
    old=map1311_fixture();before=copy.deepcopy(old);t=templates();new,report=m.plan({1202:old},subset(1311),t)
    assert report[0]['mode']=='layout',report
    assert old==before
    c=new[1202];b=c['battles']['131102']
    assert [(u['tempId'],u['pos'],u['hp']) for u in m.units(b,'soldiers')]==[(2162,2,5820),(2162,8,5820),(2163,6,4840)]
    assert [u for u in b['soldiers'] if u['side']==1]==[u for u in old['battles']['131102']['soldiers'] if u['side']==1]
    assert b['player']==old['battles']['131102']['player']
    assert b['battleType']==18 and b['gpBonus']==448
    assert c['drops']['131102']==[[2100016,1,1.0]] and c['drops']['131103']==[[2100016,1,1.0]]
    lair=c['battles']['131106'];assert len(m.units(lair,'soldiers'))==3
    assert [[(u['tempId'],u['pos']) for u in w] for w in lair['reinforce']]==[[(2162,2),(2162,8),(2162,6)]]*2
    units=lair['soldiers']+lair['heroes']+[u for w in lair['reinforce'] for u in w]
    assert len({u['livingId'] for u in units})==len(units)
    assert '131107' not in c['battles'] and '131108' not in c['battles']
    assert c['wins']==old['wins']
    assert c['confirms']['131105']['confirm']['itemTempId']==208005
    assert c['portals']==old['portals']
    assert c['maps']['1311']['fog']==old['maps']['1311']['fog']
    assert c['maps']['1312']==old['maps']['1312']


def test_partial_when_special_interaction_unsupported():
    old=map1311_fixture();del old['confirms']['131106'];new,report=m.plan({1202:old},subset(1311),templates())
    assert report[0]['mode']=='formations',report
    assert 'no existing Flash interaction' in report[0]['reason']
    assert new[1202]['battles']['131106']==old['battles']['131106']
    assert new[1202]['portals']==old['portals']
    assert new[1202]['maps']['1311']['start']==old['maps']['1311']['start']
    assert [(u['tempId'],u['pos']) for u in m.units(new[1202]['battles']['131102'],'soldiers')]==[(2162,2),(2162,8),(2163,6)]


def test_capture_never_changed():
    old=map1311_fixture();old['inventado'].remove(1311);new,report=m.plan({1202:old},subset(1311),templates())
    assert report[0]['mode']=='skipped' and 'generated' in report[0]['reason']
    assert new[1202]==old


def test_mismatched_template_never_imported():
    old=map1311_fixture();t=templates();t['PawnTempInfos'][2162]['Swf']='changed';new,report=m.plan({1202:old},subset(1311),t)
    assert report[0]['mode']=='skipped' and 'template changed' in report[0]['reason']
    assert new[1202]==old


def test_portal_mismatch_uses_only_formation_fallback():
    old=map1311_fixture();bundle=copy.deepcopy(subset(1311));row=next(n for n in bundle['maps'][0]['nodes'] if n['Id']==131104);row['MoveToNodeIds']=[999901]
    new,report=m.plan({1202:old},bundle,templates())
    assert report[0]['mode']=='formations' and 'portal' in report[0]['reason']
    assert new[1202]['portals']==old['portals']


def test_boss_formation_uses_hero_template_and_unique_slots():
    r=next(n for n in rec(1202)['nodes'] if n['Id']==120204)
    t=templates();t['GameHeroTemp'][1091]['TemplateName']='Spiny Serpentus'
    b=m.rebuild_battle(base(1202,2092),r,t,1202,{})
    assert [(u['tempId'],u['pos']) for u in m.units(b,'heroes')]==[(1091,5)]
    assert [(u['tempId'],u['pos']) for u in m.units(b,'soldiers')]==[(2092,1),(2092,7)]
    assert b['heroes'][0]['nickName']=='Spiny Serpentus'
    assert b['heroes'][0]['hp']==5040


def test_rollback_and_report(monkeypatch):
    engine=sa.create_engine('sqlite://');old=map1311_fixture();raw=json.dumps(old)
    t=templates()
    with engine.begin() as conn:
        conn.exec_driver_sql('CREATE TABLE campaign_contents (campaign_id INTEGER PRIMARY KEY, data TEXT)')
        conn.exec_driver_sql('CREATE TABLE template_nodes (id INTEGER PRIMARY KEY,parent_id INTEGER,tag TEXT,attrs TEXT)')
        conn.exec_driver_sql('INSERT INTO campaign_contents VALUES (?,?)',(1202,raw))
        for i,(cat,rows) in enumerate(t.items(),1):
            conn.exec_driver_sql('INSERT INTO template_nodes VALUES (?,?,?,?)',(-i,None,cat,'{}'))
            for row in rows.values():conn.exec_driver_sql('INSERT INTO template_nodes(parent_id,tag,attrs) VALUES (?,?,?)',(-i,'row',json.dumps(row)))
        monkeypatch.setattr(m,'op',Operations(MigrationContext.configure(conn)))
        monkeypatch.setattr(m,'read_bundle',lambda:subset(1311))
        m.upgrade()
        assert conn.exec_driver_sql('SELECT mode FROM web_campaigns_0166_report').scalar_one()=='layout'
        assert conn.exec_driver_sql('SELECT data FROM campaign_contents').scalar_one()!=raw
        m.downgrade()
        assert conn.exec_driver_sql('SELECT data FROM campaign_contents').scalar_one()==raw
        assert not sa.inspect(conn).has_table(m.BACKUP)
        assert not sa.inspect(conn).has_table(m.REPORT)


def test_all_audited_source_records_validate():
    t=templates()
    for r in BUNDLE['maps']:
        m.validate_source({'campaign':r['campaign'],'inventado':[r['map']]},r,BUNDLE,t)


def test_multiplayer_entry_and_forward_gate():
    r=rec(2052);nodes=[m.make_node(n) for n in r['nodes']];entry={'nodes':nodes,'start':[1,1],'fog':{}}
    b=base(2052,4031);b['soldiers']=[u for u in b['soldiers'] if u['side']==2];b['battleType']=13
    old={'campaign':9003,'stages':[[2051,2052,2053,2054]],'inventado':[2052],
        'maps':{'2051':{'nodes':[]},'2052':entry,'2053':{'nodes':[]},'2054':{'nodes':[]}},
        'battles':{'205202':b,'205203':copy.deepcopy(b),'205205':copy.deepcopy(b)},
        'confirms':{'205205':{'confirm':{'nodeId':205205,'mapId':2052,'itemTempId':0,'itemCount':0,'type':0},'drops':[[-300,30000]]}},
        'portals':{'205204':2053},'drops':{}}
    c,reports=m.plan({9003:old},subset(2052),templates());assert reports[0]['mode']=='layout',reports
    c=c[9003];ns=m.map_nodes(c,2052)
    assert c['maps']['2052']['start']==[84,89]
    assert ns['205201']['state']==2 and c['portals']=={'205204':2053}
    assert ns['205202']['param4']=='205204'
    assert ns['205203']['heroTempId']==3031
    assert [(u['tempId'],u['pos']) for u in m.units(c['battles']['205203'],'heroes')]==[(3031,5)]
    assert [(u['tempId'],u['pos']) for u in m.units(c['battles']['205203'],'soldiers')]==[(4032,1),(4032,7)]
    assert not [u for u in c['battles']['205203']['soldiers'] if u['side']==1]
    assert c['maps']['2052']['patrol_points']['205202']==m.patrol_points(next(n for n in r['nodes'] if n['Id']==205202),100,100)
