
// ---- Doku-Reiter (Einzelathlet:innen) + Abgabequote (Floyd, 02.12.2026) ----
TAB_ICONS.Doku = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 11l3 3 8-8"/><path d="M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9"/></svg>';
function btTodayIso(){ const t = new Date(); return btIso(t.getFullYear(), t.getMonth(), t.getDate()); }
function btDokuOf(name){ return (D.DOKU && D.DOKU[name]) || {}; }
function btPlannedDays(key, from, to, opt){
  const out = new Set();
  Object.values(D.PLANS[key] || {}).forEach(w=>(w.days||[]).forEach(dd=>{
    if(!dd || !dd.date || dd.date < from || dd.date > to) return;
    if(dd.cancel && !dd.cancel.p) return;
    if(opt && opt.noSelbst && dd.selbst) return;
    const has = (dd.sessions||[]).some(s=>(s.cats||[]).some(c=>(c.items||[]).length));
    if(has) out.add(dd.date);
  }));
  return out;
}
function btDokuDays(name, from, to){
  const dk = btDokuOf(name); const out = new Set();
  Object.keys(dk).forEach(d=>{ if(d >= from && d <= to && !dk[d].ungeplant) out.add(d); });
  return out;
}
function btQuoteRow(label, n, base){
  const pct = base ? Math.round(100*n/base) : null;
  const w = pct==null ? 0 : Math.min(100, pct);
  return '<div class="btQRow"><div class="t"><span class="n">'+esc(label)+'</span><span class="c">'+n+'/'+base+' · '+(pct==null?'-':pct+'%')+'</span></div><div class="bar"><div style="width:'+w+'%"></div></div></div>';
}
function btQuoteSolo(key, name){
  const from = D.DOKU_START || '2026-09-04', to = btTodayIso();
  const planned = btPlannedDays(key, from, to);
  const dd = btDokuDays(name, from, to);
  return '<div class="btQuote"><div class="btQH"><span>Trainingsdoku-Abgabequote</span><span class="r">seit '+esc(btFmtD(from))+'</span></div>'
    + btQuoteRow(name, dd.size, planned.size)
    + '<div class="btQF">Tage mit abgegebener Doku im Verhältnis zu den geplanten Trainingstagen bis heute (ungeplante Trainings zählen nicht).</div></div>';
}
function btQuoteGroup(key, gid){
  const g = (D.GROUPS||[]).find(x=>x.id===gid); if(!g || !g.athletes || !g.athletes.length) return '';
  const from = D.DOKU_START || '2026-09-04', to = btTodayIso();
  const planned = btPlannedDays(key, from, to, {noSelbst:true});
  const rows = g.athletes.map(a=>({n:a.n, d:btDokuDays(a.n, from, to).size})).sort((a,b)=>a.d-b.d);
  return '<div class="btQuote"><div class="btQH"><span>Trainingsdoku-Abgabequote</span><span class="r">seit '+esc(btFmtD(from))+'</span></div>'
    + rows.map(r=>btQuoteRow(r.n, r.d, planned.size)).join('')
    + '<div class="btQF">Tage mit abgegebener Doku je Athlet:in im Verhältnis zu den '+planned.size+' Gruppentrainings bis heute (ohne entfallene und selbstständige Tage, ungeplante Trainings zählen nicht). Über 100 % = mehr Doku-Tage als Gruppentrainings.</div></div>';
}
function btFmtD(iso){ const p = String(iso).split('-'); return p.length===3 ? (+p[2])+'.'+(+p[1])+'.'+p[0] : iso; }
const BT_WD = ['Sonntag','Montag','Dienstag','Mittwoch','Donnerstag','Freitag','Samstag'];
function btScale(label, v, max){
  const n = (typeof v === 'number') ? Math.round(v) : 0;
  return '<div style="display:flex;flex-direction:column;gap:7px"><div class="scaleLabel"><span class="l">'+esc(label)+'</span><span class="v">'+(v==null?'-':esc(String(v)).replace('.',','))+' / '+max+'</span></div><div class="cells">'+Array.from({length:max},(_,i)=>'<div class="cell'+(i<n?' on':'')+'"></div>').join('')+'</div></div>';
}
function btNum(v, u){ return v==null ? '-' : String(v).replace('.',',')+(u||''); }
function renderDokuDay(name){
  const iso = state.dokIso; const rec = btDokuOf(name)[iso];
  const p = iso.split('-'); const wd = BT_WD[new Date(Date.UTC(+p[0], +p[1]-1, +p[2])).getUTCDay()];
  let h = '<div id="btDayWrap"><button class="btBack" data-bt="dback"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/></svg> Kalender</button>';
  h += '<div class="btBanner" style="background:#7ed957;color:#000"><span class="d">'+esc(wd+', '+btFmtD(iso))+'</span><span class="o">Trainingsdoku</span></div>';
  if(!rec){ return h + '<div class="dashed">Für diesen Tag wurde keine Doku abgegeben.</div></div>'; }
  const ss = (rec.sessions && rec.sessions.length) ? rec.sessions : [rec];
  ss.forEach(s=>{
    const hasNum = ['mot','eb','ee','fitness','dur','load'].some(k=>typeof s[k]==='number');
    if(!hasNum){
      h += '<div class="dokuBlock"><div style="display:flex;align-items:baseline;justify-content:space-between;gap:8px"><span style="font:700 14px/1.25 Archivo,sans-serif">'+esc(s.titel || (s.session ? 'Session '+s.session : 'Doku'))+'</span>'+(s.bereich ? '<span class="btTag ok">'+esc(s.bereich)+'</span>' : '')+'</div>'
        + '<div class="noteBlock btDokNote"><span class="l">Notiz</span><span class="t">'+(s.notiz ? esc(s.notiz) : '-')+'</span></div></div>';
      return;
    }
    h += '<div class="dokuBlock">'
      + '<div style="display:flex;align-items:baseline;justify-content:space-between;gap:8px"><span style="font:700 14px/1.2 Archivo,sans-serif">'+(s.session ? 'Session '+s.session : 'Doku')+'</span>'
      + (s.ungeplant ? '<span class="btTag">Ungeplantes Training</span>' : (s.umsetzung===true ? '<span class="btTag ok">Plan umgesetzt</span>' : (s.umsetzung===false ? '<span class="btTag no">Plan nicht umgesetzt</span>' : ''))) + '</div>'
      + btScale('Motivation', s.mot, 5)
      + btScale('Erschöpfung Beginn', s.eb, 10)
      + btScale('Intensität (RPE)', s.ee, 10)
      + btScale('Fitness nach Gefühl', s.fitness, 10)
      + '<div class="durRow"><div class="durBox"><span class="k">Dauer</span><span class="v">'+btNum(s.dur,' h')+'</span></div><div class="durBox"><span class="k">Load</span><span class="v">'+btNum(s.load)+'</span></div></div>'
      + '<div class="noteBlock btDokNote"><span class="l">Notiz aus der Trainingsdoku</span><span class="t">'+(s.notiz ? esc(s.notiz) : '-')+'</span></div>'
      + '</div>';
  });
  if(ss.length > 1) h += '<div class="dokuBlock"><div class="loadRow"><span class="k">Gesamt-Load (Tag)</span><span class="v">'+btNum(rec.load)+'</span></div></div>';
  return h + '</div>';
}
function renderDokuBeta(view, key){
  const name = view.id;
  if(state.dokMode === 'day' && state.dokIso) return renderDokuDay(name);
  const t = new Date();
  if(state.calY == null){ state.calY = t.getFullYear(); state.calM = t.getMonth(); }
  const y = state.calY, m = state.calM, dk = btDokuOf(name);
  const first = new Date(Date.UTC(y, m, 1)); const lead = (first.getUTCDay()+6)%7;
  const dim = new Date(Date.UTC(y, m+1, 0)).getUTCDate(); const todayIso = btTodayIso();
  let cells = '';
  for(let i=0;i<lead;i++) cells += '<div class="btCal0"></div>';
  for(let d=1; d<=dim; d++){
    const iso = btIso(y,m,d); const r = dk[iso];
    cells += '<button class="btCal'+(iso===todayIso?' today':'')+(r?' has':'')+'" data-bt="dcal" data-iso="'+iso+'"><span class="dn">'+d+'</span>'+(r ? '<span class="btChk"><svg viewBox="0 0 24 24" fill="none" stroke="#5cc93a" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round"><path d="M4 12.5l5 5L20 6.5"/></svg></span>' : '')+'</button>';
  }
  return '<div id="btCalWrap"><div class="btCalHead"><button class="navBtn" data-bt="prev">‹</button><div class="btCalTitle">'+BT_MON[m]+' '+y+'</div><button class="navBtn" data-bt="next">›</button></div>'
    + '<div class="btCalGrid btCalDow">'+BT_DOW.map(x=>'<span>'+x+'</span>').join('')+'</div>'
    + '<div class="btCalGrid">'+cells+'</div>' + btQuoteSolo(key, name) + '</div>';
}

// ---- Load-Verlauf letzte 12 Monate, nur dokumentierte Werte (Floyd, 02.12.2026) ----
function btShortEv(n){ return String(n||'').replace(/\(.*?\)/g,'').replace(/\s*\d{1,2}\.\d{1,2}\.(?:\d{2,4})?(?:\s*[-–]\s*\d{1,2}\.\d{1,2}\.(?:\d{2,4})?)?/g,'').replace(/\?/g,'').trim().slice(0,24); }
function btLoadChart(name, key){
  const rows = (D.LOADW && D.LOADW[name]) || [];
  const DAY = 864e5, now = new Date(); const tNow = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  const curMon = isoWeekMonday(getISOWeek(new Date(tNow)).year, getISOWeek(new Date(tNow)).kw).getTime();
  const t0 = curMon - 52*7*DAY, t1 = curMon;
  const pts = rows.map(r=>({t:isoWeekMonday(r[0], r[1]).getTime(), load:r[2], days:r[3]})).filter(p=>p.t>=t0 && p.t<=t1);
  const W = 560, H = 250, pl = 34, pr = 34, pt = 100, axY = 212;
  const X = t=>pl + (t-t0)/(t1-t0)*(W-pl-pr);
  const withLoad = pts.filter(p=>typeof p.load==='number');
  const mx = Math.max(1, ...withLoad.map(p=>p.load));
  const Y = v=>pt + (1 - v/mx)*(axY-pt);
  let path = '', prev = null;
  pts.sort((a,b)=>a.t-b.t).forEach(p=>{
    if(typeof p.load !== 'number'){ prev = null; return; }
    const gap = !prev || (p.t - prev.t) > 7*DAY + 3600e3;
    path += (gap ? 'M' : 'L') + X(p.t).toFixed(1) + ' ' + Y(p.load).toFixed(1) + ' ';
    prev = p;
  });
  const dots = withLoad.map(p=>'<circle cx="'+X(p.t).toFixed(1)+'" cy="'+Y(p.load).toFixed(1)+'" r="2.6" fill="#00578a"><title>KW '+getISOWeek(new Date(p.t)).kw+': Load '+p.load+' ('+p.days+' Doku-Tage)</title></circle>').join('');
  const noLoad = pts.filter(p=>typeof p.load!=='number' && p.days>0).map(p=>'<rect x="'+(X(p.t)-2).toFixed(1)+'" y="'+(axY-5)+'" width="4" height="5" rx="1" fill="#E8A33D"><title>KW '+getISOWeek(new Date(p.t)).kw+': Doku ohne Dauer/Intensität</title></rect>').join('');
  // Monate
  let mt = ''; const MS = ['Jan','Feb','Mär','Apr','Mai','Jun','Jul','Aug','Sep','Okt','Nov','Dez'];
  const d0 = new Date(t0);
  for(let i=0;i<=13;i++){
    const tm = Date.UTC(d0.getUTCFullYear(), d0.getUTCMonth()+i, 1); if(tm<t0 || tm>t1+6*DAY) continue;
    const m = new Date(tm).getUTCMonth(), x = X(tm);
    mt += '<line x1="'+x.toFixed(1)+'" y1="'+axY+'" x2="'+x.toFixed(1)+'" y2="'+(axY+4)+'" stroke="#9aa3a9" stroke-width=".8"/><text x="'+(x+2).toFixed(1)+'" y="'+(axY+14)+'" font-size="9" fill="#5b6a73">'+MS[m]+(m===0?' '+new Date(tm).getUTCFullYear():'')+'</text>';
  }
  // Events: WK laut Jahresplan, Trainingslager/Fels, Testungen
  const ev = []; const jp = D.JAHRESPLAN2027 ? D.JAHRESPLAN2027[key] : null;
  if(jp){
    (jp.wk||[]).forEach(w=>{ const t = Date.parse(w.date+'T00:00:00Z'); ev.push({t, n:btShortEv(w.name)||'WK', c:'#d6262b'}); });
    [['fels','#3a7d44'],['test','#00578a'],['sonst','#7a858c']].forEach(([tk,c])=>((jp.tracks||{})[tk]||[]).forEach(b=>{ const w = jp.weeks[b.s]; if(w && b.t) ev.push({t:Date.parse(w.mon+'T00:00:00Z'), n:btShortEv(b.t), c}); }));
  }
  let evs = ''; const grp = [];
  ev.filter(e=>e.t>=t0 && e.t<=t1+6*DAY).sort((a,b)=>a.t-b.t).forEach(e=>{
    const x = X(Math.min(e.t, t1));
    evs += '<line x1="'+x.toFixed(1)+'" y1="'+axY+'" x2="'+x.toFixed(1)+'" y2="'+(pt-8)+'" stroke="'+e.c+'" stroke-width="1" stroke-dasharray="3 3" opacity=".8"/>';
    const g = grp[grp.length-1];
    if(g && x - g.x < 11){ if(g.n.indexOf(e.n)<0) g.n.push(e.n); } else grp.push({x, n:[e.n], c:e.c});
  });
  grp.forEach(g=>{ evs += '<text transform="translate('+(g.x+2).toFixed(1)+','+(pt-10)+') rotate(-60)" font-size="8.5" font-weight="600" fill="'+g.c+'">'+esc(g.n.join(' · ').slice(0,30))+'</text>'; });
  const svg = '<svg viewBox="0 0 '+W+' '+H+'" width="'+W+'" height="'+H+'" role="img" aria-label="Load-Verlauf" style="display:block;min-width:460px;width:100%;height:auto;overflow:visible">'
    + '<line x1="'+pl+'" y1="'+axY+'" x2="'+(W-pr)+'" y2="'+axY+'" stroke="#c9d2d8"/>'
    + '<line x1="'+pl+'" y1="'+pt+'" x2="'+(W-pr)+'" y2="'+pt+'" stroke="#eef2f4"/>'
    + '<text x="'+(pl-4)+'" y="'+(pt+3)+'" font-size="9" text-anchor="end" fill="#5b6a73">'+Math.round(mx)+'</text>'
    + '<text x="'+(pl-4)+'" y="'+axY+'" font-size="9" text-anchor="end" fill="#5b6a73">0</text>'
    + mt + evs + (path ? '<path d="'+path+'" fill="none" stroke="#00578a" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>' : '') + dots + noLoad + '</svg>';
  const nW = withLoad.length, nDoc = pts.filter(p=>p.days>0).length;
  return '<div class="btQuote"><div class="btQH"><span>Load-Verlauf</span><span class="r">letzte 12 Monate</span></div>'
    + (nW ? '' : '<div class="btQF"><b>Noch keine dokumentierten Load-Werte</b> in den letzten 12 Monaten.</div>')
    + '<div class="btLoadScroll">'+svg+'</div>'
    + '<div class="btQF">Wochen-Load nur aus der Trainingsdoku (Intensität × Dauer bzw. eingetragener Load) – nichts aus dem Trainingsplan geschätzt. '+nW+' Wochen mit Load, '+nDoc+' Wochen mit Doku. Orange Marke = Doku ohne Dauer/Intensität, Lücke = keine Doku. Gestrichelt: Wettkämpfe (rot), Trainingslager/Fels (grün), Testungen (blau), Sonstiges (grau) laut Jahresplan.</div></div>';
}

// ---- Floyd-Seite: eigenes Training, separat verschluesselt (floyd-data.enc.js), Floyd 07.12.2026 ----
const BT_FLOYD = {ok:false, ask:false, msg:'', busy:false};
function btFloydBox(){
  if(!window.FLOYD_ENC) return '';
  if(BT_FLOYD.ask && !BT_FLOYD.ok){
    return '<div class="btFloydAsk"><input id="btFloydPw" type="password" autocomplete="off" placeholder="Passwort Floyd"'+(BT_FLOYD.busy?' disabled':'')+'><button data-bt="floydGo"'+(BT_FLOYD.busy?' disabled':'')+'>'+(BT_FLOYD.busy?'…':'Öffnen')+'</button>'+(BT_FLOYD.msg?'<span class="m">'+esc(BT_FLOYD.msg)+'</span>':'')+'</div>';
  }
  return '<div><button class="btFloydBtn" data-bt="floyd">Floyd</button></div>';
}
async function btFloydDecrypt(pw){
  const enc = window.FLOYD_ENC; if(!enc) return null;
  try{
    const keyMat = await crypto.subtle.importKey('raw', new TextEncoder().encode(pw), {name:'PBKDF2'}, false, ['deriveKey']);
    const key = await crypto.subtle.deriveKey({name:'PBKDF2', salt:b64ToBytes(enc.salt), iterations:enc.iterations, hash:enc.hash||'SHA-256'}, keyMat, {name:'AES-GCM', length:256}, false, ['decrypt']);
    const buf = await crypto.subtle.decrypt({name:'AES-GCM', iv:b64ToBytes(enc.iv)}, key, b64ToBytes(enc.ct));
    return JSON.parse(new TextDecoder().decode(buf));
  }catch(e){ return null; }
}
function btFloydOpen(){
  const t = new Date(); const wk = getISOWeek(t);
  setState({view:{t:'a', id:'Floyd'}, tab:'Woche', einMode:'day', year:wk.year, kw:wk.kw, day:(t.getDay()+6)%7, picker:false, dokMode:'cal'});
}
async function btFloydTry(){
  const inp = document.getElementById('btFloydPw'); const pw = inp ? inp.value : '';
  if(!pw) return;
  BT_FLOYD.busy = true; BT_FLOYD.msg = ''; render();
  const data = await btFloydDecrypt(pw.trim());
  BT_FLOYD.busy = false;
  if(!data){ BT_FLOYD.msg = 'Passwort nicht erkannt.'; render(); return; }
  Object.assign(D.PLANS, data.PLANS || {}); D.DOKU = D.DOKU || {}; Object.assign(D.DOKU, data.DOKU || {}); Object.assign(D.SOURCE_INFO, data.SOURCE_INFO || {});
  BT_FLOYD.ok = true; BT_FLOYD.ask = false;
  btFloydOpen();
}
