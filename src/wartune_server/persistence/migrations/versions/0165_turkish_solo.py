"""Rebuild generated solo campaign maps from Turkish source and terrain markers.

Revision ID: 0165
Revises: 0164

28 campaign rows are precomputed against the supplied 0164 audit baseline.
Two previously blocked campaign rows use guarded reconstruction on upgrade.
Coordinates are sourced; unexported roles, formations and some visuals are inferred.
Previously reconstructed pilot campaigns and multiplayer are deliberately unchanged.
"""
from __future__ import annotations
import copy, csv, json, math, itertools, collections, hashlib, re
from pathlib import Path
ROOT=Path(__file__).parent
PARTS=('battles','confirms','wins','drops','chests','portals','plots','switches','maze_chests')
# IDs from English GameHeroTemp and QuestCondictionInfos. Quest-specific IDs take precedence.
BOSS={1202:1161,1203:1171,1204:1181,1205:1191,1206:1201,1207:1211,1301:1221,1302:1231,1303:1241,1304:1251,1305:1261,1306:1271,1307:1281,1308:1291,1401:1302,1402:1311,1403:1321,1404:1331,1405:1341,1406:1351,1407:1361,1501:1371,1502:1381,1503:1391,1504:1401,1505:1411,1506:1421,1507:1431,1601:1441,1602:1451}
BOSS_QUEST={1202,1203,1204,1206,1207,1301,1303,1305,1307,1401,1403,1405,1407}
# Family / quest pawn IDs; later formations are inferred, not official.
FAMILY={1202:[2163,2164,2162],1203:[2172,2173,2171],1204:[2183,2182,2181],1205:[2193,2192,2191],1206:[2201,2202,2203],1207:[2211,2212,2213],1301:[2221],1302:[2231],1303:[2242,2241],1304:[2252,2251],1305:[2261,2262],1306:[2271,2272],1307:[2282,2281,2285],1308:[2291,2292],1401:[2301,2302],1402:[2311,2312],1403:[2321,2322],1404:[2332,2331],1405:[2341,2343],1406:[2352,2351],1407:[2361,2362],1501:[2371,2372],1502:[2381,2382],1503:[2391,2392],1504:[2401,2402],1505:[2411,2412],1506:[2421,2422,2423],1507:[2431,2432],1601:[2441,2442],1602:[2451,2452]}
PAWN_SPRITE={2162:2116,2163:2115,2164:2126,2171:2116,2172:2104,2173:2105,2181:2121,2182:2136,2183:2408,2191:2136,2192:2115,2193:2126,2201:2112,2202:2104,2203:2105,2211:2112,2212:2408,2213:2105,2221:2154,2231:2150,2241:2155,2242:2159,2251:2158,2252:2115,2261:2150,2271:2154,2281:2149,2282:2162,2284:2168,2285:2153,2291:2104,2292:2105,2301:2123,2302:2118,2311:2118,2321:2162,2322:2160,2331:2113,2332:2116,2341:2107,2343:2109,2351:2125,2352:2124,2361:2128,2371:2173,2381:2182,2382:2183,2391:2104,2392:2105,2401:2155,2411:2184,2421:2158,2422:2115,2423:2407,2431:2150,2432:2151,2441:2183,2442:2182,2451:2150}
HERO_SPRITE={1161:2147,1171:2141,1181:2140,1191:2148,1201:2142,1211:2402,1231:2152,1241:2153,1251:2147,1261:2152,1291:2142,1302:2125,1311:2124,1341:2401,1361:2122,1381:2186,1401:2153,1421:2402}
# Original positions from Turkish floor marker data, not nearest walkable cells.
EXACT_EXTRA={1371:[(1,40,2301,1,60,96,0),(2,42,2126,1,25,80,2193),(3,42,2115,1,58,65,2192),(4,42,2126,1,47,43,2193),(5,42,2115,1,66,30,2192),(6,42,2115,9,27,18,2192),(7,42,2136,9,37,14,2191),(8,41,2148,1,36,22,1191),(9,61,2203,1,17,82,0),(10,61,2337,1,56,41,0)],1561:[(1,40,2301,1,22,85,0),(2,42,2149,1,41,62,2281),(3,42,2149,1,30,36,2281),(4,42,2153,1,52,18,2285),(5,62,2360,16,62,24,0)]}
QUEST_PAWNS={1202:[2164],1204:[2183],1205:[2193,2192],1301:[2221],1302:[2231],1303:[2242],1304:[2252],1305:[2261],1306:[2271],1307:[2282],1308:[2291],1401:[2301],1402:[2311],1403:[2321],1404:[2332],1405:[2341],1406:[2352],1407:[2361],1501:[2371],1502:[2381],1503:[2391],1504:[2401],1505:[2411],1506:[2421],1507:[2431],1601:[2441],1602:[2451]}
COLLECTION={1202:(2100016,{2163}),1203:(2100018,{2172,2173})}
def digest(obj):return hashlib.sha256(json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def belongs(k,m):return str(k).isdigit() and int(k)//100==m
def enemies(b):return [u for u in b.get('soldiers',[]) if u['side']==2]
def coord(n):return (n['posX'],n['posY'])
def dist(a,b):return (a[0]-b[0])**2+(a[1]-b[1])**2
def put(n,p):
 x,y=p;n.update(posX=x,posY=y,curX=x,curY=y,fixX=x*20+9,fixY=y*20+9,resetX=0,resetY=0,fixType=2)
def model_node(mid,suffix,master,sprite,state,p,pid=0):
 k=mid*100+suffix;n=dict(campDataId=k,nodeId=k,nodeName='',masterType=master,sonType=sprite,state=state,refreshSpeed=1,level=0,styleType=1,attackTypes=int(master in (41,42) and state==1),nameColor=5 if master in (41,42) else 4 if master==61 else 0,sizeType=2 if master==41 else 1 if master==42 and state==1 else 0,toward=0,resource=1 if master in (41,42) and state==1 else 2,handlerRange=5,param1=0,param2=0,param3='',param4='',param5='',preNodeIds='0',nextNodeIds='',heroTempId=pid if master==41 else -1,fightCapaity=0);put(n,p);return n
def catalog(d,mid):
 e=d['maps'][str(mid)];bs=[b for k,b in d['battles'].items() if belongs(k,mid)];e['army']={'hero':sorted({h['tempId'] for b in bs for h in b.get('heroes',[]) if h['side']==2}|{n['heroTempId'] for n in e['nodes'] if n['heroTempId']>0}), 'soldier':sorted({u['tempId'] for b in bs for u in enemies(b)}|{u['tempId'] for b in bs for w in b.get('reinforce',[]) for u in w if u['side']==2})}
def pawn_battle(spec,mid,pid,pawns):
 b=copy.deepcopy(spec);b.update(map=mid,mapTempId=mid,heroes=[]);b.pop('reinforce',None)
 for u in enemies(b):
  old=pawns.get(u['tempId']);p=pawns[pid];scale=int(p['Live'])/int(old['Live']) if old and int(old['Live']) else None
  for k in ('hp','initHp','maxHp'):
   if k in u:u[k]=max(1,round(u[k]*scale) if scale is not None else int(p['Live'])//100)
  u.update(tempId=pid,skillId=[int(p['DefaultSkill'])]*max(1,len(u.get('skillId',[]))))
 if not enemies(b):raise ValueError('No ordinary enemy formation')
 return b
def boss_battle(spec,mid,pid,heroes):
 b=copy.deepcopy(spec);b.update(map=mid,mapTempId=mid);b.pop('reinforce',None);b['soldiers']=[u for u in b['soldiers'] if u['side']==1];h=next((h for h in b.get('heroes',[]) if h['side']==2),None)
 if h is None:raise ValueError('No boss formation')
 p=heroes[pid];hp=int(p['Live']);h.update(tempId=pid,nickName=p['TemplateName'],grade=int(p['Grades']),res=p['ResPath'],hp=hp,maxHp=hp,initHp=hp,skillId=[int(p['DefaultSkill'])]*max(1,len(h.get('skillId',[]))),pawnTempId=0);b['heroes']=[h];return b

def add_chest(d,n,example):
 k=str(n['campDataId']);n.update(nodeName='Mystery Box',param1=-300,param2=208005,param3='Are you sure you want to use 1 Skeleton Key to open this Mystery Box?');c=copy.deepcopy(example);c['confirm']['nodeId']=int(k);d['confirms'][k]=c

def choose_role_points(points,start_hint,end_hint):
 # Only connected original markers; use weak clone positions as a tiebreaker,
 # with a penalty for entrance/exit adjacent to one another.
 return min(itertools.permutations(points,2),key=lambda p:dist(p[0],start_hint)+dist(p[1],end_hint)-.15*dist(*p))

def retarget(value,old,new):
 if isinstance(value,dict):return {retarget(k,old,new):retarget(v,old,new) for k,v in value.items()}
 if isinstance(value,list):return [retarget(v,old,new) for v in value]
 if isinstance(value,bool):return value
 if isinstance(value,int) and old*100<=value<old*100+100:return new*100+value%100
 if isinstance(value,str):return re.sub(rf"\b{old}(\d\d)\b",lambda m:f"{new}{m.group(1)}",value)
 return value

def rebuild(d,markers,pawns,heroes,example,review):
 cid=d['campaign'];family=[p for p in FAMILY[cid] if p in PAWN_SPRITE];pid_boss=BOSS[cid]
 old=copy.deepcopy(d);ordinary=next(b for b in old['battles'].values() if enemies(b) and not any(h['side']==2 for h in b.get('heroes',[])));boss=next(b for b in old['battles'].values() if any(h['side']==2 for h in b.get('heroes',[])))
 exact=d.setdefault('reconstructed_layouts',{});inferred=d.setdefault('inferred_encounters',{})
 # Correct source copies too, so the sibling comparison includes hidden positions.
 for mid,info in exact.items():
  for r in info.get('terrain_adjustments',[]):
   n=next(n for n in old['maps'][mid]['nodes'] if n['campDataId']==r['node']);put(n,r['source'])
 for stage in d['stages']:
  for idx,mid in enumerate(stage):
   if mid not in d.get('inventado',[]):continue
   key=str(mid);entry=d['maps'][key];final=idx==len(stage)-1
   points=markers[mid]; largest=max(c for x,y,c in points);active={(x,y) for x,y,c in points if c==largest};all_points={(x,y) for x,y,c in points}
   if key in exact:
    for r in exact[key].get('terrain_adjustments',[]):
     n=next(n for n in entry['nodes'] if n['campDataId']==r['node']);assert n['state']==9 and tuple(r['source']) in all_points;put(n,r['source'])
    exact[key]['terrain_adjustments']=[];exact[key]['source']='Turkish export nodes and original Turkish terrain markers'
    catalog(d,mid);review.append([cid,mid,'export',len(entry['nodes']),len(active),None]);continue
   # Do not copy cross-map cloned escort NPCs. Rebuild only this map's sections.
   for part in PARTS:
    section=d.setdefault(part,{})
    for k in list(section):
     if belongs(k,mid):del section[k]
   old_nodes=entry['nodes']; start_hint=entry.get('start',[50,50]);old_end=next((n for n in old_nodes if n['masterType']==(41 if final else 62) and (final or n['state']==16)),None)
   end_hint=coord(old_end) if old_end else (100-start_hint[0],100-start_hint[1]);nodes=[];pids={}
   # Exact extra layouts preserve original node IDs, states, sprite IDs, coordinates.
   raw=EXACT_EXTRA.get(mid)
   if raw:
    for suffix,master,sprite,state,x,y,pid in raw:
     n=model_node(mid,suffix,master,sprite,state,(x,y),pid);nodes.append(n);pids[n['campDataId']]=pid
    provenance='export';start=coord(nodes[0]);
   else:
    # Prefer another exported map of this campaign when its visible points agree.
    donors=[]
    for other in old['stages']:
     for dm in other:
      if str(dm) not in exact and dm not in EXACT_EXTRA:continue
      if dm in EXACT_EXTRA:
       dn=[model_node(dm,*r[:4],(r[4],r[5]),r[6]) for r in EXACT_EXTRA[dm]]
      else:dn=old['maps'][str(dm)]['nodes']
      if dm==mid or any(n['masterType']==41 for n in dn)!=final:continue
      visible=[n for n in dn if n['state']==1 or n['masterType']==62];matched=sum(coord(n) in active for n in visible);total=len(visible)
      if total>=4 and matched==total and all(coord(n) in all_points for n in dn):donors.append((matched,dm,dn))
    if donors:
     _,dm,dn=max(donors,key=lambda x:x[0]); provenance=f'sibling roles {dm}'
     for src in dn:
      if coord(src) not in all_points:continue
      n=retarget(copy.deepcopy(src),dm,mid);n['nodeId']=n['campDataId'];nodes.append(n)
      sk=str(src['campDataId']);nk=str(n['campDataId'])
      if src['masterType']==61:
       for part in PARTS:
        if sk not in old.get(part,{}):continue
        d[part][nk]=retarget(copy.deepcopy(old[part][sk]),dm,mid)
        if part=='battles':d[part][nk].update(map=mid,mapTempId=mid)
        if part=='confirms':d[part][nk]['confirm']['nodeId']=int(nk)
      if n['masterType']==42:
       b=old['battles'].get(sk,{});us=enemies(b);pids[n['campDataId']]=us[0]['tempId'] if us else next((r[6] for r in EXACT_EXTRA.get(dm,[]) if r[0]==src['campDataId']%100),family[0])
     start=coord(next(n for n in nodes if n['masterType']==40))
    else:
     provenance='marker roles inferred';start,end=choose_role_points(sorted(active),start_hint,end_hint)
     # Special evidence from the matching Serenity Lake layout for 1312.
     if mid==1312:start,end=(29,12),(21,81);provenance='Serenity Lake 1351 role analogue'
     nodes=[model_node(mid,1,40,2301,1,start)];remaining=sorted(active-{start,end},key=lambda p:dist(p,start));
     if mid==1312:remaining=[(70,34),(80,63),(52,84),(20,39),(16,47)]
     # Preserve a chest where there is room, without crowding out required fights.
     chest=None
     if len(remaining)>=5:
      chest=(16,47) if mid==1312 else min(remaining,key=lambda p:min((dist(p,coord(n)) for n in old_nodes if n['masterType']==61 and n['sonType']==2203),default=999999))
      remaining.remove(chest)
     for i,p in enumerate(remaining,2):
      # Alternating named enemies; at least one required enemy each map.
      pid=family[(i-2)%len(family)];n=model_node(mid,i,42,PAWN_SPRITE[pid],1,p);nodes.append(n);pids[n['campDataId']]=pid
     suffix=len(nodes)+1;nodes.append(model_node(mid,suffix,41 if final else 62, HERO_SPRITE.get(pid_boss,old_end['sonType'] if old_end else 2141) if final else (old_end['sonType'] if old_end else 2331),1 if final else 16,end,pid_boss if final else 0))
     if chest:nodes.append(model_node(mid,suffix+1,61,2203,1,chest))
   entry['nodes']=nodes;entry['start']=list(start);entry.pop('plot',None)
   normal=[n for n in nodes if n['masterType']==42 and n['state']==1];gate=next((n for n in nodes if n['masterType']==62),None);bn=next((n for n in nodes if n['masterType']==41),None)
   if not normal or (final and not bn) or (not final and not gate):raise ValueError(f'Incomplete map {mid}')
   group='|'.join(str(n['campDataId']) for n in normal)
   ordered=[next(n for n in nodes if n['masterType']==40),*normal,gate or bn]
   for a,b in zip(ordered,ordered[1:]):a['nextNodeIds']=str(b['campDataId'])
   for i,n in enumerate(normal):
    k=str(n['campDataId']);pid=pids.get(n['campDataId'],family[i%len(family)])
    if pid not in pawns or pid not in FAMILY[cid]:pid=family[i%len(family)]
    p=pawns[pid];n.update(nodeName=p['PawnName'],level=int(p.get('Level',n['level'])),sonType=PAWN_SPRITE[pid],param3=group if gate else '',param4=str(gate['campDataId']) if gate else '');d['battles'][k]=pawn_battle(ordinary,mid,pid,pawns);n['fightCapaity']=next((o.get('fightCapaity',0) for o in old_nodes if o['masterType']==42 and o['state']==1 and o.get('fightCapaity',0)>0),0)
   if gate:d['portals'][str(gate['campDataId'])]=stage[idx+1]
   if bn:
    p=heroes[pid_boss];bn.update(nodeName=p['TemplateName'],heroTempId=pid_boss,level=int(p['Grades']),fightCapaity=old_end.get('fightCapaity',0) if old_end else 0);d['battles'][str(bn['campDataId'])]=boss_battle(boss,mid,pid_boss,heroes)
    # Preserve distinct preexisting boss quest drops, never attach to a wrong boss.
    if old_end and str(old_end['campDataId']) in old.get('drops',{}):d['drops'][str(bn['campDataId'])]=copy.deepcopy(old['drops'][str(old_end['campDataId'])])
   for n in nodes:
    k=str(n['campDataId'])
    if n['masterType']==61 and n['sonType']==2203 and k not in d['confirms']:add_chest(d,n,example)
    elif n['masterType']==61 and n['sonType']==2337:
     n.update(nodeName='Swamp Goddess Statue',param2=1,param3='1801');d['confirms'][k]={'confirm':{'title':'Hints','body':'Activate the Swamp Goddess Statue?','mapId':mid,'nodeId':int(k),'itemTempId':0,'itemCount':0,'type':0}}
    elif n['state']==9 and n['masterType']==42 and raw:
     pid=pids[n['campDataId']];n.update(nodeName=pawns[pid]['PawnName'],level=int(pawns[pid]['Level']));d['battles'][k]=pawn_battle(ordinary,mid,pid,pawns)
   if mid==1312:
    # Same role pattern as Turkish 1351; lair type and loot are inferred from this campaign's 1311.
    srcmid=1311;src=old['maps'][str(srcmid)]['nodes'];lair=next(n for n in src if n['masterType']==61 and n['sonType']==2345);lk=str(lair['campDataId']);suffix=max(n['campDataId']%100 for n in nodes)+1;new=copy.deepcopy(lair);new.update(nodeId=mid*100+suffix,campDataId=mid*100+suffix);put(new,(57,52));new['param4']='|'.join(str(mid*100+suffix+i) for i in range(3));nodes.append(new)
    for i,pt in enumerate([(62,49),(49,54)],1):nodes.append(model_node(mid,suffix+i,42,6004,9,pt))
    nk=str(new['campDataId']);d['battles'][nk]=copy.deepcopy(old['battles'][lk]);d['battles'][nk].update(map=mid,mapTempId=mid)
    for part in ('confirms','wins'):
     d[part][nk]=copy.deepcopy(old[part][lk]);
    d['confirms'][nk]['confirm']['nodeId']=int(nk)
   if raw:
    inferred.pop(key,None)
    exact[key]={'source':'Turkish export original nodes; inferred formations and interaction rewards','terrain_adjustments':[]}
   else:inferred[key]={'source':provenance,'boss_identity':'quest' if final and cid in BOSS_QUEST else 'inferred' if final else None,'boss_sprite_evidence':'template/capture analogue' if final and pid_boss in HERO_SPRITE else 'unverified existing sprite' if final else None,'unused_markers':sorted(all_points-{coord(n) for n in nodes})}
   catalog(d,mid);review.append([cid,mid,provenance,len(nodes),len(active),pid_boss if final else None])
 # Per-stage quest constraints: use required named enemy, not unrelated cloned pawns.
 for stage in d['stages']:
  if not all(m in d.get('inventado',[]) for m in stage):continue
  keys=[str(n['campDataId']) for m in stage for n in d['maps'][str(m)]['nodes'] if n['masterType']==42 and n['state']==1]
  for pid in QUEST_PAWNS.get(cid,[]):
   if not any(u['tempId']==pid for k in keys for u in enemies(d['battles'][k])):
    k=next((k for k in keys if str(int(k)//100) in inferred),None)
    if k is None:raise ValueError(f'Quest pawn {pid} absent in exact stage {stage}')
    mid=int(k)//100;n=next(n for n in d['maps'][str(mid)]['nodes'] if str(n['campDataId'])==k);p=pawns[pid];n.update(nodeName=p['PawnName'],sonType=PAWN_SPRITE[pid],level=int(p['Level']));d['battles'][k]=pawn_battle(ordinary,mid,pid,pawns);catalog(d,mid)
 if cid in COLLECTION:
  item,pids=COLLECTION[cid]
  for k in list(d['drops']):
   d['drops'][k]=[r for r in d['drops'][k] if r[0]!=item]
   if not d['drops'][k]:del d['drops'][k]
  for k,b in d['battles'].items():
   count=sum(u['tempId'] in pids for u in enemies(b))
   if count:d['drops'].setdefault(k,[]).append([item,count,1.0])
 for stage in d['stages']:
  if all(m in d.get('inventado',[]) for m in stage):
   bs=[b for k,b in d['battles'].items() if int(k)//100 in stage]
   for pid in QUEST_PAWNS.get(cid,[]):
    if not any(u['tempId']==pid for b in bs for u in enemies(b)):raise ValueError(f'Missing quest pawn {pid} in {stage}')
   if cid in BOSS_QUEST and not any(h['side']==2 and h['tempId']==BOSS[cid] for b in bs for h in b['heroes']):raise ValueError(f'Missing quest boss {BOSS[cid]} in {stage}')
   if cid in COLLECTION and not any(r[0]==COLLECTION[cid][0] and r[1]>0 for k,rs in d['drops'].items() if int(k)//100 in stage for r in rs):raise ValueError(f'Missing quest drop in {stage}')
  for mid in stage:
   if mid not in d.get('inventado',[]):continue
   e=d['maps'][str(mid)];ids={n['campDataId'] for n in e['nodes']};points={(x,y) for x,y,c in markers[mid]};assert len(ids)==len(e['nodes']) and tuple(e['start']) in points
   for n in e['nodes']:
    k=str(n['campDataId']);assert coord(n) in points,(mid,n);assert n['nodeId']==n['campDataId'] or str(mid) in exact
    if n['masterType'] in (41,42) and n['state']==1:assert k in d['battles'],k
    for f in ['preNodeIds','nextNodeIds']+(['param3','param4'] if n['masterType']==42 else []):
     for v in str(n[f]).split('|'):
      if v and v!='0':assert int(v.split(',')[0]) in ids,(mid,f,v)
    if n['masterType']==62 and n['state']==16:assert d['portals'][k]==stage[stage.index(mid)+1]
 return d


import sqlalchemy as sa
from alembic import op

revision = "0165"
down_revision = "0164"
branch_labels = None
depends_on = None
CONTENTS = sa.table("campaign_contents", sa.column("campaign_id"), sa.column("data"))
BACKUP = "turkish_solo_0165_backup"
PAYLOAD = ROOT / "0165_turkish_solo.json"


def read_bundle():
    return json.loads(PAYLOAD.read_text(encoding="utf-8"))


def prepare(conn, bundle):
    pending = []
    seen = set()
    # Complete validation happens before any write or backup-table creation.
    for row in bundle["payload"]:
        cid = int(row["campaign"])
        if cid in seen or row["after"]["campaign"] != cid or cid >= 9000:
            raise RuntimeError(f"Invalid or duplicate payload campaign {cid}")
        seen.add(cid)
        raw = conn.execute(sa.select(CONTENTS.c.data).where(CONTENTS.c.campaign_id == cid)).scalar_one()
        old = json.loads(raw)
        if digest(old) != row["before_sha256"]:
            raise RuntimeError(f"Campaign {cid} differs from the audited 0164 baseline; refusing to overwrite it")
        if old["stages"] != row["after"]["stages"] or old["inventado"] != row["after"]["inventado"]:
            raise RuntimeError(f"Campaign {cid}: unexpected stage or generated map membership")
        pending.append((cid, raw, row["after"]))
    markers = {int(k): v for k, v in bundle["markers"].items()}
    pawns = {int(k): v for k, v in bundle["pawns"].items()}
    heroes = {int(k): v for k, v in bundle["heroes"].items()}
    for cid_text, stages in bundle["extra_stages"].items():
        cid = int(cid_text)
        if cid in seen or cid not in (1205, 1307):
            raise RuntimeError(f"Unexpected dynamic campaign {cid}")
        seen.add(cid)
        raw = conn.execute(sa.select(CONTENTS.c.data).where(CONTENTS.c.campaign_id == cid)).scalar_one()
        old = json.loads(raw)
        if old["campaign"] != cid or old["stages"] != stages or set(old["inventado"]) != {m for stage in stages for m in stage} or old.get("reconstructed_layouts"):
            raise RuntimeError(f"Campaign {cid}: unexpected generated baseline")
        new = rebuild(copy.deepcopy(old), markers, pawns, heroes, bundle["chest_example"], [])
        pending.append((cid, raw, new))
    return pending


def upgrade():
    conn = op.get_bind()
    pending = prepare(conn, read_bundle())
    backup = op.create_table(BACKUP,
        sa.Column("campaign_id", sa.Integer(), primary_key=True),
        sa.Column("original", sa.Text(), nullable=False),
        sa.Column("after_sha256", sa.String(64), nullable=False))
    for cid, raw, data in pending:
        conn.execute(backup.insert().values(campaign_id=cid, original=raw, after_sha256=digest(data)))
        conn.execute(CONTENTS.update().where(CONTENTS.c.campaign_id == cid).values(data=json.dumps(data, ensure_ascii=False)))


def downgrade():
    conn = op.get_bind()
    backup = sa.table(BACKUP, sa.column("campaign_id"), sa.column("original"), sa.column("after_sha256"))
    rows = conn.execute(sa.select(backup)).all()
    for cid, original, expected in rows:
        raw = conn.execute(sa.select(CONTENTS.c.data).where(CONTENTS.c.campaign_id == cid)).scalar_one()
        if digest(json.loads(raw)) != expected:
            raise RuntimeError(f"Campaign {cid} changed after 0165; refusing to overwrite it")
    for cid, original, expected in rows:
        conn.execute(CONTENTS.update().where(CONTENTS.c.campaign_id == cid).values(data=original))
    op.drop_table(BACKUP)
