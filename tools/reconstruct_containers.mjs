// Offline reconstruction only. Usage: node tools/reconstruct_containers.mjs ../wartune_client/tables <source> > src/wartune_server/persistence/migrations/versions/0164_container_rewards.json
import {readdirSync, readFileSync} from "node:fs";
import {join} from "node:path";
function reconstruct(xmls, source) {
  const decode=s=>s.replace(/&(?:#(\d+)|#x([\da-f]+)|quot|apos|amp|lt|gt);/gi,(m,d,h)=>d?String.fromCodePoint(+d):h?String.fromCodePoint(parseInt(h,16)):({"&quot;":'"',"&apos;":"'","&amp;":"&","&lt;":"<","&gt;":">"}[m]??m));
  const rows=xmls.flatMap(xml=>[...xml.matchAll(/<ItemTempInfo\s+([^>]*?)\/?>/g)].map(m=>Object.fromEntries([...m[1].matchAll(/(\w+)="([^"]*)"/g)].map(a=>[a[1],decode(a[2])]))));
  const byId=new Map(rows.map(r=>[+r.TemplateId,r]));
  const norm=s=>s.replace(/[.\s]+/g," ").trim().toLowerCase();
  const names=new Map();
  for(const r of rows.sort((a,b)=>Math.abs(+a.TemplateId)-Math.abs(+b.TemplateId))) {
    const k=norm(r.TemplateName);
    if(!names.has(k))names.set(k,[]);
    names.get(k).push(+r.TemplateId);
  }
  const allowed=new Set([-100,-200,-300,-400,-500,-600,-700]);
  const aliases={"lengendary":"legendary","soul crustal":"soul crystal"};
  const resolve=s=>{
    let k=norm(s);
    for(const [a,b] of Object.entries(aliases))k=k.replaceAll(a,b);
    const ids=names.get(k)??names.get(k.endsWith("s")?k.slice(0,-1):k+"s");
    if(!ids||new Set(ids).size!==1)return null;
    const id=ids[0];return id>0||allowed.has(id)?id:null;
  };
  const fixed=(...entries)=>({fixed:entries,pools:[],source:"client_description"});
  const pool=entries=>({fixed:[],pools:[{chance:[1,1],options:entries.map(e=>[...e,1])}],source:"client_description; uniform weights estimated"});
  const explicit={
    2060407:fixed([208014,100,100]),2060480:fixed([208014,1000,1000]),
    2060063:fixed([2129400,5,5]),2060064:fixed([2129500,5,5]),2060065:fixed([2129600,5,5]),2060066:fixed([2129700,5,5]),2060419:fixed([2129800,5,5]),
    2060487:pool([3290101,3290201,3290301,3290401,3290501].map(id=>[id,1,1])),
    2060488:fixed([3250101,3,3],[3260101,3,3]),2060489:fixed([3230101,10,10]),
    2060482:fixed([2100035,10,10],[2125057,20,20],[2125059,10,10]),
    2060044:fixed([208017,30,30],[208012,10,10]),2060028:pool([[-100,50000,50000],[-300,10000,10000]]),
  };
  const special=new Set([2060008,2060009,2060010,2060011,2060012,2060013,2060014,2060020,2131016,2131017,2131018,2131023]);
  const parseList=body=>{
    body=body.trim().replace(/[.!]$/,"").trim();
    if(!body||/[;!?]/.test(body)||/\b(chance|random|may|either|plus|unlock|following|set of|one of)\b/i.test(body))return null;
    body=body.replace(/([x×*]\s*\d[\d,]*(?:\s*[-~]\s*\d[\d,]*)?)\s+(?=[A-Z\[])(?!and\b|or\b)/g,"$1, ");
    const pieces=body.split(/,(?!\d{3}(?:\D|$))\s*|\s+(?:and|or)\s+/i);
    const out=[];
    for(let part of pieces){
      part=part.trim();if(!part)continue;
      let m=part.match(/^(.+?)\s*[x×*]\s*(\d[\d,]*)(?:\s*[-~]\s*(\d[\d,]*))?$/i), name,lo,hi;
      if(m){name=m[1];lo=+m[2].replaceAll(",","");hi=m[3]?+m[3].replaceAll(",",""):lo}
      else if(m=part.match(/^(\d[\d,]*)\s+(.+)$/)){name=m[2];lo=hi=+m[1].replaceAll(",","")}
      else{name=part;lo=hi=1}
      const id=resolve(name);
      if(id===null||!Number.isSafeInteger(lo)||!Number.isSafeInteger(hi)||lo<1||hi<lo)return null;
      out.push([id,lo,hi]);
    }
    return out.length?out:null;
  };
  const catalog={}, unresolved={}, delegated={};
  for(const r of rows.filter(r=>r.SonType==="206").sort((a,b)=>+a.TemplateId-+b.TemplateId)){
    const id=+r.TemplateId,d=r.Description.trim();
    if(special.has(id)){delegated[id]=r.TemplateName;continue}
    let entry=explicit[id], reason="unresolved wording, item identity, or quantity";
    if(!entry){
      const f=d.match(/(?:^|[,.]\s*)(?:contents|contains|containing|open to receive|open to obtain|open to get|open for|use[d]? to acquire):?\s*(.+)$/i);
      const one=d.match(/\bone of the following(?: items| rewards?)?:\s*(.+)$/i);
      if(one){
        const before=d.slice(0,one.index).trim();
        const startOnly=/^(?:(?:open|click)(?: it)? (?:to |for )?(?:randomly )?(?:get|obtain|receive|acquire)?|contains?|contents:?)\s*$/i.test(before);
        if(startOnly&&!/\bchance\b/i.test(before)){
          const a=parseList(one[1]);if(a)entry=pool(a);
        }else{
          const mixed=before.match(/^(?:contents:|contains:|open to receive:?)\s*(.+?)[.,]?\s+and\s*$/i);
          if(mixed&&!/\bchance\b/i.test(before)){
            const a=parseList(mixed[1]),b=parseList(one[1]);if(a&&b)entry={...pool(b),fixed:a};
          }
          reason="mixed/conditional rewards or undocumented odds";
        }
      } else if(f&&!/\b(chance|random|may contain|either|one of|or)\b/i.test(d)){
        const a=parseList(f[1]);if(a)entry=fixed(...a);
      }
    }
    if(entry){
      const all=[...entry.fixed,...entry.pools.flatMap(p=>p.options)];
      if(all.some(([t])=>t===id||(!allowed.has(t)&&(!byId.has(t)||t<1)))){
        reason="self-reward or unknown reward id";entry=null;
      }else if(all.some(([,lo,hi])=>lo!==hi)){
        entry.source+="; uniform quantity range estimated";
      }
    }
    if(entry)catalog[id]=entry;
    else unresolved[id]={name:r.TemplateName,description:d,reason};
  }
  if(Object.keys(catalog).length+Object.keys(unresolved).length+Object.keys(delegated).length!==rows.filter(r=>r.SonType==="206").length)throw Error("duplicate container ids");
  for(const id of Object.keys(explicit))if(!catalog[id])throw Error("missing explicit container "+id);
  return {source, catalog, delegated, unresolved};
}
function preserveLegacy(audit,xmls) {
  const decode=s=>s.replace(/&(?:#(\d+)|#x([\da-f]+)|quot|apos|amp|lt|gt);/gi,(m,d,h)=>d?String.fromCodePoint(+d):h?String.fromCodePoint(parseInt(h,16)):({"&quot;":'"',"&apos;":"'","&amp;":"&","&lt;":"<","&gt;":">"}[m]??m));
  const rows=xmls.flatMap(xml=>[...xml.matchAll(/<ItemTempInfo\s+([^>]*?)\/?>/g)].map(m=>Object.fromEntries([...m[1].matchAll(/(\w+)="([^"]*)"/g)].map(a=>[a[1],decode(a[2])]))));
  const norm=s=>s.replace(/[.\s]+/g," ").trim().toLowerCase();
  const index=new Map();for(const r of rows.sort((a,b)=>Math.abs(+a.TemplateId)-Math.abs(+b.TemplateId)))if(!index.has(norm(r.TemplateName)))index.set(norm(r.TemplateName),+r.TemplateId);
  const parse=body=>{
    body=body.trim().replace(/\.$/,"").trim();
    body=body.replace(/([x×]\s?\d(?:[\d,]*\d)?)\s+(?=[A-Z\[])/g,"$1, ");
    const goods=[];
    for(const part of body.split(/,(?!\d{3})\s*|\s+or\s+/)){
      const m=/^(?:(\d[\d,]*) (.+)|(.+?) ?[x×*] ?(\d[\d,]*)|(.+))$/.exec(part.trim());if(!m)return null;
      const [count,name]=m[1]?[m[1],m[2]]:m[4]?[m[4],m[3]]:["1",m[5]];
      const k=norm(name),tid=index.get(k)??index.get(k.endsWith("s")?k.slice(0,-1):k+"s"),n=+count.replaceAll(",","");
      if(tid===undefined||tid<0&&![-100,-200,-300,-400,-500,-600,-700].includes(tid)||!Number.isSafeInteger(n)||n<1)return null;
      goods.push([tid,n,n]);
    }
    return goods.length?goods:null;
  };
  const pool=options=>({chance:[1,1],options:options.map(e=>[...e,1])});
  const oldAccepted=[], stillUnresolved=[];
  for(const [id,r] of Object.entries(audit.unresolved)){
    const d=r.description,one=/one of the following(?: items| rewards)?:\s*/i.exec(d),fixed=/\b(?:Contents|Contains|containing):\s*/i.exec(d);
    if(!one&&(!fixed||/chance|may contain|random/i.test(d)))continue;
    const m=one||fixed;
    const raw=d.slice(m.index+m[0].length);
    const oldBody=raw.split(/\.(?=\s+[A-Z]|\s*$)|\bUnlocks\b/)[0];
    const old=parse(oldBody);
    if(!old)continue;
    oldAccepted.push(id);
    const body=raw.replace(/\.\s*Unlocks at level \d+\.?$/i,"").replace(/\.\s*Enhanced Bounty Scrolls provide an orange bounty quest\.?$/i,"");
    const options=parse(body);
    let entry=null;
    const prefix=d.slice(0,m.index).trim();
    if(options&&one){
      const pure=/(?:^|[.!]\s+)(?:(?:open(?: it| the .+? chest)?|click)(?:\s+to|\s+for)?\s+(?:a chance to\s+)?(?:randomly\s+)?(?:obtain|get|receive)|open chest,\s*chance to get|contains?|chance to obtain)\s*$/i.test(prefix);
      if(pure&&!/\b(contents|containing|plus|and one|also|may contain)\b/i.test(prefix)){
        entry={fixed:[],pools:[pool(options)],source:"client_description; legacy one-reward/ uniform weights and name tie-break retained (estimated)"};
      } else {
        const f=prefix.match(/^(?:contents|contains|open to get|open to receive|open to obtain):?\s*(.+?)[,;.]?\s+(?:and|(?:plus a random )?chance to (?:obtain|get)?|chance to)\s*$/i);
        if(f){
          const guaranteed=parse(f[1].trim().replace(/[,;.]$/,""));
          if(guaranteed)entry={fixed:guaranteed,pools:[pool(options)],source:"client_description; guaranteed rewards restored; legacy bonus roll and uniform weights retained (estimated)"};
        }
      }
    } else if(options&&!one){
      entry={fixed:options,pools:[],source:"client_description; legacy name tie-break retained"};
    }
    if(entry&&[...entry.fixed,...entry.pools.flatMap(p=>p.options)].every(([t])=>t!==+id)){
      audit.catalog[id]=entry;delete audit.unresolved[id];
    }else {
      r.reason+="; prior parser accepted only an incomplete/ambiguous reward list";
      stillUnresolved.push({id,name:r.name,description:d});
    }
  }
  return {audit,oldAccepted,stillUnresolved};
}
const [dir, source] = process.argv.slice(2);
if (!dir || !source) throw Error("Supply the extracted tables directory and provenance (client commit).");
const files = readdirSync(dir).filter(n => /^ItemTempInfos(?:\.\d+)?\.xml$/.test(n)).sort();
if (!files.length) throw Error("No ItemTempInfos XML files");
const xmls = files.map(n => readFileSync(join(dir,n),"utf8"));
console.log(JSON.stringify(preserveLegacy(reconstruct(xmls,source),xmls).audit,null,2));
