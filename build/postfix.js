// Nachbearbeitung der Plandaten nach dem Merge (Floyd 20.12.2026): Ferien = selbststaendig, Tagesinhalte verschieben.
const fs = require('fs');
module.exports = function postfix(D){
  let cfg; try{ cfg = JSON.parse(fs.readFileSync('build/ferien.json','utf8')); }catch(e){ return; }
  const days = k => { const m = {}; Object.values(D.PLANS[k]||{}).forEach(w=>(w.days||[]).forEach(d=>{ if(d && d.date) m[d.date] = d; })); return m; };
  (cfg.move||[]).forEach(mv=>{
    const m = days(mv.key), a = m[mv.from], b = m[mv.to]; if(!a || !b) return;
    const src = (a.sessions||[]).flatMap(s=>(s.cats||[]).flatMap(c=>(c.items||[]).map(it=>({cat:c.name, it}))));
    if(!src.length) return;
    if(!b.sessions || !b.sessions.length) b.sessions = [{name:'Session 1', time:'', ort:null, cats:[], notiz:null}];
    const s0 = b.sessions[0];
    src.forEach(({cat, it})=>{ let c = s0.cats.find(x=>x.name===cat); if(!c){ c = {name:cat, items:[]}; s0.cats.push(c); } if(!c.items.some(x=>x.ex===it.ex)) c.items.push(it); });
    a.sessions = [];
    console.log('Inhalte verschoben', mv.key, mv.from, '->', mv.to, '('+src.length+')');
  });
  const S = cfg.selbst; if(S){ let n = 0;
    Object.keys(D.PLANS).filter(k=>k.startsWith(S.prefix||'a:')).forEach(k=>Object.values(D.PLANS[k]).forEach(w=>(w.days||[]).forEach(d=>{
      if(!d || !d.date || d.date < S.from || d.date > S.to) return;
      const has = (d.sessions||[]).some(s=>(s.cats||[]).some(c=>(c.items||[]).length));
      if(has){ d.selbst = true; d.ort = 'Selbstständig'; d.ortType = null; d.zeit = null; d.trainer = null; d.sonstiges = null; n++; }
      else { d.ort = null; d.ortType = null; d.zeit = null; d.trainer = null; d.sonstiges = null; }
    })));
    console.log('Ferien selbstständig:', n, 'Tage'); }
};
