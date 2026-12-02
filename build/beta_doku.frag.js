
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
