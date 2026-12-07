#!/usr/bin/env python3
"""Floyd-Seite (Floyd 07.12.2026): eigenes Training im Stil der Einzelathlet:innen, passwortgeschuetzt.
Quellen: Obsidian 'INPUT Heute/Training heute.md' + 'INPUT Heute/Archiv/Training – <Datum>.md' (Plan-Zeilen aus
Trainingsplanung 25_26 / Einheitenplan, Kalenderzeit, Tagesnotizen) und 'Trainingsdoku Floyd/*.md' (## TT.MM.JJ – Titel).
Ausgabe: floyd-plain.json (lokal, nicht committen) -> encrypt_floyd.js -> floyd-data.enc.js (Passwort separat)."""
import os, re, json, glob
from datetime import date, timedelta
VAULT = os.path.join(os.path.expanduser('~'), 'mnt', 'Second Brain')
MON = {'januar':1,'jänner':1,'februar':2,'märz':3,'april':4,'mai':5,'juni':6,'juli':7,'august':8,'september':9,'oktober':10,'november':11,'dezember':12}
DOW = ['Montag','Dienstag','Mittwoch','Donnerstag','Freitag','Samstag','Sonntag']
ATH = re.compile(r'\b(oz|athletik|kraft|core|mobi|mobility|dehnen|prävention|joggen|laufen)\b', re.I)
plan = {}   # iso -> {'items':[], 'zeit':str, 'ort':str, 'sonst':[], 'notiz':str}
def read(p):
    try: return open(p, encoding='utf-8').read()
    except Exception: return ''
def parse_day(txt, fallback=None):
    m = re.search(r'^#\s*Training\s*[–-]\s*\w+\.?\s+(\d{1,2})\.\s*([A-Za-zäöüÄÖÜ]+)\s+(\d{4})', txt, re.M)
    if not m: return
    try: d = date(int(m.group(3)), MON[m.group(2).lower()], int(m.group(1)))
    except Exception: return
    e = plan.setdefault(d.isoformat(), {'items': [], 'zeit': None, 'ort': None, 'sonst': [], 'notiz': None})
    for line in txt.splitlines():
        lm = re.match(r'^\s*-\s*(Inhalt\s*\d+|Thema|Sonstiges|Trainingsort)\s*:\s*(.+)$', line)
        if lm:
            k, v = lm.group(1).lower(), lm.group(2).strip()
            if k.startswith('inhalt') and v not in e['items']: e['items'].append(v)
            elif k == 'trainingsort' and 'nicht angegeben' not in v.lower(): e['ort'] = v
            elif k in ('thema', 'sonstiges'): e['sonst'].append(('Thema: ' if k == 'thema' else '') + v)
    km = re.search(r'\*\*Kalender[^*]*\*\*\s*(.+)', txt)
    if km:
        times = re.findall(r'\d{1,2}:\d{2}\s*[–-]\s*\d{1,2}:\d{2}', km.group(1))
        if times: e['zeit'] = ' · '.join(t.replace(' ', '') for t in times)
        e['kal'] = km.group(1).strip()
    nm = re.search(r'##\s*Notizen zum heutigen Training\s*\n(.*)', txt, re.S)
    if nm and nm.group(1).strip(): e['notiz'] = nm.group(1).strip()
for p in sorted(glob.glob(os.path.join(VAULT, 'INPUT Heute', 'Archiv', 'Training – *.md'))) + [os.path.join(VAULT, 'INPUT Heute', 'Training heute.md')]:
    parse_day(read(p))
# Excel 'Trainingsplanung 25_27' (bzw. neueste 'Trainingsplanung *.xlsx'), Reiter Einheitenplan -> hat Vorrang vor den Obsidian-Planzeilen
import openpyxl, datetime as _dtm
PLAN_DIR = os.path.join(os.path.expanduser('~'), 'mnt', 'Trainingspläne')
_cands = sorted([p for p in glob.glob(os.path.join(PLAN_DIR, 'Trainingsplanung *.xlsx')) if not os.path.basename(p).startswith('~')], key=os.path.getmtime)
PLAN_FILE = _cands[-1] if _cands else None
if PLAN_FILE:
    import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import plans_einzel as _pe
    _wb = openpyxl.load_workbook(PLAN_FILE, data_only=True); _ws = _wb['Einheitenplan']; _theme = _pe._theme_colors(_wb)
    _hdr = [str(_ws.cell(1, c).value or '').strip().lower() for c in range(1, _ws.max_column + 1)]
    _ci = lambda n: _hdr.index(n) + 1 if n in _hdr else None
    c_dat, c_th, c_so, c_ort = _ci('datum'), _ci('thema'), _ci('sonstiges'), _ci('trainingsort')
    c_inh = [i + 1 for i, h in enumerate(_hdr) if h.startswith('inhalt')]
    for r in range(2, _ws.max_row + 1):
        dv = _ws.cell(r, c_dat).value
        if not isinstance(dv, _dtm.datetime) or dv.date() < date(2025, 9, 1): continue
        iso = dv.date().isoformat()
        e = plan.setdefault(iso, {'items': [], 'zeit': None, 'ort': None, 'sonst': [], 'notiz': None})
        txt = lambda c: (str(_ws.cell(r, c).value).strip() if c and _ws.cell(r, c).value not in (None, '') else None)
        e['items'] = [t for t in (txt(c) for c in c_inh) if t]
        e['cols'] = {txt(c): _pe._fill_hex(_ws.cell(r, c), _theme) for c in c_inh if txt(c)}
        e['ort'] = txt(c_ort)
        e['sonst'] = [x for x in (('Thema: ' + txt(c_th)) if txt(c_th) else None, txt(c_so)) if x]
        e['xl'] = True

# Trainingsdoku Floyd: Eintraege je Datum
doku = {}
for p in sorted(glob.glob(os.path.join(VAULT, 'Trainingsdoku Floyd', '*.md'))):
    ber = os.path.splitext(os.path.basename(p))[0]
    txt = read(p); txt = re.sub(r'^---.*?---\s*', '', txt, flags=re.S)
    parts = re.split(r'^(##\s+.+|\d{1,2}\.\d{1,2}\.\d{2,4}\s*)$', txt, flags=re.M)
    for i in range(1, len(parts), 2):
        head, body = parts[i].strip().lstrip('#').strip(), parts[i + 1].strip()
        dm = re.match(r'^(\d{1,2})\.(?:\s*[–-]\s*(\d{1,2})\.)?(\d{1,2})\.(\d{2,4})\s*(?:[–-]\s*(.*))?$', head)
        if not dm: continue
        y = int(dm.group(4)); y = y + 2000 if y < 100 else y
        try: d = date(y, int(dm.group(3)), int(dm.group(2) or dm.group(1)))
        except Exception: continue
        title = (dm.group(5) or '').strip()
        doku.setdefault(d.isoformat(), {'sessions': []})['sessions'].append({'session': None, 'bereich': ber, 'titel': title, 'notiz': (re.sub(r'\*\*', '', body) or None)})
for iso, e in plan.items():
    if e.get('notiz'):
        doku.setdefault(iso, {'sessions': []})['sessions'].append({'session': None, 'bereich': 'Training heute', 'titel': 'Notizen zum Training', 'notiz': e['notiz']})
# Plan-Wochen im App-Format
weeks = {}
for iso in sorted(set(plan) | set(doku)):
    d = date.fromisoformat(iso); y, kw, _ = d.isocalendar(); key = '%d-%d' % (y, kw)
    if key not in weeks:
        mon = d - timedelta(days=d.weekday())
        weeks[key] = {'span': '%s – %s' % (mon.strftime('%d.%m.'), (mon + timedelta(days=6)).strftime('%d.%m.%Y')), 'year': y, 'kw': kw,
                      'days': [{'dow': DOW[i], 'dom': (mon + timedelta(days=i)).strftime('%d.%m.'), 'date': (mon + timedelta(days=i)).isoformat(),
                                'sessions': [], 'notiz': None, 'sonstiges': None, 'doku': None} for i in range(7)]}
    e = plan.get(iso)
    if not e: continue
    day = weeks[key]['days'][d.weekday()]
    if e['items'] and all(re.fullmatch(r'(rest|pause|ruhetag)', x.strip(), re.I) for x in e['items']):
        e['sonst'] = e['sonst'] + ['Rest']; e['items'] = []
    if e['items']:
        cats = {}
        for it in e['items']:
            cats.setdefault('Athletik + Mentales' if ATH.search(it) else 'Physis Klettern', []).append({'ex': it, 'match': None, 'explicitTime': None, 'red': False, 'col': ((e.get('cols') or {}).get(it) or None)})
        day['sessions'] = [{'name': 'Session 1', 'time': (e['zeit'] or '').split('-')[0].split('–')[0] or '', 'ort': e['ort'], 'cats': [{'name': n, 'items': v} for n, v in cats.items()], 'notiz': None}]
    day['zeit'] = e['zeit']; day['ort'] = e['ort']
    if e['sonst']: day['notiz'] = ' · '.join(e['sonst'])
    if e.get('kal') and not e['zeit']: day['sonstiges'] = 'Kalender: ' + e['kal']
out = {'PLANS': {'a:Floyd': weeks}, 'DOKU': {'Floyd': doku}, 'SOURCE_INFO': {'a:Floyd': (os.path.basename(PLAN_FILE) + ' (Einheitenplan)' if PLAN_FILE else 'Obsidian „Training heute“') + ' · Trainingsdoku Floyd (Obsidian)'}}
json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'floyd-plain.json'), 'w'), ensure_ascii=False)
print('Planquelle:', PLAN_FILE and os.path.basename(PLAN_FILE)); print('Floyd: Plantage', sum(1 for e in plan.values() if e['items']), '· Doku-Tage', len(doku), '· Wochen', len(weeks))
