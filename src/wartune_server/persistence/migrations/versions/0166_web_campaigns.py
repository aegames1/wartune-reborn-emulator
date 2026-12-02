"""Recover generated campaign nodes and formations from the Turkish web tables.

Revision ID: 0166
Revises: 0165

The frozen payload contains only rows that passed the English DB compatibility
check. Recheck identities at upgrade. Keep existing reward and interaction
models; skip a whole layout when their semantics cannot be safely adapted.
A skipped layout may still receive unambiguous, identity-matched formations.
Capture-backed maps are never touched. The report table survives upgrade.
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
from collections import defaultdict
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "0166"
down_revision = "0165"
branch_labels = depends_on = None
PAYLOAD = Path(__file__).with_suffix('.json')
BACKUP = 'web_campaigns_0166_backup'
REPORT = 'web_campaigns_0166_report'
LOG = logging.getLogger(__name__)
PARTS = ('battles', 'confirms', 'wins', 'drops', 'chests', 'portals', 'plots', 'switches', 'maze_chests')
# Explicit collection policies retained from 0152/0161/0165. Not official drop rates.
PAWN_DROPS = {2100001:{2011},2100003:{2031,2032,2033},2100004:{2051,2052,2053},
              2100006:{2072,2073},2100008:{2082},2100009:{2092},2100013:{2131,2132,2133},
              2100014:{2143},2100015:{2151},2100016:{2163},2100018:{2172,2173}}
HERO_DROPS = {2100005:{1061},2100007:{3013},2100010:{1111},2100011:{3023},
              2100012:{1131},2100017:{3033}}
TROPHIES = {2100019,2100020,2100021}
QUEST_PAWNS = {1202:{2164},1204:{2183},1205:{2193,2192},1301:{2221},1302:{2231},
    1303:{2242},1304:{2252},1305:{2261},1306:{2271},1307:{2282},1308:{2291},
    1401:{2301},1402:{2311},1403:{2321},1404:{2332},1405:{2341},1406:{2352},
    1407:{2361},1501:{2371},1502:{2381},1503:{2391},1504:{2401},1505:{2411},
    1506:{2421},1507:{2431},1601:{2441},1602:{2451}}
QUEST_HEROES = {1202:{1161},1203:{1171},1204:{1181},1206:{1201},1207:{1211},
    1301:{1221},1303:{1241},1305:{1261},1307:{1281},1401:{1302},1403:{1321},
    1405:{1341},1407:{1361}}

class Incompatible(ValueError):
    """Expected, reportable compatibility limitation (not a programming error)."""


def require(condition, message):
    if not condition:
        raise Incompatible(message)


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def formation(raw):
    if not raw:
        return []
    try:
        pairs = [tuple(map(int,part.split(','))) for part in raw.split('|')]
    except (TypeError, ValueError) as exc:
        raise Incompatible('unsupported formation encoding') from exc
    require(all(len(p)==2 and p[0]>0 and 1<=p[1]<=9 for p in pairs),'invalid formation pair')
    return pairs


def units(battle, kind):
    return [u for u in battle.get(kind,[]) if int(u['side'])==2]


def enemy_ids(battle):
    return {(kind,int(u['tempId'])) for kind in ('heroes','soldiers') for u in units(battle,kind)}


def source_ids(row):
    return {(kind,tid) for kind,field in (('heroes','Heros'),('soldiers','Soldiers')) for tid,pos in formation(row[field])}


def identity_fields(row, expected):
    return row is not None and all(str(row.get(k,''))==str(v) for k,v in expected.items())


def ids(raw):
    if not raw or raw=='0':
        return []
    try:
        return [int(x.split(',')[0]) for x in str(raw).split('|') if x and x!='0']
    except ValueError as exc:
        raise Incompatible(f'unsupported node references {raw}') from exc


def belongs(key,mid):
    return str(key).isdigit() and int(key)//100==mid


def map_nodes(data,mid):
    return {str(n['campDataId']):n for n in data['maps'][str(mid)]['nodes']}


def local_templates(execute):
    result = {}
    for cat,key in [('MapInfos','Id'),('GameHeroTemp','TemplateId'),('PawnTempInfos','TemplateId'),('SkillTempInfos','TemplateId')]:
        result[cat]={}
        for (raw,) in execute('SELECT n.attrs FROM template_nodes n JOIN template_nodes t ON n.parent_id=t.id WHERE t.tag=:tag',{'tag':cat}):
            row=json.loads(raw);tid=int(row[key])
            if tid in result[cat]:
                raise RuntimeError(f'duplicate template {cat}/{tid}')
            result[cat][tid]=row
    return result


def validate_source(data, rec, bundle, templates):
    cid,mid=rec['campaign'],rec['map']
    require(int(data['campaign'])==cid and mid in {int(m) for m in data.get('inventado',[])}, 'map no longer marked generated')
    local=templates['MapInfos'].get(mid)
    require(local is not None and int(local['CampaignId'])==cid and identity_fields(local,rec['geometry']),'map geometry/ownership changed')
    rows=rec['nodes']; by_id={int(n['Id']):n for n in rows}
    require(len(by_id)==len(rows) and all(n['CampaignId']==mid and n['Id']//100==mid for n in rows),'wrong or duplicate node ID')
    require(all(0<=int(n['Property1'])<int(local['Width'])//20 and 0<=int(n['Property2'])<int(local['Height'])//20 for n in rows),'node outside map bounds')
    for n in rows:
        pairs=[]
        for group, field, cat in [('heroes','Heros','GameHeroTemp'),('pawns','Soldiers','PawnTempInfos')]:
            for tid,pos in formation(n[field]):
                t=templates[cat].get(tid);expected=bundle[group].get(str(tid))
                require(expected is not None and identity_fields(t,expected),f'template changed: {cat}/{tid}')
                require(int(t['DefaultSkill']) in templates['SkillTempInfos'],f'missing skill for {cat}/{tid}')
                require(int(t['Live'])>0,f'invalid HP for {cat}/{tid}')
                pairs.append(pos)
        require(len(set(pairs))==len(pairs),f'duplicate enemy slot {n["Id"]}')
        for field in ('PreNodeIds','NextNodeIds'):
            require(all(x in by_id for x in ids(n[field])),f'dangling {field} on {n["Id"]}')
    return by_id


def choose_base(data, mid, row, old_nodes, waves=False):
    """Prefer a matching local battle; otherwise reuse only the campaign header/player slots."""
    expected=source_ids(row); key=str(row['Id']); candidates=[]
    for k,b in data['battles'].items():
        if not belongs(k,mid):
            continue
        n=old_nodes.get(k,{})
        if (b.get('reinforce') and not waves) or b.get('pets') or b.get('trial') or b.get('pvp') or b.get('undying'):
            continue
        same_role=n.get('masterType')==row['MasterType']
        overlap=len(expected & enemy_ids(b))
        candidates.append(((same_role,overlap,k==key),int(k),b))
    require(bool(candidates),f'no ordinary battle header on map {mid}')
    return max(candidates,key=lambda x:(x[0],-x[1]))[2]


def rebuild_battle(base,row,templates,mid,models,waves=()):
    """Exact IDs/slots; use local English stats/default skills or known same-template sequences."""
    require(not any(base.get(k) for k in ('pets','trial','pvp','undying','killTurn')) and (waves or not base.get('reinforce')),'unsupported battle header')
    b=copy.deepcopy(base)
    b.update(map=mid,mapTempId=mid)
    b.pop('reinforce',None)
    # Web BattleType=0/6/12/13 differs even between nodes on the same map;
    # the English Flash battle header determines scene/protocol. Keep it.
    for kind in ('heroes','soldiers'):
        b[kind]=[u for u in b.get(kind,[]) if int(u['side'])!=2]
    used={int(u['livingId']) for kind in ('heroes','soldiers') for u in b[kind]}
    used.add(int(b['player']['livingId']))
    require(len(used)==1+sum(len(b[k]) for k in ('heroes','soldiers')),'duplicate friendly living ID')
    living=max(3,*used)
    # Actual captured pawn HP = template Live / 100; hero HP = template Live.
    for kind,field,cat in [('soldiers','Soldiers','PawnTempInfos'),('heroes','Heros','GameHeroTemp')]:
        for tid,pos in formation(row[field]):
            t=templates[cat][tid];living+=1
            hp=max(1,int(t['Live'])//100) if kind=='soldiers' else int(t['Live'])
            old=models.get((kind,tid),{})
            skills=old.get('skillId') or [int(t['DefaultSkill'])]
            if any(int(s) not in templates['SkillTempInfos'] for s in skills):
                skills=[int(t['DefaultSkill'])]
            unit=dict(livingId=living,tempId=tid,type=1 if kind=='soldiers' else 3,side=2,pos=pos,
                      hp=hp,initHp=hp,qteTime=0,castTime=int(old.get('castTime',4000)),skillId=list(skills))
            if kind=='heroes':
                unit.update(heroId=1300000000+living,userId=0,userPics=0,nickName=t['TemplateName'],grade=int(t['Grades']),
                    maxHp=hp,hp2=0,sp=0,slotAvata='',clothAvate='',cloakPath='',hairPath='',captain=int(t.get('Captain') or 1),
                    res=t['ResPath'],pawnTempId=0,headId=0,isShow=False,serverName='',wingAvata='',fashionArmAvata='',
                    fashionClothAvata='',awake=0,livingId2=0,fateSkillTempIds='',isChange=False,fightCapacity=0,hasShadow=False,mateId=0,curturn=0)
            b[kind].append(unit)
    require(enemy_ids(b)==source_ids(row),'formation identity mismatch')
    if waves:
        b['reinforce']=[]
        for wave in waves:
            require(not wave['Heros'],'hero reinforcement unsupported')
            group=[]
            for tid,pos in formation(wave['Soldiers']):
                living+=1;t=templates['PawnTempInfos'][tid];hp=max(1,int(t['Live'])//100)
                old=models.get(('soldiers',tid),{});skills=old.get('skillId') or [int(t['DefaultSkill'])]
                if any(int(k) not in templates['SkillTempInfos'] for k in skills):skills=[int(t['DefaultSkill'])]
                group.append(dict(livingId=living,tempId=tid,type=1,side=2,pos=pos,hp=hp,initHp=hp,qteTime=0,castTime=int(old.get('castTime',4000)),skillId=list(skills)))
            require(bool(group),'empty reinforcement wave')
            b['reinforce'].append(group)
    return b


def models_for(data):
    # Prefer captured battle sequences. Existing generated sequences are not
    # authoritative; default skill is safer when no captured template exists.
    models={}; generated={int(m) for m in data.get('inventado',[])}
    for key,b in data['battles'].items():
        if int(b['map']) in generated:
            continue
        for kind in ('heroes','soldiers'):
            for u in units(b,kind):
                models.setdefault((kind,int(u['tempId'])),u)
    return models


def donor_for(data,mid,row,part=None):
    """Same sprite and masterType only. Never retarget another monster as an NPC."""
    candidates=[]
    for m,entry in data['maps'].items():
        for n in entry['nodes']:
            k=str(n['campDataId'])
            if n['masterType']!=row['MasterType'] or n['sonType']!=row['SonType']:
                continue
            if part and k not in data.get(part,{}):
                continue
            # The generic sprite for lairs/chests is not evidence of matching
            # reward data. Prefer a same-map donor and a same-name donor.
            candidates.append(((int(m)==mid,k==str(row['Id']),n.get('nodeName')==row['NodeName_en']),int(k),n))
    return max(candidates,key=lambda c:(c[0],-c[1]))[2] if candidates else None


def make_node(row, old=None):
    k=row['Id'];p=(int(row['Property1']),int(row['Property2']));heroes=formation(row['Heros'])
    node=dict(campDataId=k,nodeId=k,nodeName=row['NodeName_en'],masterType=row['MasterType'],sonType=row['SonType'],
              state=row['NodeState'],refreshSpeed=row['RefreshSpeed'],posX=p[0],posY=p[1],curX=p[0],curY=p[1],
              level=row['Level'],styleType=row['StyleType'],attackTypes=row['AttackTypes'],nameColor=row['NameColor'],
              sizeType=row['SizeType'],toward=row['Toward'],resource=row['Resource'],resetX=row['Property3'],resetY=row['Property4'],
              fixX=row['FixX'],fixY=row['FixY'],handlerRange=row['HandlerRange'],heroTempId=heroes[0][0] if heroes else -1,
              fightCapaity=old.get('fightCapaity',0) if old else 0,param1=row['Param1'],param2=row['Param2'],param3=row['Param3'],
              param4=row['Param4'],param5=row['Param5'],preNodeIds=row['PreNodeIds'],nextNodeIds=row['NextNodeIds'])
    if row['MasterType']==40:
        node['state']=2  # English Flash arrival marker is non-interactive.
    return node


def start_of(row):
    if row['MasterType']==40:
        return [row['Property1'],row['Property2']]
    try:
        point=[int(v) for v in row['BornPoints'].split('|')[0].split(',')]
    except ValueError as exc:
        raise Incompatible('invalid portal arrival point') from exc
    require(len(point)==2 and all(v>=0 for v in point),'invalid portal arrival point')
    return point


def patrol_points(row,width,height):
    if not row['PatrolPos']:return []
    try:
        points=[[int(x) for x in pair.split(',')] for pair in row['PatrolPos'].split('|')]
    except ValueError as exc:
        raise Incompatible('unsupported patrol coordinates') from exc
    require(all(len(p)==2 and 0<=p[0]<width and 0<=p[1]<height for p in points),'patrol point outside map')
    return points


def rebuild_army(data,mid):
    entry=data['maps'][str(mid)]
    battles=[b for k,b in data['battles'].items() if belongs(k,mid)]
    entry['army']={'hero':sorted({u['tempId'] for b in battles for u in units(b,'heroes')} |
                                {n['heroTempId'] for n in entry['nodes'] if n.get('heroTempId',-1)>0}),
                   'soldier':sorted({u['tempId'] for b in battles for u in units(b,'soldiers')} |
                                  {u['tempId'] for b in battles for wave in b.get('reinforce',[]) for u in wave if u['side']==2})}


def copy_interaction(data,out,row,node,mid):
    """Retain existing Flash interaction/reward contract; source supplies identity and links."""
    k=str(row['Id']); ai=row['AI'].rsplit('.',1)[-1]
    require(ai in ('CNTreasureBoxAi','CNTombStoneAi','CNHoleAi','CNVIPNodeAi','CNCallNpcAi','CNPandoraBoxAi'),'unsupported interaction '+ai)
    # Different web/Flash currency enum: do not blindly import Param5.
    # For chest-like objects use a compatible existing interaction model.
    part='confirms'
    donor=donor_for(data,mid,row,part)
    if donor is None and ai=='CNTreasureBoxAi':
        donor=donor_for(data,mid,row,'chests')
        part='chests'
    require(donor is not None,f'no existing Flash interaction for sprite {row["SonType"]} ({ai})')
    oldkey=str(donor['campDataId'])
    # Never transplant arbitrary plot/switch references. Only these known
    # interaction fields are adapted; source Param4 supplies lair/summon links.
    for field in ('param1','param2','param3','param5'):
        node[field]=copy.deepcopy(donor.get(field,node[field]))
    if ai not in ('CNHoleAi','CNCallNpcAi'):
        node['param4']=copy.deepcopy(donor.get('param4',''))
        require(not node['param4'] or node['param4']=='1','unsupported interaction dependency')
    for section in ('confirms','chests','wins'):
        if oldkey not in data.get(section,{}):
            continue
        value=copy.deepcopy(data[section][oldkey]);out.setdefault(section,{})[k]=value
        if section=='confirms':
            value['confirm'].update(nodeId=int(k),mapId=mid)
    require(ai!='CNHoleAi' or k in out.get('wins',{}),'lair has no working victory model')
    if ai=='CNHoleAi' and any(p.split(',')[0] not in ('-300','-200','-500') for p in node['param5'].split('|') if p):
        # The Flash outcome decoder does not recognize web -100. Preserve
        # the existing explicit win reward instead of losing half the payouts.
        win=out['wins'][k]
        require(bool(win.get('drops') or win.get('pick')),'unsupported lair outcome without existing reward')
        node['param5']=''
    require(ai!='CNCallNpcAi' or (row['SonType']==2122 and out['confirms'][k]['confirm'].get('itemTempId')==208005),'unsupported summoner contract')


def redistribute_drops(old,new,mid):
    """Preserve existing drop rows. Known per-kill quests follow the actual named enemy."""
    src={k:v for k,v in old.get('drops',{}).items() if belongs(k,mid)}
    dest=new.setdefault('drops',{})
    for k in list(dest):
        if belongs(k,mid):del dest[k]
    newnodes=map_nodes(new,mid); oldnodes=map_nodes(old,mid)
    battles={k:b for k,b in new['battles'].items() if belongs(k,mid)}
    normal={k:b for k,b in battles.items() if newnodes[k]['state']==1 and newnodes[k]['masterType'] in (41,42)}
    # Identify quests already supported in this campaign; do not add new quests.
    existing_items={int(r[0]) for rows in old.get('drops',{}).values() for r in rows}
    perkill=existing_items & PAWN_DROPS.keys()
    for item in sorted(perkill):
        for key,b in normal.items():
            weight=sum(int(u['tempId']) in PAWN_DROPS[item] for u in units(b,'soldiers'))
            if weight:dest.setdefault(key,[]).append([item,weight,1.0])
        if any(int(r[0])==item for rows in src.values() for r in rows):
            require(any(int(r[0])==item for k in normal for r in dest.get(k,[])),f'collection item {item} would disappear from map')
    for oldkey,rows in src.items():
        oldbattle=old.get('battles',{}).get(oldkey,{})
        before=enemy_ids(oldbattle);role=oldnodes.get(oldkey,{}).get('masterType')
        for row in rows:
            item=int(row[0])
            if item in perkill:
                continue
            if item in HERO_DROPS:
                matches=[k for k,b in normal.items() if any(int(u['tempId']) in HERO_DROPS[item] for u in units(b,'heroes'))]
            elif item in TROPHIES:
                matches=[k for k in normal if newnodes[k]['masterType']==41]
            else:
                matches=[k for k,b in battles.items() if newnodes[k]['masterType']==role and before & enemy_ids(b)]
            require(bool(matches),f'cannot safely reattach existing drop {item} from {oldkey}')
            target=oldkey if oldkey in matches else min(matches,key=int)
            dest.setdefault(target,[]).append(copy.deepcopy(row))


def stage_for(data,mid):
    stages=[s for s in data['stages'] if mid in s]
    require(len(stages)==1,'map not in exactly one stage')
    return stages[0]


def validate_quest_stage(old,new,mid):
    stage=stage_for(old,mid);cid=int(old['campaign'])
    def present(d,kind):
        return {int(u['tempId']) for k,b in d['battles'].items() if any(belongs(k,m) for m in stage) for u in units(b,kind)}
    for kind,required in [('soldiers',QUEST_PAWNS.get(cid,set())),('heroes',QUEST_HEROES.get(cid,set()))]:
        require((required & present(old,kind))<=present(new,kind),f'quest kill target lost in stage {stage}')
    def items(d):
        return {int(r[0]) for k,rows in d.get('drops',{}).items() if any(belongs(k,m) for m in stage) for r in rows if int(r[1])>0 and float(r[2])>0}
    require(items(old)<=items(new),f'quest/reward item lost in stage {stage}')


def full_map(data,rec,templates):
    mid=rec['map'];stage=stage_for(data,mid);index=stage.index(mid)
    nextmap=stage[index+1] if index+1<len(stage) else None
    prevmap=stage[index-1] if index else None
    rows=rec['nodes'];old_nodes=map_nodes(data,mid); models=models_for(data)
    require(all(r['MasterType'] in (40,41,42,61,62) for r in rows),'unsupported map node type')
    require(not any(belongs(k,mid) for part in ('switches','maze_chests') for k in data.get(part,{})),'special map switch/maze semantics')
    # Source lair Param4 names the parent and hidden reinforcement nodes.
    source_by_id={r['Id']:r for r in rows};lairs={};wave_ids=set()
    for r in rows:
        if not r['AI'].endswith('CNHoleAi'):continue
        children=[source_by_id.get(k) for k in ids(r['Param4']) if k!=r['Id']]
        require(bool(children) and all(c and c['MasterType']==42 and c['NodeState']==9 and not c['Heros'] and c['Soldiers'] for c in children),'unsupported lair reinforcement graph')
        require(not wave_ids & {c['Id'] for c in children},'shared lair wave')
        wave_ids.update(c['Id'] for c in children);lairs[r['Id']]=children
    require(not any(belongs(k,mid) and b.get('reinforce') and old_nodes.get(k,{}).get('masterType')!=61 for k,b in data['battles'].items()),'existing non-lair reinforcement behavior')
    arrivals=[r for r in rows if r['MasterType']==40] if prevmap is None else [r for r in rows if r['MasterType']==62 and (not r['MoveToNodeIds'] or all(int(x)//100==prevmap for x in r['MoveToNodeIds']))]
    require(len(arrivals)==1,'ambiguous entry marker')
    arrival=arrivals[0];arrival_id=arrival['Id']
    start=start_of(arrival)
    width,height=int(rec['geometry']['Width'])//20,int(rec['geometry']['Height'])//20
    require(0<=start[0]<width and 0<=start[1]<height,'entry outside map bounds')
    forward=[r for r in rows if r['MasterType']==62 and r['Id']!=arrival_id]
    require(len(forward)==int(nextmap is not None),'unsupported number of forward portals')
    if nextmap:
        require(forward[0]['MoveToNodeIds'] and all(int(x)//100==nextmap for x in forward[0]['MoveToNodeIds']),'forward portal disagrees with English stage order')
    bosses=[r for r in rows if r['MasterType']==41 and source_ids(r) and r['NodeState']==1]
    require(bool(bosses)==(nextmap is None),'source boss/portal does not match English stage end')
    require(len(bosses)<=1,'multiple stage-ending bosses')
    out=copy.deepcopy(data); entry=out['maps'][str(mid)]
    for part in PARTS:
        section=out.setdefault(part,{})
        for k in list(section):
            if belongs(k,mid):del section[k]
    nodes=[];entry['nodes']=nodes;entry['start']=start
    entry['patrol_points']={str(r['Id']):patrol_points(r,width,height) for r in rows if r['MasterType']==42}
    # Keep existing map-level plot and fog/card settings; they are not recovered here.
    for row in rows:
        k=str(row['Id']); old=old_nodes.get(k); n=make_node(row,old if old and old['masterType']==row['MasterType'] and old['sonType']==row['SonType'] else None)
        nodes.append(n); role=row['MasterType']; has_battle=bool(source_ids(row))
        if row['Id']==arrival_id and role==62:
            # Flash emulator supports forward progress only; a return portal
            # would reset cleared maps and allow repeated rewards. Keep inert.
            n['state']=2
        if role==42:
            # Keep source dependencies except the inert return/entry marker.
            n['param4']='|'.join(v for v in row['Param4'].split('|') if v and int(v.split(',')[0])!=arrival_id)
            require(all(x in {r['Id'] for r in rows} for x in ids(n['param3'])+ids(n['param4'])),'dangling encounter unlock reference')
            require(has_battle or row['SonType']==2177 or row['NodeState']!=1,'visible monster lacks battle')
        if role==41:
            require(has_battle,'boss/NPC has no static formation')
            # Keep an existing English plot only when it refers to this same boss.
            if old and old.get('heroTempId')==n['heroTempId'] and k in data.get('plots',{}):
                out['plots'][k]=copy.deepcopy(data['plots'][k])
        if role==61:
            copy_interaction(data,out,row,n,mid)
        if has_battle and row['Id'] not in wave_ids:
            waves=lairs.get(row['Id'],())
            base=choose_base(data,mid,row,old_nodes,waves=bool(waves))
            b=rebuild_battle(base,row,templates,mid,models,waves)
            # Preserve same-node reward if it has the same role and identity;
            # otherwise the source explicitly supplies HeroGP for the new fight.
            original=data['battles'].get(k)
            if original and old and old['masterType']==role and source_ids(row)&enemy_ids(original):
                b['gpBonus']=original.get('gpBonus',row['HeroGP'])
            else:
                b['gpBonus']=row['HeroGP']
            out['battles'][k]=b
    if nextmap:
        k=str(forward[0]['Id']);out['portals'][k]=nextmap
        require(any(n['masterType']==42 and int(k) in ids(n['param4']) for n in nodes) or forward[0]['NodeState']==1,'forward portal has no unlocking battle')
        for n in nodes:
            if n['masterType']==42 and int(k) in ids(n['param4']):
                require(bool(ids(n['param3'])) and all(str(i) in out['battles'] for i in ids(n['param3'])),'portal group contains nonbattle node')
    for n in nodes:
        if n['masterType']==61 and n['sonType']==2122:
            targets=ids(n['param4']); require(len(targets)==1 and any(x['campDataId']==targets[0] and x['sonType']==2177 for x in nodes),'invalid summoner target')
        if n['masterType']==61 and str(n['campDataId']) in out['wins']:
            require(all(x in {r['Id'] for r in rows} for x in ids(n['param4'])),'dangling special win dependency')
    redistribute_drops(data,out,mid);rebuild_army(out,mid);validate_quest_stage(data,out,mid)
    out.get('inferred_encounters',{}).pop(str(mid),None)
    out.setdefault('reconstructed_layouts',{})[str(mid)]={'source':'Turkish web t_s_campaigndata; Flash interaction models retained','terrain_adjustments':[]}
    out.setdefault('web_reconstruction',{})[str(mid)]={'mode':'layout','source':'Turkish web t_s_campaigndata','interaction_rewards':'existing Flash models','enemy_stats':'English templates'}
    return out


def partial_map(data,rec,templates):
    """Only restore formations on unambiguously matched existing encounter nodes."""
    mid=rec['map'];nodes=map_nodes(data,mid);models=models_for(data);out=copy.deepcopy(data);changed=[];used=set()
    for row in rec['nodes']:
        if not source_ids(row) or row['MasterType'] not in (41,42,61):continue
        candidates=[]
        for key,n in nodes.items():
            if key in used or key not in data['battles'] or n['masterType']!=row['MasterType'] or n['sonType']!=row['SonType']:continue
            if (n['state']==9)!=(row['NodeState']==9):continue
            if n.get('nodeName') and row['NodeName_en'] and n['nodeName']!=row['NodeName_en'] and not (source_ids(row)&enemy_ids(data['battles'][key])):continue
            same_pos=(n['posX'],n['posY'])==(row['Property1'],row['Property2'])
            if not same_pos and int(key)!=row['Id']:continue
            candidates.append(key)
        if len(candidates)!=1:continue
        key=candidates[0];base=data['battles'][key]
        if any(base.get(k) for k in ('reinforce','pets','trial','pvp','undying','killTurn')):continue
        # Partial mode retains node identity, geometry, rewards and dependency
        # graph. Do not change a boss's identity or a quest drop's enemy.
        if nodes[key]['masterType']==41 and nodes[key].get('heroTempId') not in {tid for tid,pos in formation(row['Heros'])}:continue
        if any(int(r[0]) not in PAWN_DROPS and not (enemy_ids(base)&source_ids(row)) for r in data.get('drops',{}).get(key,[])):continue
        b=rebuild_battle(base,row,templates,mid,models)
        if b==base:continue
        node=map_nodes(out,mid)[key]
        if node['masterType']==42:
            node['heroTempId']=formation(row['Heros'])[0][0] if row['Heros'] else -1
            if row['NodeName_en']:node['nodeName']=row['NodeName_en']
        out['battles'][key]=b;used.add(key);changed.append([int(key),row['Id']])
    require(bool(changed),'no safely matched encounter formations')
    redistribute_drops(data,out,mid);rebuild_army(out,mid);validate_quest_stage(data,out,mid)
    out.setdefault('web_reconstruction',{})[str(mid)]={'mode':'formations','source':'Turkish web t_s_campaigndata','nodes':changed,'enemy_stats':'English templates'}
    return out


def plan(campaigns,bundle,templates):
    current=copy.deepcopy(campaigns);reports=[];seen=set()
    for rec in bundle['maps']:
        cid,mid=rec['campaign'],rec['map'];key=(cid,mid)
        if key in seen:raise RuntimeError(f'duplicate source map {key}')
        seen.add(key);data=current.get(cid)
        mode='skipped';reason='';count=0
        try:
            require(data is not None,'campaign missing')
            validate_source(data,rec,bundle,templates)
            try:
                new=full_map(data,rec,templates);mode='layout';count=sum(belongs(k,mid) for k in new['battles'])
            except Incompatible as exc:
                reason=str(exc)
                new=partial_map(data,rec,templates);mode='formations';count=len(new['web_reconstruction'][str(mid)]['nodes'])
            current[cid]=new
        except Incompatible as exc:
            reason='; '.join(v for v in (reason,str(exc)) if v)
        reports.append(dict(campaign_id=cid,map_id=mid,mode=mode,reason=reason,encounters=count))
    # A failed map never affects another map or a capture. Check exact equality.
    for cid,old in campaigns.items():
        new=current[cid]
        if old==new:continue
        generated={int(m) for m in old.get('inventado',[])}
        if old['stages']!=new['stages'] or old.get('inventado')!=new.get('inventado'):
            raise RuntimeError(f'campaign structure changed: {cid}')
        for m,entry in old['maps'].items():
            if int(m) not in generated and entry!=new['maps'][m]:raise RuntimeError(f'captured map changed: {m}')
        for part in PARTS:
            before=old.get(part,{});after=new.get(part,{})
            if {k:v for k,v in before.items() if not any(belongs(k,m) for m in generated)}!={k:v for k,v in after.items() if not any(belongs(k,m) for m in generated)}:
                raise RuntimeError(f'captured {part} changed: {cid}')
    return current,reports


CONTENTS=sa.table('campaign_contents',sa.column('campaign_id'),sa.column('data'))


def read_bundle():
    return json.loads(PAYLOAD.read_text(encoding='utf-8'))


def upgrade():
    conn=op.get_bind()
    originals={int(cid):raw for cid,raw in conn.execute(sa.select(CONTENTS.c.campaign_id,CONTENTS.c.data))}
    campaigns={cid:json.loads(raw) for cid,raw in originals.items()}
    templates=local_templates(lambda q,p:conn.execute(sa.text(q),p))
    current,reports=plan(campaigns,read_bundle(),templates)
    changed=[cid for cid,data in current.items() if data!=campaigns[cid]]
    if not changed:
        config = op.get_context().config
        # Schema-only test databases intentionally contain no imported client data.
        # Never relax the compatibility guard for a populated or production database.
        allow_empty = config is not None and config.attributes.get('allow_empty_test_templates', False)
        if not allow_empty or conn.execute(sa.text('SELECT COUNT(*) FROM template_nodes')).scalar_one():
            raise RuntimeError('0166: no compatible changes; refusing to mark migration applied')
        LOG.warning('0166: schema-only test database; reconstruction not applicable')
    backup=op.create_table(BACKUP,sa.Column('campaign_id',sa.Integer(),primary_key=True),sa.Column('original',sa.Text(),nullable=False),sa.Column('after_sha256',sa.String(64),nullable=False))
    report=op.create_table(REPORT,sa.Column('campaign_id',sa.Integer(),primary_key=True),sa.Column('map_id',sa.Integer(),primary_key=True),sa.Column('mode',sa.String(16),nullable=False),sa.Column('reason',sa.Text(),nullable=False),sa.Column('encounters',sa.Integer(),nullable=False))
    for cid in changed:
        conn.execute(backup.insert().values(campaign_id=cid,original=originals[cid],after_sha256=digest(current[cid])))
        conn.execute(CONTENTS.update().where(CONTENTS.c.campaign_id==cid).values(data=json.dumps(current[cid],ensure_ascii=False)))
    conn.execute(report.insert(),reports)
    for mode in ('layout','formations','skipped'):
        LOG.warning('0166 %s: %d maps',mode,sum(r['mode']==mode for r in reports))
    for row in reports:
        if row['mode']!='layout':LOG.warning('0166 %s/%s %s: %s',row['campaign_id'],row['map_id'],row['mode'],row['reason'])


def downgrade():
    conn=op.get_bind();backup=sa.table(BACKUP,sa.column('campaign_id'),sa.column('original'),sa.column('after_sha256'))
    rows=conn.execute(sa.select(backup)).all()
    for cid,original,expected in rows:
        raw=conn.execute(sa.select(CONTENTS.c.data).where(CONTENTS.c.campaign_id==cid)).scalar_one()
        if digest(json.loads(raw))!=expected:raise RuntimeError(f'campaign {cid} changed after 0166; refusing rollback')
    for cid,original,expected in rows:
        conn.execute(CONTENTS.update().where(CONTENTS.c.campaign_id==cid).values(data=original))
    op.drop_table(REPORT);op.drop_table(BACKUP)
