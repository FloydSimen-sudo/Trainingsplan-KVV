// Aktualisiert NUR eine Gruppe (env GKEY z.B. 'g:U15 II') auf Basis des letzten committeten Live-Stands (HEAD).
const fs=require('fs'),crypto=require('crypto');
const H=process.env.TP_TMP+'/', GKEYS=process.env.GKEY.split('|');
const raw=fs.readFileSync(H+'prev.enc.js','utf8');
const u=JSON.parse(raw.slice(raw.indexOf('{'),raw.lastIndexOf('}')+1));
const key=crypto.pbkdf2Sync(process.env.TP_PASSWORD,Buffer.from(u.salt,'base64'),u.iterations,32,'sha256');
const ct=Buffer.from(u.ct,'base64');
const dc=crypto.createDecipheriv('aes-256-gcm',key,Buffer.from(u.iv,'base64'));dc.setAuthTag(ct.slice(-16));
const prev=JSON.parse(Buffer.concat([dc.update(ct.slice(0,-16)),dc.final()]).toString('utf8'));
const cur=JSON.parse(fs.readFileSync(H+'tp-data.gruppe.js','utf8').trim().slice('window.TPDATA = '.length).replace(/;\s*$/,''));
const TODAY=new Date().toISOString().slice(0,10);
let setN=0,clrN=0;
for(const GKEY of GKEYS){ const GID=GKEY.slice(2);
const take=(f,k)=>{ if(cur[f]&&cur[f][k]!==undefined){ prev[f]=prev[f]||{}; prev[f][k]=cur[f][k]; } };
for(const f of ['PLANS','CATS_BY_VIEW','SOURCE_INFO','JAHRESPLAN2027','PLANS2027_INFO']) take(f,GKEY);
for(const f of ['JAHRESPLAN_GROUP','JAHRESPLAN_GROUP_SOURCE']) take(f,GID);
for(const sn of Object.keys(cur.SEASON_STATS||{})){ if(cur.SEASON_STATS[sn][GKEY]!==undefined){ prev.SEASON_STATS[sn]=prev.SEASON_STATS[sn]||{}; prev.SEASON_STATS[sn][GKEY]=cur.SEASON_STATS[sn][GKEY]; } }
// Trainingsorte laut Google Kalender
const ok=JSON.parse(fs.readFileSync('build/ort_kalender.json','utf8')); const ORT={Bouldern:'SB Dornbirn',Lead:'K1'};
const all=Object.values(ok).flatMap(o=>Object.keys(o)).sort(); const HORIZON=all[all.length-1];
const P=prev.PLANS[GKEY]||{}; if(ok[GID]) for(const w of Object.values(P)) for(const d of (w.days||[])){
  if(d.date<TODAY||d.date>HORIZON) continue;
  const t=ok[GID][d.date];
  if(t){ if(d.ort!==(d.ortX||ORT[t])||d.ortType!==t) setN++; d.ort=d.ortX||ORT[t]; d.ortType=t; }
  else if(d.ort||d.ortType){ d.ort=null; d.ortType=null; clrN++; }
}
}
prev.EXHOW=Object.assign(prev.EXHOW||{},cur.EXHOW||{});
if(cur.DOKU){prev.DOKU=cur.DOKU;prev.DOKU_START=cur.DOKU_START;}
if(cur.LOADW) prev.LOADW=cur.LOADW;
const _p=n=>String(n).padStart(2,'0');
{const f=new Intl.DateTimeFormat('de-AT',{timeZone:'Europe/Vienna',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}).formatToParts(new Date()).reduce((o,x)=>(o[x.type]=x.value,o),{});
prev.GENERATED=f.day+'.'+f.month+'.'+f.year+', '+f.hour+':'+f.minute;}

require('./postfix.js')(prev);
// Einheiten nur bis zum Stichtag (build/plan_until.json, Floyd 09.12.2026: bis KW52)
try{ const PUJ=JSON.parse(fs.readFileSync('build/plan_until.json','utf8')), PU=PUJ.until, PUX=PUJ.except||[]; if(PU){ let n=0;
  for(const k of Object.keys(prev.PLANS||{})){ if(!/^[ag]:/.test(k) || (PUX.indexOf(k)>=0 || PUX.some(x=>x.endsWith('*') && k.startsWith(x.slice(0,-1))))) continue; for(const wk of Object.keys(prev.PLANS[k])){ const w=prev.PLANS[k][wk]; const d0=(w&&w.days&&w.days[0]&&w.days[0].date)||''; if(d0 && d0>PU){ delete prev.PLANS[k][wk]; n++; } } }
  console.log('Wochen nach '+PU+' ausgeblendet: '+n); } }catch(e){}
fs.writeFileSync('tp-data.js','window.TPDATA = '+JSON.stringify(prev)+';\n');
console.log('Gruppen',GKEYS.join(','),'aktualisiert; Orte aus Kalender gesetzt',setN,'geleert',clrN);
