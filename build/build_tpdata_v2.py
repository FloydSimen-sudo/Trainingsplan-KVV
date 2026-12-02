#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Trainingsplan KVV — Excel -> tp-data.js  (Version 2, Neuaufbau)
Liest alle echten Quelldateien aus dem Trainingsplanung Live-Ordner und baut eine
tp-data.js im Schema, das die App (index.html) erwartet.

Kein Wert wird erfunden: fehlt eine Angabe in Excel, wird null geschrieben
und die App zeigt "-" an.
"""
import openpyxl, json, re, subprocess, sys, glob, os
from datetime import date, datetime, timedelta
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plans2027
import plans_einzel
import hours2027
DURCAT = {}
HOURS_MISSING = {}

BASE = os.path.join(os.path.expanduser("~"), "mnt", "Trainingsplanung Live") + "/"
OUT = "/sessions/rcw-0151s7tv8hxkojd4a1uavrle/mnt/Trainingsplan-KVV/tp-data.js"

def resolve_file(*candidates):
    """Nimmt den ersten existierenden Pfad; wenn ein Kandidat nicht exakt
    existiert, wird VOR dem nächsten Kandidaten erst per Glob nach einer
    OneDrive-Konfliktkopie im selben Ordner gesucht (z.B. 'Name 2.xlsx').
    Wichtig: das muss pro Kandidat passieren (nicht erst ganz am Ende),
    sonst gewinnt ein veralteter Fallback-Pfad (z.B. eine liegen gebliebene
    Kopie im alten Wurzelordner) fälschlich gegen eine Konfliktkopie im
    eigentlich richtigen, neueren Ordner (Bug bei Jakob Burtscher 28./30.08.:
    root-Datei 'Jakob Burtscher 26_27.xlsx' war ein alter Stand ohne die
    neuen Trainingsinhalte, wurde aber vor der echten Konfliktkopie in
    Einzelpläne/ gefunden)."""
    for cand in candidates:
        if os.path.exists(cand):
            return cand
        base_dir = os.path.dirname(cand)
        stem = os.path.splitext(os.path.basename(cand))[0]
        prefix = re.sub(r'\s*\d*$', '', stem).strip()
        hits = glob.glob(os.path.join(base_dir, prefix + '*.xlsx')) if os.path.isdir(base_dir) else []
        if hits:
            return hits[0]
    return candidates[0]

# ---------------------------------------------------------------- Kader ----

KADER_FILE = BASE + 'Zusatzinfos/Kaderaufstellung – Kopie.xlsx'

def norm(s):
    return re.sub(r'[^a-z0-9]', '', str(s).lower()) if s else ''

def load_kader():
    wb = openpyxl.load_workbook(KADER_FILE, data_only=True)
    ws = wb['Tabelle1']
    groups = []          # [{id, coaches, athletes:[{n,wk}]}]
    cur = None
    for r in range(4, ws.max_row + 1):
        vor = ws.cell(row=r, column=2).value
        nach = ws.cell(row=r, column=3).value
        wk27 = ws.cell(row=r, column=5).value
        grp = ws.cell(row=r, column=6).value
        trainer = ws.cell(row=r, column=7).value
        if not vor or str(vor).strip() in ('', '\xa0'):
            continue
        name = f"{str(vor).strip()} {str(nach).strip()}"
        if grp and str(grp).strip():
            gid = str(grp).strip()
            cur = {'id': gid, 'coaches': (str(trainer).strip() if trainer else ''), 'athletes': []}
            groups.append(cur)
        if cur is not None:
            cur['athletes'].append({'n': name, 'wk': str(wk27).strip() if wk27 else None})
    return groups

# --------------------------------------------------------- Übungssammlung --

def load_ex():
    wb = openpyxl.load_workbook(BASE + 'Zusatzinfos/Übungssammlung.xlsx', data_only=True)
    ws = wb['Tabelle1']
    ex = {}
    for r in range(2, ws.max_row + 1):
        name = ws.cell(row=r, column=3).value
        if not name:
            continue
        ex[str(name).strip()] = {
            'min': ws.cell(row=r, column=4).value,
            'sets': ws.cell(row=r, column=5).value,
            'vol': ws.cell(row=r, column=6).value,
            'pause': ws.cell(row=r, column=7).value,
            'how': ws.cell(row=r, column=8).value,
        }
    return ex

CATALOG = None

def build_catalog(ex):
    cat = []
    for name, v in ex.items():
        if isinstance(v.get('min'), (int, float)):
            cat.append((name, v['min']))
    return cat

def words(s):
    return [w for w in re.findall(r'[a-zäöüß]+', str(s).lower()) if len(w) >= 3]

def fuzzy_match(text, catalog, ex_full):
    """Findet den ähnlichsten Katalogeintrag (>=50% Wortüberdeckung) und
    liefert dessen komplette Übungssammlung-Zeile (min/sets/vol/pause)."""
    tw = words(text)
    if not tw:
        return None
    best, best_score = None, 0
    for name, _dauer in catalog:
        cw = words(name)
        if not cw:
            continue
        hits = sum(1 for c in cw if any(c in t or t in c for t in tw))
        score = hits / len(cw)
        if score > best_score:
            best_score, best = score, name
    if best_score >= 0.5 and best in ex_full:
        rec = ex_full[best]
        return {'name': best, 'min': rec.get('min'), 'sets': rec.get('sets'), 'vol': rec.get('vol'), 'pause': rec.get('pause')}
    return None

# Floyd (20.09.): Zeiten zu einzelnen Trainingsinhalten nur uebernehmen, wenn
# er sie SELBST explizit in die Zelle geschrieben hat (z.B. "30 min", "2h",
# "1,5 Std"). Ohne eigene Zeitangabe darf die App eine Zeit/Beschreibung aus
# der Uebungssammlung ziehen, muss sie dann aber klar als "Standard" (aus dem
# Katalog, nicht von ihm selbst) kennzeichnen -- nie stillschweigend so
# anzeigen, als haette er sie so eingetragen.
EXPLICIT_TIME_RE = re.compile(
    r'(\d+(?:[.,]\d+)?)\s*(minuten|minute|min\.?|stunden|stunde|std\.?|h)\b',
    re.IGNORECASE)

def extract_explicit_time(text):
    """Gibt die von Floyd selbst in die Zelle geschriebene Zeitangabe zurueck
    (Original-Schreibweise, z.B. "30 min" oder "2h"), oder None, wenn keine
    Zeit explizit im Text steht (dann kommt hoechstens ein Katalog-Standard-
    wert infrage, nie eine erfundene Zeit)."""
    if not text:
        return None
    m = EXPLICIT_TIME_RE.search(str(text))
    return m.group(0).strip() if m else None

# --------------------------------------------------------------- Content --
# Feste Kategorien laut Floyd (immer alle 8, unabhängig von Einzel-/Gruppenplan):
CAT_ORDER = ['Theorie', 'Aufwärmen', 'Motorik', 'Technikfokus', 'Technik/Taktik', 'Physis Klettern', 'Athletik + Mentales', 'Spezial']

# "Tage mit Training an der Wand" (Floyd, 20.09.): ein Tag zaehlt, wenn an
# diesem Tag mindestens ein echter Eintrag bei Technik/Taktik ODER Physis
# Klettern steht -- inkl. der alten Sheet-Bezeichnungen Skill/Physis Wand,
# die in den *_ROWS-Mappings weiter unten bereits auf diese beiden neuen
# Kategorien abgebildet sind (kein Extra-Mapping noetig).
WALL_CATS = ('Technik/Taktik', 'Physis Klettern')

def count_wall_days_from_weeks(weeks, season_weeks=None):
    """Zaehlt Tage (nicht Eintraege) mit mindestens einem echten Eintrag
    in WALL_CATS, aus der bereits geparsten Tages-/Sessions-Struktur
    (funktioniert gleich fuer Einzel- und Gruppenplaene)."""
    count = 0
    values = weeks.values() if isinstance(weeks, dict) else weeks
    for wk in values:
        if season_weeks is not None and (wk.get('year'), wk.get('kw')) not in season_weeks:
            continue
        for day in wk.get('days', []):
            has_wall = False
            for sess in day.get('sessions', []):
                for cat in sess.get('cats', []):
                    if cat.get('name') in WALL_CATS and cat.get('items'):
                        has_wall = True
                        break
                if has_wall:
                    break
            if has_wall:
                count += 1
    return count

# Individuelle Einheitenplanung: Zeilen-Offsets relativ zum Session-Basiswert
# (base=4 für Session 1, base=19 für Session 2) — siehe Kopfzeilen-Dump.
IND_CAT_ROWS = {
    'Theorie': [3], 'Aufwärmen': [4], 'Motorik': [5], 'Technikfokus': [6],
    'Technik/Taktik': [7, 8], 'Physis Klettern': [9, 10], 'Athletik + Mentales': [11],
    'Spezial': [13],
}
IND_NOTIZ_OFFSETS = [12, 14]

# 30.08.: Übergangs-Fallback fürs alte Einzel-Sheet "Einheitenplanung" (ohne
# "26_27"). Floyd befüllt manche Wochen (z.B. KW36) noch dort statt im neuen
# Sheet — für Tage, die im neuen Sheet komplett leer sind, wird der Inhalt
# automatisch aus dem alten Sheet nachgezogen (1 Session statt 2, gleiche
# 8 Kategorien, Skill->Technik/Taktik, Physis Wand->Physis Klettern,
# Physis Boden->Athletik + Mentales, Besprechung->Theorie — Mapping wie beim
# Statistik-Saison-Parser für Gruppen bereits etabliert).
OLD_IND_CAT_ROWS = {
    'Theorie': [6], 'Aufwärmen': [7, 8], 'Motorik': [], 'Technikfokus': [9],
    'Technik/Taktik': [10, 11, 12], 'Physis Klettern': [13, 14, 15],
    'Athletik + Mentales': [16, 17, 18, 19, 20], 'Spezial': [21, 22, 23],
}
OLD_IND_NOTIZ_ROWS = [27]
OLD_IND_ORT_ROW = 5

def build_old_individual_index(wb):
    if 'Einheitenplanung' not in wb.sheetnames:
        return None
    ws = wb['Einheitenplanung']
    date_col = {}
    for col in range(2, ws.max_column + 1):
        dt = ws.cell(row=3, column=col).value
        if dt:
            date_col[dt.date()] = col
    return (ws, date_col)

def old_individual_day_session(old_idx, dt, catalog, ex, cats_counter):
    if not old_idx or not dt or dt not in old_idx[1]:
        return None
    ws_old, date_col = old_idx
    col = date_col[dt]
    ort_cell_old = ws_old.cell(row=OLD_IND_ORT_ROW, column=col)
    ort = ort_cell_old.value
    ort_red = is_red_font(ort_cell_old)
    cats = []
    any_item = False
    for cat_name in CAT_ORDER:
        items = []
        for r in OLD_IND_CAT_ROWS[cat_name]:
            cell = ws_old.cell(row=r, column=col)
            val = cell.value
            if val:
                m = fuzzy_match(str(val), catalog, ex) if cat_name != 'Technikfokus' else None
                items.append({'ex': str(val), 'match': m, 'explicitTime': extract_explicit_time(val), 'red': is_red_font(cell)})
                any_item = True
                cats_counter[cat_name] = cats_counter.get(cat_name, 0) + 1
        cats.append({'name': cat_name, 'items': items})
    notiz_cells_old = [ws_old.cell(row=r, column=col) for r in OLD_IND_NOTIZ_ROWS if ws_old.cell(row=r, column=col).value]
    notiz_parts = [str(c.value).strip() for c in notiz_cells_old]
    notiz = ' / '.join(notiz_parts) if notiz_parts else None
    notiz_red = any(is_red_font(c) for c in notiz_cells_old)
    if not (ort or any_item or notiz):
        return None
    return {'name': 'Session 1', 'time': '', 'ort': ort, 'ortRed': ort_red, 'cats': cats, 'notiz': notiz, 'notizRed': notiz_red}

# Gruppen-Einheitenplanung: absolute Zeilen (siehe Kopfzeilen-Dump U9).
# Korrektur 27.08.: "Physis Wand" (14,15) und "Physis Boden" (16,17) sind laut
# Floyd getrennte Kategorien (Physis Wand -> Physis Klettern, Physis Boden ->
# Athletik + Mentales) — vorher fälschlich beide in Physis Klettern zusammengefasst,
# wodurch Athletik + Mentales bei Gruppen immer leer war. Motorik gibt es in der
# Gruppenplanung nicht -> immer "-".
# Dieses Raster gilt für das ALTE "Einheitenplanung"-Sheet (Saison 25/26).
GRP_CAT_ROWS_OLD = {
    'Theorie': [8], 'Aufwärmen': [9, 10], 'Motorik': [], 'Technikfokus': [11],
    'Technik/Taktik': [12, 13], 'Physis Klettern': [14, 15], 'Athletik + Mentales': [16, 17],
    'Spezial': [18, 19],
}
GRP_NOTIZ_ROWS_OLD = [21, 22]
GRP_HEADER_ROWS_OLD = {'trainer': 5, 'zeit': 6, 'ort': 7}

# 28.08.: Floyd hat "Einheitenplanung 26_27" für Gruppen neu strukturiert -
# Uhrzeit/Trainer-Zeilen ergänzt und das Kategorienraster an die Einzelpläne
# angeglichen (jetzt inkl. echter Motorik-Zeile, Athletik nur noch 1 Zeile).
# Dadurch verschieben sich ALLE Zeilennummern gegenüber dem alten Sheet.
GRP_CAT_ROWS_NEW = {
    'Theorie': [9], 'Aufwärmen': [10], 'Motorik': [11], 'Technikfokus': [12],
    'Technik/Taktik': [13, 14], 'Physis Klettern': [15, 16], 'Athletik + Mentales': [17],
    'Spezial': [19],
}
GRP_NOTIZ_ROWS_NEW = [18, 20]
GRP_HEADER_ROWS_NEW = {'trainer': 7, 'zeit': 6, 'ort': 8}

# Rückwärtskompatible Aliase (Default = altes Raster, falls irgendwo ohne
# Schema-Auswahl referenziert).
GRP_CAT_ROWS = GRP_CAT_ROWS_OLD
GRP_NOTIZ_ROWS = GRP_NOTIZ_ROWS_OLD

# ------------------------------------------- Saison-Statistik (25/26 + 26/27) -
# Eigene Sheets ("Einheitenplanung" ohne 26_27-Zusatz) mit eigenem Zeilenraster
# (Skill/Physis Wand/Physis Boden statt Technikfokus/Technik-Taktik/Physis Klettern
# etc.) — das ist die abgeschlossene Saison 25/26, getrennt vom laufenden Live-Plan.
# Die Statistik kann zwischen Saison 25/26 (abgeschlossen) und 26/27 (laufend/
# kommend) umgeschaltet werden — Woche/Jahr/Benchmarks bleiben davon unberührt
# und zeigen weiterhin fortlaufend den Live-Stand ohne Saison-Umbruch.
SEASON_LABEL = '25/26'
SEASONS = ['25/26', '26/27']
SEASON_WEEKS = set([(2025, k) for k in range(38, 53)] + [(2026, k) for k in range(1, 38)])
SEASON_WEEKS_2627 = set([(2026, k) for k in range(38, 53)] + [(2027, k) for k in range(1, 38)])

IND_SEASON_CAT_ROWS = {
    'Theorie': [6], 'Aufwärmen': [7, 8], 'Motorik': [], 'Technikfokus': [9],
    'Technik/Taktik': [10, 11, 12], 'Physis Klettern': [13, 14, 15],
    'Athletik + Mentales': [16, 17, 18, 19, 20], 'Spezial': [21, 22, 23],
}
GRP_SEASON_CAT_ROWS = GRP_CAT_ROWS_OLD  # Saison 25/26 liest das alte Sheet/Raster

# Gruppen tracken keine echte Trainingsdauer (kein Dauer-Feld in der Gruppenplanung).
# Floyds Vorgabe: für die Statistik pauschal 2,75h pro echtem Trainingstag annehmen.
# Ein Trainingstag = mindestens eine der Kategorie-Zeilen unterhalb "Trainingsort"
# hat an dem Tag einen Eintrag (Notizen zählen nicht). Klar als Schätzung ausgewiesen,
# nicht als gemessene Dauer.
GROUP_EST_HOURS_PER_DAY = 2.75

# ------------------------------------------------------- Einheitenplanung --

def _next_iso_week(year, kw):
    """(year,kw) der unmittelbar folgenden ISO-Kalenderwoche - korrekt auch über
    Jahresgrenzen mit 52 vs. 53 Wochen hinweg (date.fromisocalendar statt naivem +1)."""
    d = date.fromisocalendar(year, kw, 1) + timedelta(days=7)
    c = d.isocalendar()
    return c[0], c[1]

def iso(d):
    if not d:
        return None
    c = d.isocalendar()
    return (c[0], c[1])

def norm_name(s):
    return re.sub(r'\s+', ' ', str(s or '').strip()).lower()

# Wortzahlen fuer die Dauer-Erkennung ("zwei einhalb", "zweieinhalb" -> 2.5).
# Athlet:innen (teils Kinder) tragen die Trainingsdauer manchmal in Worten statt
# in Zahlen ein -- das wird hier sinngemaess verstanden, nie erfunden: schlaegt
# die Erkennung fehl, bleibt der Wert None (Excel-Grundsatz "-" statt Erfindung).
DAUER_WORDNUM = {
    'ein': 1, 'eine': 1, 'eins': 1, 'zwei': 2, 'drei': 3, 'vier': 4, 'fuenf': 5, 'fünf': 5,
    'sechs': 6, 'sieben': 7, 'acht': 8, 'neun': 9, 'zehn': 10,
}

def parse_num(v):
    # Dezimalzahlen z.T. als String mit Komma (deutsches Format) und/oder mit
    # angehaengter Einheit ("3h", "2 Std", "1,5h "). Einheit wird vor dem
    # Parsen abgeschnitten -- kein Wert wird dadurch erfunden, nur die vom
    # Menschen ohnehin gemeinte Zahl robuster erkannt.
    if v is None or v == '':
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r'(?i)\s*(h|std\.?|stunden?)\s*$', '', str(v).strip()).strip()
    try:
        return float(s.replace(',', '.'))
    except (ValueError, TypeError):
        return None

def parse_dauer(v):
    """Wie parse_num, aber versteht zusaetzlich in Worten geschriebene halbe
    Stunden ("zweieinhalb", "zwei einhalb", "2 einhalb" -> 2.5; "anderthalb"/
    "eineinhalb" -> 1.5). Wird NUR fuer Trainingsdauer-Felder verwendet, nicht
    fuer Skalenwerte (Motivation/Erschoepfung), wo Zahlen erwartet werden."""
    th = _time_to_h(v) if '_time_to_h' in globals() else None
    if th is not None:
        return round(th, 2)
    n = parse_num(v)
    if n is not None:
        return n
    if v is None:
        return None
    s = str(v).strip().lower()
    mm = re.match(r'^(\d{1,2}):(\d{2})(?::\d{2})?$', s)
    if mm:
        return round(int(mm.group(1)) + int(mm.group(2)) / 60.0, 2)
    if not s:
        return None
    if s in ('anderthalb', 'eineinhalb'):
        return 1.5
    m = re.match(r'^([a-zäöü]+?)einhalb$', s)
    if m and m.group(1) in DAUER_WORDNUM:
        return DAUER_WORDNUM[m.group(1)] + 0.5
    m = re.match(r'^(\d+(?:[.,]\d+)?|[a-zäöü]+)\s*(?:und\s*)?einhalb$', s)
    if m:
        tok = m.group(1)
        if re.match(r'^\d', tok):
            try:
                return float(tok.replace(',', '.')) + 0.5
            except ValueError:
                pass
        elif tok in DAUER_WORDNUM:
            return DAUER_WORDNUM[tok] + 0.5
    m = re.match(r'^(halbe stunde|eine halbe stunde)$', s)
    if m:
        return 0.5
    m = re.match(r'^([a-zäöü]+)$', s)
    if m and m.group(1) in DAUER_WORDNUM:
        return float(DAUER_WORDNUM[m.group(1)])
    return None

# Bekannte Tippfehler in der Forms-Namenseingabe -> echter Kadername
# (Schluessel = norm_name des Tippfehlers). Nur eindeutige Faelle eintragen.
DOKU_NAME_ALIASES = {
    norm_name('Pablo Caamana-Pfister'): 'Pablo Caamano-Pfister',
    norm_name('Pablo Caamana Pfister'): 'Pablo Caamano-Pfister',
    norm_name('Pablo Caamano Pfister'): 'Pablo Caamano-Pfister',
    norm_name('Pablo Caamana-Pfister'.replace('-', ' ')): 'Pablo Caamano-Pfister',
}

ROUTEN_FILE = 'Jahresplanung 2027/Routen-Datenbank.xlsx'

def _route_key(grad):
    """Sortierwert fuer Grade (fb./franz.): '7a+' -> 7*10+0+1; '2+' -> 21; unbekannt -> -1."""
    g = re.sub(r'^(fb\.?|fb)\s*', '', str(grad or '').strip().lower())
    g = g.replace(' ', '')
    m = re.fullmatch(r'(\d{1,2})([abc])?(\+)?', g)
    if not m:
        return -1, g
    return int(m.group(1)) * 10 + ({'a': 0, 'b': 3, 'c': 6}.get(m.group(2) or '', 0)) + (1 if m.group(3) else 0), g

def load_routen(base, valid_names):
    """Routen-Datenbank (Microsoft-Forms-Antworten) -> Liste; Athlet = 'Ich trage fuer jemand Anderen ein' sonst 'Dein Name'."""
    import shutil, tempfile, time
    src = base + ROUTEN_FILE
    if not os.path.exists(src):
        print('Routen-Datenbank: Datei nicht gefunden', src)
        return [], []
    tmp = os.path.join(tempfile.gettempdir(), 'routen_db_copy.xlsx')
    wb = None
    for _ in range(6):
        try:
            shutil.copyfile(src, tmp)
            wb = openpyxl.load_workbook(tmp, data_only=True)
            break
        except Exception:
            time.sleep(4)
    if wb is None:
        print('Routen-Datenbank: Datei nicht lesbar (gesperrt?) - Routen leer')
        return None, []
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return [], []
    head = [str(h or '').strip() for h in rows[0]]
    def col(*keys):
        for i, h in enumerate(head):
            if any(h.lower().startswith(k.lower()) for k in keys):
                return i
        return None
    c = {'id': col('Id'), 'own': col('Dein Name'), 'other': col('Ich trage'), 'style': col('Style'),
         'name': col('Name der Route'), 'grad': col('Grad'), 'date': col('Datum'), 'kvoe': col('Für die KVÖ', 'Fuer die KVOE'),
         'ort': col('Ort')}
    norm = {re.sub(r'\s+', ' ', n).strip().lower(): n for n in valid_names}
    out, unmatched = [], []
    for r in rows[1:]:
        def g(k):
            i = c.get(k)
            return r[i] if i is not None and i < len(r) else None
        name_route = str(g('name') or '').strip()
        if not name_route and not g('grad'):
            continue
        who = str(g('other') or '').strip() or str(g('own') or '').strip()
        key = re.sub(r'\s+', ' ', who).strip().lower()
        ath = norm.get(key)
        if ath is None:
            unmatched.append(who or '(leer)')
        sk, gnorm = _route_key(g('grad'))
        d = g('date')
        style = str(g('style') or '').strip()
        out.append({
            'ath': ath, 'who': who, 'style': style, 'disc': 'Lead' if style.lower().startswith('lead') else 'Boulder',
            'name': name_route, 'grad': (str(g('grad') or '').strip()), 'gn': gnorm, 'sk': sk,
            'date': d.strftime('%d.%m.%Y') if hasattr(d, 'strftime') else str(d or ''),
            'iso': d.strftime('%Y-%m-%d') if hasattr(d, 'strftime') else '',
            'kvoe': str(g('kvoe') or '').strip().lower() == 'ja',
            'ort': str(g('ort') or '').strip(),
        })
    return out, sorted(set(unmatched))


def load_forms_doku(path, valid_names):
    """Liest die Microsoft-Forms-Antworten-Excel 'Trainingsdoku KVV.xlsx'.
    Eine Zeile = eine Selbstauskunft (Athlet:in + Datum + Session). Namen
    werden auf die echte Kaderliste normalisiert (Groß/Kleinschreibung,
    doppelte Leerzeichen) gematcht; nicht zuordenbare Namen werden NICHT
    verworfen, sondern unter 'unmatched' zurückgegeben (kein Erfinden,
    aber auch kein stillschweigendes Verlieren von Daten)."""
    name_lookup = {norm_name(n): n for n in valid_names}
    by_name = {}
    unmatched = []
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception:
        return {}, ['<Datei nicht lesbar: ' + path + '>']
    ws = wb[wb.sheetnames[0]]
    headers = [ws.cell(row=1, column=c).value for c in range(1, ws.max_column + 1)]
    def col_idx(*needles):
        for i, h in enumerate(headers, start=1):
            if h and all(n.lower() in str(h).lower() for n in needles):
                return i
        return None
    c_name = col_idx('dein name')
    c_datum = col_idx('datum')
    c_sess = col_idx('session heute') or col_idx('trainingseinheit an diesem tag')
    c_dauer = col_idx('dauer der session')
    c_mot = col_idx('motivation')
    c_eb = col_idx('erschöpfung beginn')
    c_ee = col_idx('erschöpfung ende') or col_idx('intensität')  # Forms-Spalte 'Intensität (RPE)' ersetzt 'Erschöpfung Ende' (Okt 2026)
    c_fit = col_idx('fitness nach gefühl')
    c_um = col_idx('umgesetzt')
    c_notiz = col_idx('notizen')
    if not (c_name and c_datum):
        return {}, ['<Erwartete Spalten nicht gefunden in ' + path + '>']
    for row in ws.iter_rows(min_row=2, values_only=True):
        raw_name = row[c_name - 1] if c_name else None
        dt = row[c_datum - 1] if c_datum else None
        if not raw_name or not dt:
            continue
        key = norm_name(raw_name)
        real_name = name_lookup.get(key) or name_lookup.get(norm_name(DOKU_NAME_ALIASES.get(key, '')))
        if not real_name:
            if str(raw_name).strip() not in unmatched:
                unmatched.append(str(raw_name).strip())
            continue
        dt_date = dt.date() if hasattr(dt, 'date') else dt
        sess_raw = row[c_sess - 1] if c_sess else None
        session = 1 if (sess_raw and '1' in str(sess_raw)) else (2 if (sess_raw and '2' in str(sess_raw)) else None)
        um_raw = row[c_um - 1] if c_um else None
        umsetzung = True if (um_raw and str(um_raw).strip().lower() == 'ja') else (False if (um_raw and str(um_raw).strip().lower() == 'nein') else None)
        # Option "Ungeplantes selbststaendiges Training" zaehlt nicht in die Abgabequote
        ungeplant = bool(um_raw and str(um_raw).strip().lower().startswith('ungeplant'))
        rec = {
            'date': dt_date.isoformat(), 'session': session, 'ungeplant': ungeplant,
            'dur': parse_dauer(row[c_dauer - 1]) if c_dauer else None,
            'mot': row[c_mot - 1] if c_mot else None,
            'eb': row[c_eb - 1] if c_eb else None,
            'ee': row[c_ee - 1] if c_ee else None,
            'fitness': row[c_fit - 1] if c_fit else None,
            'umsetzung': umsetzung,
            'notiz': row[c_notiz - 1] if c_notiz else None,
        }
        by_name.setdefault(real_name, []).append(rec)
    return by_name, unmatched

def build_load_weeks(plans, season_stats, doku):
    """Load-Verlauf (Floyd 02.12.2026): NUR dokumentierte Werte (Load-Zelle bzw. dokumentierte Intensitaet x
    dokumentierte Dauer), nie geplante/geschaetzte. Quellen: alte Einheitenplanung 25/26 (Wochenwerte),
    Einheitenplanung 26_27-Doku-Zeilen und Forms-Trainingsdoku (Tageswerte). -> {Name: [[jahr, kw, load|None, dokuTage]]}"""
    out = {}
    names = set(k[2:] for k in plans if k.startswith('a:')) | set(doku.keys())
    for n in names:
        wk = {}
        old = ((season_stats.get('25/26') or {}).get('a:' + n) or {}).get('weeks') or []
        for w in old:
            if w.get('days') or (w.get('load') or 0) > 0:
                ld = w['load'] if (w.get('load') or 0) > 0 else None
                wk[(w['year'], w['kw'])] = [ld, w.get('days') or 0]
        byday = {}
        for wv in (plans.get('a:' + n) or {}).values():
            for d in wv.get('days', []):
                dk = d.get('doku')
                if d.get('date') and dk:
                    byday[d['date']] = dk.get('load')
        for dt, r in (doku.get(n) or {}).items():
            if dt not in byday or byday[dt] is None:
                byday[dt] = r.get('load')
        new = {}
        for dt, ld in byday.items():
            try:
                y, k, _ = date.fromisoformat(dt).isocalendar()
            except Exception:
                continue
            e = new.setdefault((y, k), [None, 0])
            e[1] += 1
            if isinstance(ld, (int, float)):
                e[0] = round((e[0] or 0) + ld, 1)
        wk.update(new)
        if wk:
            out[n] = [[y, k, v[0], v[1]] for (y, k), v in sorted(wk.items())]
    return out


def build_doku_by_day(forms_by_athlete):
    """Doku-Tab (Floyd 02.12.2026): {Name: {Datum: {mot,eb,ee,fitness,dur,load,umsetzung,ungeplant,notiz,sessions}}}
    direkt aus 'Trainingsdoku KVV.xlsx' -- komplette Saison ab dem ersten Eintrag."""
    out = {}
    for name, recs in (forms_by_athlete or {}).items():
        days = {}
        for r in recs:
            if r.get('date'):
                days.setdefault(r['date'], []).append(r)
        dd = {}
        for dt, rs in days.items():
            def avg(k):
                v = [x[k] for x in rs if isinstance(x.get(k), (int, float))]
                return round(sum(v) / len(v), 1) if v else None
            durs = [x['dur'] for x in rs if isinstance(x.get('dur'), (int, float))]
            loadable = [x for x in rs if isinstance(x.get('ee'), (int, float)) and isinstance(x.get('dur'), (int, float))]
            ums = [x['umsetzung'] for x in rs if x.get('umsetzung') is not None]
            sess = []
            for x in sorted(rs, key=lambda x: x.get('session') or 0):
                sess.append({'session': x.get('session'), 'mot': x.get('mot'), 'eb': x.get('eb'), 'ee': x.get('ee'),
                             'fitness': x.get('fitness'), 'dur': x.get('dur'), 'umsetzung': x.get('umsetzung'),
                             'ungeplant': bool(x.get('ungeplant')),
                             'notiz': (str(x['notiz']).strip() if x.get('notiz') else None),
                             'load': round(x['ee'] * x['dur'], 1) if (isinstance(x.get('ee'), (int, float)) and isinstance(x.get('dur'), (int, float))) else None})
            dd[dt] = {'mot': avg('mot'), 'eb': avg('eb'), 'ee': avg('ee'), 'fitness': avg('fitness'),
                      'dur': round(sum(durs), 2) if durs else None,
                      'load': round(sum(x['ee'] * x['dur'] for x in loadable), 1) if loadable else None,
                      'umsetzung': (False if False in ums else (True if ums else None)),
                      'ungeplant': all(x.get('ungeplant') for x in rs),
                      'sessions': sess}
        out[name] = dd
    return out


def aggregate_doku_records(records):
    """Aus einer flachen Liste von Doku-Records (Forms und/oder Excel-Tage,
    jeweils mit optionalem dur=Trainingsdauer in h) die Kennzahlen fürs
    Statistik-Tab berechnen. Nichts wird erfunden: fehlende Werte fließen
    nicht in den jeweiligen Durchschnitt ein."""
    if not records:
        return None
    dur_recs = [r for r in records if r.get('dur') is not None]
    hrs = sum(r['dur'] for r in dur_recs)
    load_recs = [r for r in records if r.get('ee') is not None and r.get('dur') is not None]
    load_sum = sum(r['ee'] * r['dur'] for r in load_recs)
    dates_with_doku = set(r['date'] for r in records if r.get('date'))
    mot_vals = [r['mot'] for r in records if r.get('mot') is not None]
    eb_vals = [r['eb'] for r in records if r.get('eb') is not None]
    fit_vals = [r['fitness'] for r in records if r.get('fitness') is not None]
    um_yes = sum(1 for r in records if r.get('umsetzung') is True)
    um_no = sum(1 for r in records if r.get('umsetzung') is False)
    return {
        'hrsSaison': round(hrs, 2) if dur_recs else None,
        'dokuDays': len(dates_with_doku),
        'loadSaison': round(load_sum, 1) if load_recs else None,
        'avgLoad': round(load_sum / len(load_recs), 2) if load_recs else None,
        'avgMotivation': round(sum(mot_vals) / len(mot_vals), 2) if mot_vals else None,
        'avgErschoepfungBeginn': round(sum(eb_vals) / len(eb_vals), 2) if eb_vals else None,
        'avgFitness': round(sum(fit_vals) / len(fit_vals), 2) if fit_vals else None,
        'pctUmsetzung': round(100 * um_yes / (um_yes + um_no), 1) if (um_yes + um_no) > 0 else None,
    }

def aggregate_group_doku_season(athlete_names, forms_by_athlete):
    """Gruppen-Statistik (Saison) aus den rohen Forms-Records aller Athlet:innen
    einer Gruppe. Trainingsdauer/Load bleiben None, solange die Forms keine
    Trainingsdauer erfassen (kein Erfinden) - das gilt aktuell für alle Gruppen,
    da es für U15 I/II auch keine Einzelplan-Excel mit Dauer-Zellen gibt."""
    recs = []
    for n in athlete_names:
        recs.extend(forms_by_athlete.get(n, []))
    if not recs:
        return None
    dur_recs = [r for r in recs if r.get('dur') is not None]
    load_recs = [r for r in recs if r.get('ee') is not None and r.get('dur') is not None]
    mot_vals = [r['mot'] for r in recs if r.get('mot') is not None]
    return {
        'avgMotivation': round(sum(mot_vals) / len(mot_vals), 2) if mot_vals else None,
        'avgTrainingsdauer': round(sum(r['dur'] for r in dur_recs) / len(dur_recs), 2) if dur_recs else None,
        'avgLoad': round(sum(r['ee'] * r['dur'] for r in load_recs) / len(load_recs), 2) if load_recs else None,
        'nAthletesWithDoku': len(set(n for n in athlete_names if forms_by_athlete.get(n))),
    }

DOKU_QUOTE_START = '2026-09-04'  # Abgabequote zaehlt erst ab diesem Datum (Floyd, 30.09.2026)

def count_wall_days_in_range(weeks, start_iso, end_iso):
    """Wie count_wall_days_from_weeks, aber nur Tage mit start_iso <= date <= end_iso
    (ISO-Strings). Zukuenftige, bereits geplante Tage zaehlen so nicht mit."""
    count = 0
    values = weeks.values() if isinstance(weeks, dict) else weeks
    for wk in values:
        for day in wk.get('days', []):
            d = day.get('date')
            if not d or d < start_iso or d > end_iso:
                continue
            if any(cat.get('name') in WALL_CATS and cat.get('items')
                   for sess in day.get('sessions', []) for cat in sess.get('cats', [])):
                count += 1
    return count

def count_planned_days_in_range(weeks, start_iso, end_iso):
    """Alle geplanten Trainingstage (irgendeine Kategorie mit Inhalt, auch Athletik/Spezial),
    nicht nur Tage an der Wand. Basis der Doku-Abgabequote ab SPOGY-Niveau (Floyd, 02.11.2026)."""
    count = 0
    values = weeks.values() if isinstance(weeks, dict) else weeks
    for wk in values:
        for day in wk.get('days', []):
            d = day.get('date')
            if not d or d < start_iso or d > end_iso:
                continue
            if any(cat.get('items') for sess in day.get('sessions', []) for cat in sess.get('cats', [])):
                count += 1
    return count

def aggregate_group_athlete_doku(athlete_names, forms_by_athlete, wall_days, start_iso=None, end_iso=None):
    """Pro Athlet:in einer Gruppe: Anzahl Tage mit abgegebener Trainingsdoku
    (distinkte Datumswerte aus den Forms-Records) im Verhaeltnis zu den
    Tagen mit Training an der Wand der Gruppe (wallDays), als Prozent.
    Optional nur Doku-Datumswerte im Zeitraum start_iso..end_iso.
    Kein Erfinden: ohne wallDays bleibt pct None statt 0/100 zu erfinden.
    Athlet:innen ohne jede Doku erscheinen mit dokuDays=0, nicht weggelassen."""
    rows = []
    for n in athlete_names:
        recs = forms_by_athlete.get(n, [])
        dates = set(r['date'] for r in recs if r.get('date') and not r.get('ungeplant')
                    and (start_iso is None or r['date'] >= start_iso)
                    and (end_iso is None or r['date'] <= end_iso))
        doku_days = len(dates)
        pct = round(100 * doku_days / wall_days, 1) if wall_days else None
        rows.append({'name': n, 'dokuDays': doku_days, 'pct': pct})
    rows.sort(key=lambda r: (r['pct'] if r['pct'] is not None else -1))
    return rows

def aggregate_group_doku_weeks(athlete_names, forms_by_athlete):
    """Wie aggregate_group_doku_season, aber pro (year,kw) Woche gebucketed -
    für 'Woche Kompakt' bei Gruppenplänen. Liefert {(year,kw): {...}}."""
    by_week = {}
    for n in athlete_names:
        for r in forms_by_athlete.get(n, []):
            dt = r.get('date')
            if not dt:
                continue
            try:
                yk = iso(date.fromisoformat(dt))
            except Exception:
                continue
            if not yk:
                continue
            by_week.setdefault(yk, []).append(r)
    out = {}
    for yk, recs in by_week.items():
        dur_recs = [r for r in recs if r.get('dur') is not None]
        load_recs = [r for r in recs if r.get('ee') is not None and r.get('dur') is not None]
        mot_vals = [r['mot'] for r in recs if r.get('mot') is not None]
        out[yk] = {
            'avgMotivation': round(sum(mot_vals) / len(mot_vals), 2) if mot_vals else None,
            'avgTrainingsdauer': round(sum(r['dur'] for r in dur_recs) / len(dur_recs), 2) if dur_recs else None,
            'avgLoad': round(sum(r['ee'] * r['dur'] for r in load_recs) / len(load_recs), 2) if load_recs else None,
        }
    return out

# ---- Geplante / effektive Trainingszeit (Floyd, 15.10.2026) -------------------
# Prioritaet: dokumentierte Dauer > eingetragene Zeit (Zeit-Zelle/Kalender) >
# Summe der Inhaltsdauern (explizite Zeit in der Zelle, sonst Katalog-Durchschnitt).
import datetime as _dt

def _time_to_h(v):
    if isinstance(v, _dt.datetime):
        return v.hour + v.minute / 60.0
    if isinstance(v, _dt.time):
        return v.hour + v.minute / 60.0
    if isinstance(v, _dt.timedelta):
        return v.total_seconds() / 3600.0
    return None

_ZEIT_RANGE_RE = re.compile(r'(\d{1,2})[:.](\d{2})(?::\d{2})?\s*[-–]\s*(\d{1,2})[:.](\d{2})(?::\d{2})?')
_ZEIT_H_RE = re.compile(r'^\s*(\d+(?:[.,]\d+)?)(?:\s*[-–]\s*(\d+(?:[.,]\d+)?))?\s*(?:h|std\.?|stunden?)\s*$', re.I)

def parse_zeit_hours(z):
    """'16:30-19:00' -> 2.5, '2-3h' -> 2.5, '3h' -> 3.0; sonst None."""
    if not z:
        return None
    z = str(z)
    m = _ZEIT_RANGE_RE.search(z)
    if m:
        a = int(m.group(1)) + int(m.group(2)) / 60.0
        b = int(m.group(3)) + int(m.group(4)) / 60.0
        if b <= a:
            return None
        return round(b - a, 2)
    m = _ZEIT_H_RE.match(z)
    if m:
        lo = float(m.group(1).replace(',', '.'))
        hi = float(m.group(2).replace(',', '.')) if m.group(2) else lo
        return round((lo + hi) / 2, 2)
    return None

def _item_minutes(it):
    et = it.get('explicitTime')
    if et:
        m = EXPLICIT_TIME_RE.search(str(et))
        if m:
            n = float(m.group(1).replace(',', '.'))
            unit = m.group(2).lower()
            return n * 60 if unit.startswith(('h', 'std', 'stunde')) else n
    mt = it.get('match')
    if mt and mt.get('min') is not None:
        n = parse_num(mt.get('min'))
        if n:
            return n
    return 0.0

def planned_hours(day):
    """Geplante Stunden eines Tages. Rueckgabe (stunden, quelle) oder (0, None).
    quelle: 'zeit' (eingetragene Zeit) | 'inhalt' (Summe Inhaltsdauern)."""
    cand = [day.get('zeit')] + [s.get('time') for s in day.get('sessions', [])]
    zs = [parse_zeit_hours(c) for c in cand if c]
    zs = [x for x in zs if x]
    if zs:
        # day.zeit und session.time beschreiben dieselbe Einheit -> nicht doppelt zaehlen
        sess_t = [parse_zeit_hours(s.get('time')) for s in day.get('sessions', []) if s.get('time')]
        sess_t = [x for x in sess_t if x]
        return (round(sum(sess_t), 2) if sess_t else zs[0]), 'zeit'
    mins = sum(_item_minutes(it) for s in day.get('sessions', []) for c in s.get('cats', []) for it in c.get('items', []))
    if mins > 0:
        return round(mins / 60.0, 2), 'inhalt'
    return 0.0, None

def parse_individual(path, athlete_name, catalog, ex, cats_counter, forms_records=None):
    wb = openpyxl.load_workbook(path, data_only=True)
    sheetname = None
    for cand in ['Einheitenplanung 26_27']:
        if cand in wb.sheetnames:
            sheetname = cand
            break
    if not sheetname:
        return {}, None
    ws = wb[sheetname]
    maxc = ws.max_column
    row_labels = {r: ws.cell(row=r, column=1).value for r in range(1, 41)}
    weeks = {}   # (year,kw) -> {days:[...], span, source}
    week_stats = {}  # (year,kw) -> accumulate load/hrs/rpe/eb/mot/fit/umsetzung/days/planDays
    old_idx = build_old_individual_index(wb)
    forms_by_date = {}
    for r in (forms_records or []):
        forms_by_date.setdefault(r['date'], []).append(r)
    all_doku_records = []

    c = 2
    while c <= maxc:
        kw_val = ws.cell(row=1, column=c).value
        if not isinstance(kw_val, (int, float)):
            c += 1
            continue
        block_dates = []
        for i in range(7):
            dt = ws.cell(row=3, column=c + i).value
            block_dates.append(dt.date() if dt else None)
        first_dt = next((d for d in block_dates if d), None)
        if not first_dt:
            c += 7
            continue
        yk = iso(first_dt)
        days = []
        for i in range(7):
            col = c + i
            dow = ws.cell(row=2, column=col).value
            dt = block_dates[i]
            sessions = []
            sonst_parts = []
            for sess_num, base in [(1, 4), (2, 19)]:
                _sv = ws.cell(row=base + 1, column=col).value
                if _sv not in (None, ''):
                    _st = str(_sv).strip()
                    if _st and _st not in sonst_parts: sonst_parts.append(_st)
                ort_cell = ws.cell(row=base + 2, column=col)
                ort = ort_cell.value
                ort_red = is_red_font(ort_cell)
                cats = []
                any_item = False
                for cat_name in CAT_ORDER:
                    items = []
                    for off in IND_CAT_ROWS[cat_name]:
                        cell = ws.cell(row=base + off, column=col)
                        val = cell.value
                        if val:
                            m = fuzzy_match(str(val), catalog, ex) if cat_name != 'Technikfokus' else None
                            items.append({'ex': str(val), 'match': m, 'explicitTime': extract_explicit_time(val), 'red': is_red_font(cell)})
                            any_item = True
                            cats_counter[cat_name] = cats_counter.get(cat_name, 0) + 1
                    cats.append({'name': cat_name, 'items': items})
                notiz_cells = [ws.cell(row=base + off, column=col) for off in IND_NOTIZ_OFFSETS if ws.cell(row=base + off, column=col).value]
                notiz_parts = [str(c.value).strip() for c in notiz_cells]
                notiz = ' / '.join(notiz_parts) if notiz_parts else None
                notiz_red = any(is_red_font(c) for c in notiz_cells)
                if ort or any_item or notiz:
                    sessions.append({'name': f'Session {sess_num}', 'time': '', 'ort': ort, 'ortRed': ort_red, 'cats': cats, 'notiz': notiz, 'notizRed': notiz_red})
            if not sessions:
                fallback = old_individual_day_session(old_idx, dt, catalog, ex, cats_counter)
                if fallback:
                    sessions.append(fallback)
            mot_x = ws.cell(row=35, column=col).value
            eb_x = ws.cell(row=36, column=col).value
            ee_x = ws.cell(row=37, column=col).value
            d1 = ws.cell(row=38, column=col).value
            d2 = ws.cell(row=39, column=col).value
            um_x = ws.cell(row=40, column=col).value
            um_x_bool = True if (um_x and str(um_x).strip().lower() == 'ja') else (False if (um_x and str(um_x).strip().lower() == 'nein') else None)
            # parse_dauer statt strengem isinstance-Check: versteht auch Komma-
            # Dezimalzahlen, "3h"/"2 Std" und in Worten geschriebene Dauern
            # ("zwei einhalb" -> 2.5) -- sonst wurden solche Eintraege in den
            # eigenen Dauer-S1/S2-Zellen der Einzelplan-Excel stillschweigend
            # als "keine Angabe" behandelt.
            d1n = parse_dauer(d1)
            d2n = parse_dauer(d2)
            date_str = dt.isoformat() if dt else None
            day_forms = forms_by_date.get(date_str, []) if date_str else []

            day_records = []  # merged Doku-Records fuer diesen Tag (Forms bevorzugt, sonst Excel)
            if day_forms:
                for fr in day_forms:
                    # Trainingsdauer: bevorzugt direkt aus dem Forms (seit 04.09. abgefragt),
                    # sonst Fallback auf die Excel-Zellen Dauer S1/S2 (kein Erfinden).
                    dur_excel = d1n if fr.get('session') == 1 else (d2n if fr.get('session') == 2 else None)
                    dur = fr.get('dur') if fr.get('dur') is not None else dur_excel
                    day_records.append({**fr, 'dur': dur, 'source': 'forms'})
            elif any(v is not None for v in (mot_x, eb_x, ee_x, d1, d2, um_x)):
                dur = (d1n or 0) + (d2n or 0)
                day_records.append({
                    'date': date_str, 'session': None, 'mot': mot_x, 'eb': eb_x, 'ee': ee_x,
                    'fitness': None, 'umsetzung': um_x_bool, 'notiz': None,
                    'dur': dur if dur else None, 'source': 'excel',
                })

            doku = None
            if day_records:
                mots = [r['mot'] for r in day_records if r.get('mot') is not None]
                ebs = [r['eb'] for r in day_records if r.get('eb') is not None]
                ees = [r['ee'] for r in day_records if r.get('ee') is not None]
                fits = [r['fitness'] for r in day_records if r.get('fitness') is not None]
                notizen = [str(r['notiz']).strip() for r in day_records if r.get('notiz')]
                ums = [r['umsetzung'] for r in day_records if r.get('umsetzung') is not None]
                # d1/d2 fuers Anzeigen: die TATSAECHLICH verwendete (Forms-bevorzugte,
                # bereits robust geparste) Dauer je Session -- nicht mehr die rohe
                # Excel-Zelle, damit Anzeige und Load-Berechnung nie auseinanderlaufen.
                if day_forms:
                    d1_disp = next((r['dur'] for r in day_records if r.get('session') == 1 and r.get('dur') is not None), None)
                    d2_disp = next((r['dur'] for r in day_records if r.get('session') == 2 and r.get('dur') is not None), None)
                else:
                    d1_disp, d2_disp = d1n, d2n
                # Load bereits hier (Backend) berechnen -- nicht mehr im Frontend
                # nachrechnen, das faellt bei Komma-Dezimalzahlen ("2,5") auf
                # JS parseFloat rein und lieferte falsche Werte.
                loadable = [r for r in day_records if r.get('ee') is not None and r.get('dur') is not None]
                load_val = round(sum(r['ee'] * r['dur'] for r in loadable), 1) if loadable else None
                doku = {
                    'mot': round(sum(mots) / len(mots), 1) if mots else None,
                    'eb': round(sum(ebs) / len(ebs), 1) if ebs else None,
                    'ee': round(sum(ees) / len(ees), 1) if ees else None,
                    'fitness': round(sum(fits) / len(fits), 1) if fits else None,
                    'd1': d1_disp, 'd2': d2_disp, 'load': load_val,
                    'umsetzung': (False if False in ums else (True if ums else None)),
                    'notiz': ' / '.join(notizen) if notizen else None,
                    'sessions': [{'session': r.get('session'), 'mot': r.get('mot'), 'eb': r.get('eb'),
                                  'ee': r.get('ee'), 'fitness': r.get('fitness'), 'umsetzung': r.get('umsetzung'),
                                  'notiz': r.get('notiz'), 'source': r.get('source'), 'dur': r.get('dur'),
                                  'load': round(r['ee'] * r['dur'], 1) if (r.get('ee') is not None and r.get('dur') is not None) else None}
                                 for r in day_records],
                }
                all_doku_records.extend(day_records)
                stat = week_stats.setdefault(yk, {'load': 0, 'hrs': 0, 'rpe_sum': 0, 'rpe_n': 0, 'mot_sum': 0, 'mot_n': 0,
                                                   'eb_sum': 0, 'eb_n': 0, 'fit_sum': 0, 'fit_n': 0, 'um_yes': 0, 'um_n': 0,
                                                   'days': 0, 'planDays': 0})
                for r in day_records:
                    if r.get('dur') is not None:
                        stat['hrs'] += r['dur']
                        if r.get('ee') is not None:
                            stat['load'] += r['ee'] * r['dur']
                    if r.get('ee') is not None:
                        stat['rpe_sum'] += r['ee']; stat['rpe_n'] += 1
                    if r.get('mot') is not None:
                        stat['mot_sum'] += r['mot']; stat['mot_n'] += 1
                    if r.get('eb') is not None:
                        stat['eb_sum'] += r['eb']; stat['eb_n'] += 1
                    if r.get('fitness') is not None:
                        stat['fit_sum'] += r['fitness']; stat['fit_n'] += 1
                    if r.get('umsetzung') is True:
                        stat['um_yes'] += 1; stat['um_n'] += 1
                    elif r.get('umsetzung') is False:
                        stat['um_n'] += 1
                stat['days'] += 1
            if sessions:
                stat = week_stats.setdefault(yk, {'load': 0, 'hrs': 0, 'rpe_sum': 0, 'rpe_n': 0, 'mot_sum': 0, 'mot_n': 0,
                                                   'eb_sum': 0, 'eb_n': 0, 'fit_sum': 0, 'fit_n': 0, 'um_yes': 0, 'um_n': 0,
                                                   'days': 0, 'planDays': 0})
                stat['planDays'] += 1
            # effektive Stunden: dokumentiert > geplant, nur Tage bis heute
            if sessions and date_str and date_str <= date.today().isoformat() and yk in SEASON_WEEKS_2627:
                stat = week_stats.setdefault(yk, {'load': 0, 'hrs': 0, 'rpe_sum': 0, 'rpe_n': 0, 'mot_sum': 0, 'mot_n': 0,
                                                   'eb_sum': 0, 'eb_n': 0, 'fit_sum': 0, 'fit_n': 0, 'um_yes': 0, 'um_n': 0,
                                                   'days': 0, 'planDays': 0})
                doc_h = sum(r['dur'] for r in day_records if r.get('dur') is not None)
                if doc_h > 0:
                    eff, src = doc_h, 'doku'
                else:
                    eff, src = planned_hours({'zeit': None, 'sessions': sessions})
                stat['planDaysPast'] = stat.get('planDaysPast', 0) + 1
                if eff > 0:
                    stat['hrsEff'] = stat.get('hrsEff', 0) + eff
                    if src == 'doku':
                        stat['hrsDok'] = stat.get('hrsDok', 0) + eff
                    else:
                        stat['hrsPlan'] = stat.get('hrsPlan', 0) + eff
            days.append({
                'dow': dow, 'dom': dt.strftime('%d.%m.') if dt else '?', 'date': date_str,
                'ort': next((s['ort'] for s in sessions if s.get('ort')), None),
                'sonstiges': ' / '.join(sonst_parts) if sonst_parts else None,
                'sessions': sessions, 'doku': doku, 'notiz': None,
            })
        span = f"{block_dates[0].strftime('%d.%m.')} – {block_dates[-1].strftime('%d.%m.%Y')}" if block_dates[0] and block_dates[-1] else ''
        weeks[f'{yk[0]}-{yk[1]}'] = {'days': days, 'span': span, 'year': yk[0], 'kw': yk[1]}
        c += 7

    weeks_out = []
    for yk, st in sorted(week_stats.items()):
        wk_key = f'{yk[0]}-{yk[1]}'
        weeks_out.append({
            'year': yk[0], 'kw': yk[1],
            'load': round(st['load'], 1), 'hrs': round(st['hrs'], 2),
            'rpe': round(st['rpe_sum'] / st['rpe_n'], 2) if st['rpe_n'] else None,
            'mot': round(st['mot_sum'] / st['mot_n'], 2) if st['mot_n'] else None,
            'eb': round(st['eb_sum'] / st['eb_n'], 2) if st['eb_n'] else None,
            'fit': round(st['fit_sum'] / st['fit_n'], 2) if st['fit_n'] else None,
            'umPct': round(100 * st['um_yes'] / st['um_n'], 1) if st['um_n'] else None,
            'days': st['days'],
            'planDays': st['planDays'],
            'planDaysPast': st.get('planDaysPast', 0),
            'hrsEff': round(st.get('hrsEff', 0), 2),
            'hrsDok': round(st.get('hrsDok', 0), 2),
            'hrsPlan': round(st.get('hrsPlan', 0), 2),
            'wallDays': count_wall_days_from_weeks([weeks[wk_key]]) if wk_key in weeks else 0,
        })
    doku_stats = aggregate_doku_records(all_doku_records)
    hrs_eff = sum(w['hrsEff'] for w in weeks_out)
    if doku_stats is None and hrs_eff > 0:
        doku_stats = {'hrsSaison': None, 'dokuDays': 0, 'loadSaison': None, 'avgLoad': None, 'avgMotivation': None,
                      'avgErschoepfungBeginn': None, 'avgFitness': None, 'pctUmsetzung': None}
    if doku_stats is not None:
        doku_stats['hrsDokuOnly'] = doku_stats.get('hrsSaison')
        doku_stats['hrsSaison'] = round(hrs_eff, 2) if hrs_eff > 0 else doku_stats.get('hrsSaison')
        doku_stats['hrsDok'] = round(sum(w['hrsDok'] for w in weeks_out), 2)
        doku_stats['hrsPlan'] = round(sum(w['hrsPlan'] for w in weeks_out), 2)
        doku_stats['planDaysSaison'] = sum(w['planDaysPast'] for w in weeks_out)
    return weeks, weeks_out, doku_stats

# Trainingsort-Zellfarbe -> Sessionsart, 1:1 wie von Floyd vorgegeben (dieselben
# Farbcodes wie im Gruppen-Jahresplan "Fokus": Grün=Lead, Blau=Bouldern,
# Gelb=Speed). Kein Erfinden: fehlt die Farbe, bleibt ortType None.
ORT_COLOR_MAP = {'#92D050': 'Lead', '#00B0F0': 'Bouldern', '#FFFF00': 'Speed'}

def parse_group(path, sheet_candidates, catalog, ex, cats_counter):
    wb = openpyxl.load_workbook(path, data_only=True)
    sheetname = None
    for cand in sheet_candidates:
        for sn in wb.sheetnames:
            if sn.strip() == cand:
                sheetname = sn
                break
        if sheetname:
            break
    if not sheetname:
        return {}, sheetname
    ws = wb[sheetname]
    maxc = ws.max_column
    # 28.08.: Floyd hat "Einheitenplanung 26_27" umgebaut (Uhrzeit/Trainer neu,
    # Kategorienraster verschoben) - Zeilenraster hängt daher vom Sheet ab.
    is_new = sheetname.strip() == 'Einheitenplanung 26_27'
    cat_rows = GRP_CAT_ROWS_NEW if is_new else GRP_CAT_ROWS_OLD
    notiz_rows = GRP_NOTIZ_ROWS_NEW if is_new else GRP_NOTIZ_ROWS_OLD
    hdr = GRP_HEADER_ROWS_NEW if is_new else GRP_HEADER_ROWS_OLD
    weeks = {}
    col = 2
    while col <= maxc:
        dt_cell = ws.cell(row=3, column=col).value
        if not dt_cell:
            col += 1
            continue
        dt = dt_cell.date() if hasattr(dt_cell, 'date') else None
        if not dt:
            col += 1
            continue
        yk = iso(dt)
        key = f'{yk[0]}-{yk[1]}'
        wk_entry = weeks.setdefault(key, {'days': [], 'year': yk[0], 'kw': yk[1]})
        dow = ws.cell(row=2, column=col).value
        trainer_cell = ws.cell(row=hdr['trainer'], column=col)
        trainer = trainer_cell.value
        trainer_red = is_red_font(trainer_cell)
        zeit_cell = ws.cell(row=hdr['zeit'], column=col)
        zeit = zeit_cell.value
        zeit_red = is_red_font(zeit_cell)
        _sv = ws.cell(row=5, column=col).value if is_new else None
        sonstiges = str(_sv).strip() if _sv not in (None, '') else None
        ort_cell = ws.cell(row=hdr['ort'], column=col)
        ort = ort_cell.value
        ort_red = is_red_font(ort_cell)
        ort_color = get_fill_hex(ort_cell)
        ort_type = ORT_COLOR_MAP.get(ort_color) if ort_color else None
        cats = []
        any_item = False
        for cat_name in CAT_ORDER:
            items = []
            for r in cat_rows[cat_name]:
                cell = ws.cell(row=r, column=col)
                val = cell.value
                if val:
                    m = fuzzy_match(str(val), catalog, ex) if cat_name != 'Technikfokus' else None
                    items.append({'ex': str(val), 'match': m, 'explicitTime': extract_explicit_time(val), 'red': is_red_font(cell)})
                    any_item = True
                    cats_counter[cat_name] = cats_counter.get(cat_name, 0) + 1
            cats.append({'name': cat_name, 'items': items})
        notiz_cells = [ws.cell(row=r, column=col) for r in notiz_rows if ws.cell(row=r, column=col).value]
        notiz_parts = [str(c.value).strip() for c in notiz_cells]
        notiz = ' / '.join(notiz_parts) if notiz_parts else None
        notiz_red = any(is_red_font(c) for c in notiz_cells)
        sessions = []
        if ort or trainer or any_item or notiz:
            sessions.append({'name': 'Einheit', 'time': str(zeit) if zeit else '', 'timeRed': zeit_red,
                              'trainer': trainer, 'trainerRed': trainer_red, 'ort': ort, 'ortRed': ort_red,
                              'cats': cats, 'notiz': notiz, 'notizRed': notiz_red})
        wk_entry['days'].append({
            'dow': dow, 'dom': dt.strftime('%d.%m.'), 'date': dt.isoformat(),
            'ort': ort, 'ortType': ort_type, 'ortRed': ort_red, 'sonstiges': sonstiges,
            'trainer': trainer, 'trainerRed': trainer_red,
            'zeit': str(zeit) if zeit else None, 'zeitRed': zeit_red,
            'sessions': sessions, 'doku': None, 'notiz': None,
        })
        col += 1
    for key, wk_entry in weeks.items():
        ds = [d['date'] for d in wk_entry['days'] if d['date']]
        if ds:
            a, b = min(ds), max(ds)
            wk_entry['span'] = f"{date.fromisoformat(a).strftime('%d.%m.')} – {date.fromisoformat(b).strftime('%d.%m.%Y')}"
        else:
            wk_entry['span'] = ''
    return weeks, sheetname

def _find_season_sheet(wb, base_name):
    for cand in [base_name, base_name + ' ', base_name.strip()]:
        if cand in wb.sheetnames:
            return cand
    for sn in wb.sheetnames:
        if sn.strip().lower() == base_name.lower():
            return sn
    return None

def parse_season_individual(path, season_weeks=None):
    """Saison 25/26 aus dem alten (nicht-26_27) Einheitenplanung-Sheet:
    eigenes Zeilenraster (Skill/Physis Wand/Physis Boden), zählt nur echte
    Zelleneinträge pro Kategorie, plus Load/RPE/Dauer/Fitness pro Woche
    (nur dort wo die Zellen wirklich gefüllt sind — kein Erfinden)."""
    season_weeks = season_weeks if season_weeks is not None else SEASON_WEEKS
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception:
        return None
    sheetname = _find_season_sheet(wb, 'Einheitenplanung')
    if not sheetname:
        return None
    ws = wb[sheetname]
    maxc = ws.max_column
    cat_counts = {c: 0 for c in CAT_ORDER}
    week_stats = {}
    col = 2
    while col <= maxc:
        kw_val = ws.cell(row=1, column=col).value
        if not isinstance(kw_val, (int, float)):
            col += 1
            continue
        kw = int(kw_val)
        stat = {'load': 0.0, 'hrs': 0.0, 'rpe_sum': 0.0, 'rpe_n': 0, 'fit_sum': 0.0, 'fit_n': 0, 'days': 0,
                'um_yes': 0, 'um_n': 0, 'planDays': 0, 'wallDays': 0}
        week_year = None
        any_real_day = False
        for i in range(7):
            c = col + i
            dt_cell = ws.cell(row=3, column=c).value
            dt = dt_cell.date() if hasattr(dt_cell, 'date') else None
            if not dt:
                continue
            yk = iso(dt)
            if yk not in season_weeks:
                continue
            week_year = yk[0]
            notiz = ws.cell(row=27, column=c).value
            is_example = bool(notiz) and 'beispiel' in str(notiz).lower()
            if is_example:
                continue
            any_real_day = True
            day_has_content = False
            day_has_wall = False
            for cat_name, rows in IND_SEASON_CAT_ROWS.items():
                for r in rows:
                    if ws.cell(row=r, column=c).value:
                        cat_counts[cat_name] += 1
                        day_has_content = True
                        if cat_name in WALL_CATS:
                            day_has_wall = True
            if day_has_content:
                stat['planDays'] += 1
            if day_has_wall:
                stat['wallDays'] += 1
            rpe = ws.cell(row=25, column=c).value
            dauer = ws.cell(row=26, column=c).value
            fit = ws.cell(row=28, column=c).value
            load = ws.cell(row=32, column=c).value
            done = ws.cell(row=24, column=c).value
            done_bool = True if (done and str(done).strip().lower() in ('ja', 'yes', 'true', '1')) else (
                False if (done and str(done).strip().lower() in ('nein', 'no', 'false', '0')) else None)
            if isinstance(dauer, (int, float)):
                stat['hrs'] += dauer
            if isinstance(load, (int, float)):
                stat['load'] += load
            elif isinstance(rpe, (int, float)) and isinstance(dauer, (int, float)):
                stat['load'] += rpe * dauer
            if isinstance(rpe, (int, float)):
                stat['rpe_sum'] += rpe
                stat['rpe_n'] += 1
            if isinstance(fit, (int, float)):
                stat['fit_sum'] += fit
                stat['fit_n'] += 1
            if done_bool is True:
                stat['um_yes'] += 1; stat['um_n'] += 1
            elif done_bool is False:
                stat['um_n'] += 1
            if done or isinstance(rpe, (int, float)) or isinstance(dauer, (int, float)):
                stat['days'] += 1
        if any_real_day and week_year is not None:
            week_stats[(week_year, kw)] = stat
        col += 7

    weeks_out = []
    for (y, kw), st in sorted(week_stats.items()):
        weeks_out.append({
            'year': y, 'kw': kw,
            'load': round(st['load'], 1) if st['load'] else (0 if st['days'] else None),
            'hrs': round(st['hrs'], 2),
            'rpe': round(st['rpe_sum'] / st['rpe_n'], 2) if st['rpe_n'] else None,
            'mot': None, 'eb': None,
            'fit': round(st['fit_sum'] / st['fit_n'], 2) if st['fit_n'] else None,
            'umPct': round(100 * st['um_yes'] / st['um_n'], 1) if st['um_n'] else None,
            'days': st['days'],
            'planDays': st['planDays'],
        })
    hrs_sum = sum(w['hrs'] for w in weeks_out)
    load_vals = [w['load'] for w in weeks_out if w.get('load') is not None]
    fit_vals = [w['fit'] for w in weeks_out if w.get('fit') is not None]
    dokudays_sum = sum(w['days'] for w in weeks_out)
    um_yes_total = sum(st['um_yes'] for st in week_stats.values())
    um_n_total = sum(st['um_n'] for st in week_stats.values())
    doku_stats = {
        'hrsSaison': round(hrs_sum, 2) if weeks_out else None,
        'dokuDays': dokudays_sum,
        'planDaysSaison': sum(w['planDays'] for w in weeks_out),
        'loadSaison': round(sum(load_vals), 1) if load_vals else None,
        'avgLoad': round(sum(load_vals) / dokudays_sum, 2) if (load_vals and dokudays_sum) else None,
        'avgMotivation': None,  # in der alten Saison 25/26 nicht erfasst
        'avgErschoepfungBeginn': None,  # dito
        'avgFitness': round(sum(fit_vals) / len(fit_vals), 2) if fit_vals else None,
        'pctUmsetzung': round(100 * um_yes_total / um_n_total, 1) if um_n_total else None,
    } if weeks_out else None
    return {
        'catCounts': [{'name': c, 'count': cat_counts[c]} for c in CAT_ORDER],
        'weeks': weeks_out,
        'sheet': sheetname,
        'doku': doku_stats,
        'wallDays': sum(st.get('wallDays', 0) for st in week_stats.values()),
    }

def load_kalender_zeiten():
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'kalender_zeiten.json'), encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None

def build_group_season_stats_from_weeks(weeks, season_weeks, sheet_label, doc_by_date=None, gid=None):
    """Saison 26/27 für Gruppen: direkt aus den bereits per parse_group()
    geparsten Einheitenplanung-26_27-Daten aggregiert. Stunden: dokumentiert
    (Mittel der Athlet:innen je Tag, doc_by_date) > eingetragene Zeit > Summe
    Inhaltsdauern > Fallback 2.75 h. Nur Tage bis heute."""
    cat_counts = {c: 0 for c in CAT_ORDER}
    training_days = 0
    hrs_dok = hrs_zeit = hrs_inh = hrs_fb = hrs_cal = 0.0
    kz = load_kalender_zeiten() or {}
    today_iso = date.today().isoformat()
    wk_hours = {}
    for wk in weeks.values():
        if (wk.get('year'), wk.get('kw')) not in season_weeks:
            continue
        for day in wk.get('days', []):
            day_has_entry = False
            for sess in day.get('sessions', []):
                for cat in sess.get('cats', []):
                    n = len(cat.get('items') or [])
                    if n:
                        cat_counts[cat['name']] = cat_counts.get(cat['name'], 0) + n
                        day_has_entry = True
            if day_has_entry and day.get('date') and day['date'] <= today_iso:
                dd = (doc_by_date or {}).get(day['date'])
                cal_h = (kz.get('stunden', {}).get(day['date'], {}) or {}).get(gid)
                cancelled = gid in (kz.get('entfaellt', {}).get(day['date'], []) or [])
                if cancelled and not dd:
                    continue
                training_days += 1
                _r = hours2027.group_day(day, DURCAT, dd, cal_h, GROUP_EST_HOURS_PER_DAY, HOURS_MISSING)
                h_day = _r['h']
                if _r['src'] == 'dok': hrs_dok += h_day
                if _r['src'] == 'zeit':
                    if cal_h and not dd: hrs_cal += h_day
                    else: hrs_zeit += h_day
                elif _r['src'] == 'inhalt': hrs_inh += h_day
                elif _r['src'] == 'fallback': hrs_fb += h_day
                wk_hours[(wk.get('year'), wk.get('kw'))] = wk_hours.get((wk.get('year'), wk.get('kw')), 0.0) + h_day
    hrs_total = hrs_dok + hrs_cal + hrs_zeit + hrs_inh + hrs_fb
    if training_days == 0 and all(v == 0 for v in cat_counts.values()):
        return None
    return {
        'catCounts': [{'name': c, 'count': cat_counts.get(c, 0)} for c in CAT_ORDER],
        'weeks': [],
        'dash': [{'year': y, 'kw': k, 'hrs': round(h, 2)} for (y, k), h in sorted(wk_hours.items())],
        'sheet': sheet_label,
        'trainingDays': training_days,
        'estHoursPerDay': GROUP_EST_HOURS_PER_DAY,
        'estHours': round(hrs_total, 1),
        'hrsSaison': round(hrs_total, 1),
        'hrsDok': round(hrs_dok, 1), 'hrsKalender': round(hrs_cal, 1), 'hrsZeit': round(hrs_zeit, 1), 'hrsInhalt': round(hrs_inh, 1), 'hrsFallback': round(hrs_fb, 1),
        'wallDays': count_wall_days_from_weeks(weeks, season_weeks),
    }

def parse_season_group(path, season_weeks=None):
    """Saison für Gruppen: dasselbe Sheet wie der Live-Plan (Gruppen haben
    kein separates 26_27-Sheet), nur auf die jeweilige Saison gefiltert.
    Kein Load möglich (keine RPE/Dauer-Zeilen in der Gruppenplanung)."""
    season_weeks = season_weeks if season_weeks is not None else SEASON_WEEKS
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception:
        return None
    sheetname = _find_season_sheet(wb, 'Einheitenplanung')
    if not sheetname:
        return None
    ws = wb[sheetname]
    maxc = ws.max_column
    cat_counts = {c: 0 for c in CAT_ORDER}
    training_days = 0
    wall_days = 0
    all_cat_rows = sorted(set(r for rows in GRP_SEASON_CAT_ROWS.values() for r in rows))
    for col in range(2, maxc + 1):
        dt_cell = ws.cell(row=3, column=col).value
        dt = dt_cell.date() if hasattr(dt_cell, 'date') else None
        if not dt:
            continue
        if iso(dt) not in season_weeks:
            continue
        day_has_entry = False
        day_has_wall = False
        for cat_name, rows in GRP_SEASON_CAT_ROWS.items():
            for r in rows:
                if ws.cell(row=r, column=col).value:
                    cat_counts[cat_name] += 1
                    if cat_name in WALL_CATS:
                        day_has_wall = True
        for r in all_cat_rows:
            if ws.cell(row=r, column=col).value:
                day_has_entry = True
                break
        if day_has_entry:
            training_days += 1
        if day_has_wall:
            wall_days += 1
    return {
        'catCounts': [{'name': c, 'count': cat_counts[c]} for c in CAT_ORDER],
        'weeks': [],
        'sheet': sheetname,
        'trainingDays': training_days,
        'estHoursPerDay': GROUP_EST_HOURS_PER_DAY,
        'estHours': round(training_days * GROUP_EST_HOURS_PER_DAY, 1),
        'wallDays': wall_days,
    }

# -------------------------------------------------------------- Benchmarks --

BENCH_STRUCTURE = [
    ('Technik+Taktik', 'mitlaufend', [
        'Rotpunkt K1', 'Onsight K1', 'Rotpunkt Fels', 'Onsight Fels',
        'Kilterboard Max', 'Kilterboard Flash',
    ]),
    ('Physisches Klettertraining', 'mitlaufend', ['Anzahl Aufbauboulder Sessions']),
    ('Maximalkraft', 'Testung', ['Bestwert Max Hang 23mm Leiste frei', 'Bestwert Max Hang 23mm Leiste halbaufgestellt', 'Bestwert Einarmer']),
]
# Maximalkraft-Items kommen NICHT aus dem Forms, sondern aus den Testtag-Excel-Dateien
# Trainingsplanung Live/Testungen/SPOGY <TT.MM.JJJJ>.xlsx (siehe load_testungen()).
TEST_ITEM_MAP = {  # Testname im Zeitplan-Blatt -> Benchmark-Item
    'Max Hang frei': 'Bestwert Max Hang 23mm Leiste frei',
    'Max Hang HA': 'Bestwert Max Hang 23mm Leiste halbaufgestellt',
    'Einarmer Tindeq': 'Bestwert Einarmer',
}
# Weitere Rubriken/Items (Kilterboard Base, Steinblock DB Max, Motorik, Athletik)
# sind bewusst ausgeblendet (Floyd, 07.09.) — kommen erst nach und nach zurück,
# sobald echte Werte da sind und er sie für sinnvoll hält.

def load_bench_source():
    """Liest die alte Einzeldatei Zusatzinfos/Benchmarks.xlsx (nur Adrian, historisch
    gepflegt) als Fallback für Items, zu denen das neue Forms noch keinen Wert hat."""
    try:
        wb = openpyxl.load_workbook(BASE + 'Zusatzinfos/Benchmarks.xlsx', data_only=True)
    except Exception:
        return {}
    ws = wb['Tabelle1']
    vals = {}
    for r in range(2, ws.max_row + 1):
        item = ws.cell(row=r, column=3).value
        v = ws.cell(row=r, column=4).value
        if item:
            key = norm(re.sub(r'^[-\d.\s]+', '', str(item)))
            vals[key] = v
    return vals

def load_bench_source_forms(path, valid_names):
    """Liest die Microsoft-Forms-Antworten-Excel 'Benchmark Update.xlsx'. Eine Zeile
    = eine Selbstauskunft (Athlet:in + Datum, meist nur wenige Felder ausgefüllt —
    alles andere bleibt leer). Pro Athlet:in/Item wird der Wert aus der Zeile mit dem
    NEUESTEN Datum übernommen (leere Zellen zählen nicht, überschreiben also keinen
    älteren echten Wert). Namen werden wie bei der Doku auf die Kaderliste gematcht;
    nicht zuordenbare Namen gehen nicht verloren, sondern kommen in 'unmatched'."""
    name_lookup = {norm_name(n): n for n in valid_names}
    by_athlete = {}  # name -> {item_key: (date, value)}
    unmatched = []
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception:
        return {}, ['<Datei nicht lesbar: ' + path + '>']
    ws = wb[wb.sheetnames[0]]
    headers = [ws.cell(row=1, column=c).value for c in range(1, ws.max_column + 1)]
    def col_idx(*needles):
        for i, h in enumerate(headers, start=1):
            if h and all(n.lower() in str(h).lower() for n in needles):
                return i
        return None
    c_name = col_idx('dein name')
    c_datum = col_idx('datum')
    if not (c_name and c_datum):
        return {}, ['<Erwartete Spalten nicht gefunden in ' + path + '>']
    # Item-Spalten: alle BENCH_STRUCTURE-Items (auch ausgeblendete) gegen die
    # Forms-Überschriften matchen, damit später wieder eingeblendete Items
    # rückwirkend die schon gesammelten Werte haben.
    all_items = ['Rotpunkt K1', 'Onsight K1', 'Rotpunkt Fels', 'Onsight Fels', 'Kilterboard Max',
                 'Kilterboard Flash', 'Kilterboard Base', 'Steinblock DB Max', 'Anzahl Bälle Jonglieren',
                 'Alternate Wall Toss', 'Doppellänge Max', '90° Block Einarmig', 'Half Crimp langer Arm',
                 'PinchPower', 'Einarmer Ja/Nein', 'Klimmzug Kraftausdauer', 'Spagat Seite Abstand Wand',
                 'Jump and Reach Test', 'Handstand frei in Sekunden']
    item_cols = {}
    for it in all_items:
        idx = col_idx(it.lower())
        if idx:
            item_cols[it] = idx
    for row in ws.iter_rows(min_row=2, values_only=True):
        raw_name = row[c_name - 1] if c_name else None
        dt = row[c_datum - 1] if c_datum else None
        if not raw_name or not dt:
            continue
        key = norm_name(raw_name)
        real_name = name_lookup.get(key) or name_lookup.get(norm_name(DOKU_NAME_ALIASES.get(key, '')))
        if not real_name:
            if str(raw_name).strip() not in unmatched:
                unmatched.append(str(raw_name).strip())
            continue
        dt_date = dt.date() if hasattr(dt, 'date') else dt
        athlete_vals = by_athlete.setdefault(real_name, {})
        for it, idx in item_cols.items():
            v = row[idx - 1]
            if v is None or str(v).strip() == '':
                continue
            prev = athlete_vals.get(norm(it))
            if prev is None or dt_date >= prev[0]:
                athlete_vals[norm(it)] = (dt_date, v)
    # auf reine {item_key: value} verkürzen
    out = {name: {k: v[1] for k, v in items.items()} for name, items in by_athlete.items()}
    return out, unmatched

def _fmt_kg(x, signed=False):
    t = ('%.1f' % abs(x)).replace('.', ',')
    if signed:
        if x > 0.0499: return '+' + t + ' kg'
        if x < -0.0499: return '-' + t + ' kg'
    return t + ' kg'

def load_testungen(valid_names):
    """Liest alle Testtag-Dateien Testungen/SPOGY <TT.MM.JJJJ>.xlsx (Blatt 'Zeitplan':
    Hang-Block Spalten B-G, Zug/Tindeq-Block I-O; Blatt 'Athleten': Spalte 'Gewicht').
    Pro Athlet:in/Item zaehlt der Bestwert der NEUESTEN Testung, die einen Wert hat.
    Bestwert = hoechster Einzelversuch; Hangs: je Arm (rechts+links), Einarmer: bester Arm. Hang: kg + % Koerpergewicht;
    Einarmer: Tindeq-Messwert (negativ = Entlastung, positiv = Zusatzgewicht) +
    (KG+Messwert)/KG in %. Koerpergewicht wird NICHT ausgegeben (Floyd-Vorgabe)."""
    import glob
    name_lookup = {norm_name(n): n for n in valid_names}
    files = []
    for f in glob.glob(BASE + 'Testungen/SPOGY *.xlsx'):
        m = re.search(r'(\d{2})\.(\d{2})\.(\d{4})', os.path.basename(f))
        if m:
            files.append((date(int(m.group(3)), int(m.group(2)), int(m.group(1))), f))
    out = {}
    for d, f in sorted(files):          # alt -> neu, neuere ueberschreiben
        try:
            wb = openpyxl.load_workbook(f, data_only=True)
            ws = wb['Zeitplan']; wa = wb['Athleten']
        except Exception:
            continue
        kg = {}
        hdr_row = None
        for r in range(1, 8):
            for c in range(1, wa.max_column + 1):
                if str(wa.cell(r, c).value or '').strip().lower() == 'gewicht':
                    hdr_row, gcol = r, c
        if hdr_row:
            for r in range(hdr_row + 1, wa.max_row + 1):
                n = wa.cell(r, 1).value
                v = wa.cell(r, gcol).value
                if n and isinstance(v, (int, float)):
                    real = name_lookup.get(norm_name(n))
                    if real: kg[real] = float(v)
        bestarm = {}   # (athlet,item,arm) -> hoechster Einzelversuch
        for r in range(1, ws.max_row + 1):
            for c0, vc in ((2, 6), (9, 14)):
                a, t, arm = (ws.cell(r, c0 + k).value for k in range(3))
                v = ws.cell(r, vc).value
                if not a or t not in TEST_ITEM_MAP or not isinstance(v, (int, float)):
                    continue
                real = name_lookup.get(norm_name(a))
                if not real: continue
                k = (real, TEST_ITEM_MAP[t], arm)
                if k not in bestarm or v > bestarm[k]:
                    bestarm[k] = float(v)
        items = {}
        for (real, item, arm), v in bestarm.items():
            items.setdefault((real, item), {})[arm] = v
        for (real, item), arms in items.items():
            if real not in kg:        # ohne Gewicht keine Relativkraft -> ehrlich weglassen
                continue
            def rel_of(v):
                return ((kg[real] + v) if item == 'Bestwert Einarmer' else v) / kg[real] * 100
            if item == 'Bestwert Einarmer':   # ein Bestwert (bester Arm), Vorzeichen: - Entlastung, + Zusatz
                arm, v = max(arms.items(), key=lambda kv: kv[1])
                out.setdefault(real, {})[item] = {
                    'abs': _fmt_kg(v, signed=True), 'rel': '%d %%' % round(rel_of(v)),
                    'date': d.strftime('%d.%m.%Y'), 'arm': arm}
            else:                             # Max Hangs: Bestwert je Arm (rechts + links)
                armsout = {a: {'abs': _fmt_kg(v), 'rel': '%d %%' % round(rel_of(v))} for a, v in arms.items()}
                out.setdefault(real, {})[item] = {'arms': armsout, 'date': d.strftime('%d.%m.%Y')}
    return out

def build_bench_for(athlete_name, forms_vals, legacy_vals, aufbau_count=None, test_vals=None):
    cats_out = []
    any_val = False
    for cat_name, rhythm, items in BENCH_STRUCTURE:
        its = []
        for it in items:
            auto = 'Sessions' in it
            if it in TEST_ITEM_MAP.values():
                tv = (test_vals or {}).get(it)
                if tv and 'arms' in tv:
                    any_val = True
                    its.append({'k': it, 'v': None, 'arms': tv['arms'], 'date': tv['date'], 'abs': None, 'rel': None,
                                'arm': None, 'p': None, 't': 0, 'auto': False})
                elif tv:
                    any_val = True
                    its.append({'k': it, 'v': tv['abs'], 'abs': tv['abs'], 'rel': tv['rel'],
                                'date': tv['date'], 'arm': tv['arm'], 'p': None, 't': 0, 'auto': False})
                else:
                    its.append({'k': it, 'v': None, 'abs': None, 'rel': None, 'date': None, 'arm': None, 'p': None, 't': 0, 'auto': False})
                continue
            if auto:
                v = aufbau_count
            else:
                v = (forms_vals or {}).get(norm(it))
                if v is None:
                    v = (legacy_vals or {}).get(norm(it))
            if v is not None:
                any_val = True
            its.append({'k': it, 'v': v if v is not None else None, 'p': None, 't': 0, 'auto': auto})
        cats_out.append({'name': cat_name, 'rhythm': rhythm, 'items': its})
    if not any_val:
        return None
    return {'stand': date.today().strftime('%d.%m.%Y'), 'cats': cats_out}

def count_aufbau_sessions(weeks):
    """Zaehlt Sessions (nicht Eintraege) mit mindestens einer 'Aufbau Boulder'-
    Uebung (gematcht ueber die Uebungssammlung). Nur Tage bis heute -- geplante
    zukuenftige Sessions zaehlen noch nicht."""
    n = 0
    today_iso = date.today().isoformat()
    for wk in weeks.values():
        if (wk.get('year'), wk.get('kw')) not in SEASON_WEEKS_2627:
            continue
        for day in wk['days']:
            if not day.get('date') or day['date'] > today_iso:
                continue
            for sess in day['sessions']:
                hit = any(
                    (it.get('match') and str(it['match'].get('name', '')).startswith('Aufbau Boulder')
                     and 'campus' not in str(it.get('ex', '')).lower())
                    for cat in sess.get('cats', []) for it in cat['items'])
                if hit:
                    n += 1
    return n

# ---------------------------------------------------------------- Kalender --

AGE_CLASSES = ['U9', 'U11', 'U13', 'U15', 'U17', 'U19']

def load_gk():
    wb = openpyxl.load_workbook(BASE + 'Gesamtkalender 2025_2027 – aktuell.xlsx', data_only=True)
    ws = wb['MOAP']
    rows = []
    for r in range(3, 17):
        label = ws.cell(row=r, column=1).value
        if label:
            rows.append((r, str(label)))
    weeks_range = {}
    for c in range(4, ws.max_column + 1):
        rng = ws.cell(row=2, column=c).value
        if not rng:
            continue
        weeks_range[c] = str(rng)

    def parse_start_date(rng, ref_year):
        m = re.findall(r'(\d+)\.(\d+)?\.?', rng.split('-')[0])
        try:
            parts = rng.strip().split('-')
            day = int(re.search(r'^\s*(\d+)\.', parts[0]).group(1))
            monthmatch = re.search(r'\.(\d+)\.', parts[0])
            if not monthmatch and len(parts) > 1:
                # z.B. '6.-12.10.': Startmonat steht nur am Ende (gleicher Monat)
                monthmatch = re.search(r'\.(\d+)\.', parts[1])
            month = int(monthmatch.group(1)) if monthmatch else None
            return day, month
        except Exception:
            return None, None

    gk = {a: {} for a in AGE_CLASSES}
    cur_year = 2025
    last_month = 8
    for c, rng in weeks_range.items():
        day, month = parse_start_date(rng, cur_year)
        if month is not None:
            if month < last_month - 6:
                cur_year += 1
            last_month = month
        try:
            dt = date(cur_year, month, day) if month and day else None
        except Exception:
            dt = None
        yk = iso(dt) if dt else None
        for (r, label) in rows:
            val = ws.cell(row=r, column=c).value
            if not val:
                continue
            m = re.findall(r'U(9|11|13|15|17|19)', label)
            classes = [f'U{x}' for x in m] if m else AGE_CLASSES[:]
            for cl in classes:
                if yk:
                    key = f'{yk[0]}-{yk[1]}'
                    entry = gk[cl].setdefault(key, {'d': rng, 'items': []})
                    entry['items'].append({'c': label, 't': str(val)})
    return gk

# Wettkampf-Check (Floyd, 02.10.2026): Gesamtkalender dient NICHT der App-Anzeige,
# sondern als Pruefgrundlage. Meldet geplante Gruppentrainings an WK-Tagen der
# passenden Klasse (inkl. Uebergangsregel: U15 I startet bei U13, U13 I bei U11).
WK_CLASS_BY_GROUP = {
    'U9': ['U9'], 'U11I': ['U11'], 'U11II': ['U11'],
    'U13 I': ['U13', 'U11'], 'U13II': ['U13'],
    'U15I': ['U15', 'U13'], 'U15 II': ['U15'],
}

def _wk_dates_from_text(txt, ref_date):
    """Extrahiert konkrete Tage aus Freitext wie 'West Cup Telfs 19.09.',
    'EYCH Augsburg 19.09.-20.09.', 'A-Cup Innsbruck 21/22.11.', 'EYC Imst 05.,06.09.'.
    Jahr aus der KW-Spalte (ref_date); ohne erkennbares Datum -> leere Liste."""
    out = set()
    t = str(txt)
    for m in re.finditer(r'(\d{1,2})\.?\s*[-/,]\s*(\d{1,2})\.(\d{1,2})\.', t):
        d1, d2, mo = int(m.group(1)), int(m.group(2)), int(m.group(3))
        for d in range(min(d1, d2), max(d1, d2) + 1):
            out.add((d, mo))
    for m in re.finditer(r'(?<![\d./,-])(\d{1,2})\.(\d{1,2})\.', t):
        out.add((int(m.group(1)), int(m.group(2))))
    res = []
    for d, mo in out:
        for y in (ref_date.year, ref_date.year + 1, ref_date.year - 1):
            try:
                dt = date(y, mo, d)
            except ValueError:
                continue
            if abs((dt - ref_date).days) <= 14:
                res.append(dt)
                break
    return sorted(res)

def load_gk_competitions():
    """{klasse: {iso-date: [eventtext,...]}} aus den Wettkampf-Zeilen (Bouldern/Lead)."""
    wb = openpyxl.load_workbook(BASE + 'Gesamtkalender 2025_2027 – aktuell.xlsx', data_only=True)
    ws = wb['MOAP']
    comp_rows = []
    for r in range(16, 28):
        cl = ws.cell(row=r, column=3).value
        if cl and re.match(r'U\d+', str(cl).strip()):
            comp_rows.append((r, str(cl).strip()))
    res = {}
    cur_year, last_month = 2025, 8
    for c in range(4, ws.max_column + 1):
        rng = ws.cell(row=2, column=c).value
        if not rng:
            continue
        parts = str(rng).strip().split('-')
        try:
            day = int(re.search(r'^\s*(\d+)\.', parts[0]).group(1))
            mm = re.search(r'\.(\d+)\.', parts[0]) or (re.search(r'\.(\d+)\.', parts[1]) if len(parts) > 1 else None)
            month = int(mm.group(1))
        except Exception:
            continue
        if month < last_month - 6:
            cur_year += 1
        last_month = month
        try:
            ref = date(cur_year, month, day)
        except ValueError:
            continue
        for r, cl in comp_rows:
            v = ws.cell(row=r, column=c).value
            if not v:
                continue
            for dt in _wk_dates_from_text(v, ref):
                res.setdefault(cl, {}).setdefault(dt.isoformat(), [])
                if str(v).strip() not in res[cl][dt.isoformat()]:
                    res[cl][dt.isoformat()].append(str(v).strip())
    return res

# ---- Regionale Wettkaempfe aus dem Gesamtkalender in die App (Floyd, 25.11.2026: nur App, Excel unveraendert) ----
def load_gk_events():
    """{klasse: [(iso-date, name, kind, approx)]} aus Gesamtkalender MOAP (Zeilen 19-36: Bouldern/Lead/Speed je U9..U15)."""
    wb = openpyxl.load_workbook(BASE + 'Gesamtkalender 2025_2027 – aktuell.xlsx', data_only=True)
    ws = wb['MOAP']
    rows, kind = [], None
    for r in range(19, 37):
        k = ws.cell(row=r, column=2).value
        if k:
            kind = {'bouldern': 'Bouldern', 'lead': 'Lead', 'speed': 'Speed'}.get(str(k).strip().lower())
        cl = ws.cell(row=r, column=3).value
        if kind and cl and re.match(r'U\d+$', str(cl).strip()):
            rows.append((r, str(cl).strip(), kind))
    res = {}
    cur_year, last_month = 2025, 8
    for c in range(4, ws.max_column + 1):
        rng = ws.cell(row=2, column=c).value
        if not rng:
            continue
        parts = str(rng).strip().split('-')
        try:
            day = int(re.search(r'^\s*(\d+)\.', parts[0]).group(1))
            mm = re.search(r'\.(\d+)\.', parts[0]) or (re.search(r'\.(\d+)\.', parts[1]) if len(parts) > 1 else None)
            month = int(mm.group(1))
        except Exception:
            continue
        if month < last_month - 6:
            cur_year += 1
        last_month = month
        try:
            ref = date(cur_year, month, day)
        except ValueError:
            continue
        for r, cl, kd in rows:
            v = ws.cell(row=r, column=c).value
            if not v:
                continue
            for part in re.split(r'\s+/\s+', str(v).replace('\n', ' ')):
                part = part.strip()
                if not part or re.search(r'test|LT KV', part, re.I):
                    continue
                ds = _wk_dates_from_text(part, ref)
                dt, approx = (ds[0], False) if ds else (ref, True)
                if dt < date(2026, 9, 1):
                    continue   # Saison 2025/26 ist vorbei
                res.setdefault(cl, []).append((dt.isoformat(), part, kd, approx))
    return res

_WK_STOP = {'cup', 'wild', 'card', 'cartd', 'mit', 'tour', 'finale'}
def _wk_tokens(t):
    return {w.lower() for w in re.findall(r'[A-Za-zÄÖÜäöüß]{4,}', str(t))} - _WK_STOP

def b1_classes(path):
    """Zelle B1 der Gruppenplaene, z. B. '2026: U15 I, U15 II  ·  2027: U15 II, U17 I' -> {2026: ['U15'], 2027: ['U15','U17']}."""
    try:
        v = str(openpyxl.load_workbook(path, data_only=True)['Trainingsplanung']['B1'].value or '')
    except Exception:
        return {}
    out = {}
    for m in re.finditer(r'(20\d\d)\s*:\s*([^·\n]*)', v):
        out[int(m.group(1))] = sorted({x for x in re.findall(r'U\d+', m.group(2))}, key=lambda z: int(z[1:]))
    return out

def add_gk_regional(jp27, gid27, gk, cls_by_year=None):
    """Haengt Wettkaempfe der passenden Klassen (WK_CLASS_BY_GROUP) an jp27['wk'], sofern nicht schon (Datum+Name) vorhanden."""
    have = list(jp27.get('wk') or [])
    added = 0
    allcls = sorted({c for v in (cls_by_year or {}).values() for c in v}) or WK_CLASS_BY_GROUP.get(gid27, [])
    for cl in allcls:
        for dt, name, kd, approx in gk.get(cl, []):
            d0 = date.fromisoformat(dt)
            if cls_by_year and cl not in cls_by_year.get(d0.year, []):
                continue
            dup = False
            for e in have:
                de = date.fromisoformat(e['date'])
                diff = abs((de - d0).days)
                same = (e['name'].strip().lower() == name.strip().lower()) if not (_wk_tokens(e['name']) and _wk_tokens(name)) else bool(_wk_tokens(e['name']) & _wk_tokens(name))
                if same and (diff <= 1 or ((e.get('approx') or approx) and diff <= 7)):
                    dup = True
                    break
            if dup:
                continue
            have.append({'date': dt, 'name': name, 'kind': kd, 'approx': approx, 'src': 'Gesamtkalender'})
            added += 1
    have.sort(key=lambda x: (x['date'], x['name']))
    jp27['wk'] = have
    return added

def check_wk_conflicts(plans, today=None):
    today = today or date.today().isoformat()
    try:
        comps = load_gk_competitions()
    except Exception as e:
        print('WK-CHECK: Gesamtkalender nicht lesbar:', e)
        return []
    hits = []
    for gid, classes in WK_CLASS_BY_GROUP.items():
        for wk in (plans.get('g:' + gid) or {}).values():
            for d in wk.get('days', []):
                dt = d.get('date')
                if not dt or dt < today:
                    continue
                evs = [(cl, e) for cl in classes for e in comps.get(cl, {}).get(dt, [])]
                if not evs:
                    continue
                ort = str(d.get('ort') or '')
                trainer = str(d.get('trainer') or '')
                times = [s.get('time') for s in d.get('sessions', []) if s.get('time')]
                low = (ort + ' ' + trainer).lower()
                if 'entf' in low or not (times or trainer):
                    continue
                ev_tokens = {w.lower() for _, e in evs for w in re.findall(r'[A-Za-zÄÖÜäöü]{4,}', e)}
                if ev_tokens & {w.lower() for w in re.findall(r'[A-Za-zÄÖÜäöü]{4,}', ort)}:
                    continue  # Ort = der Wettkampf selbst, kein Training
                hits.append((dt, gid, ort, trainer, ', '.join(times), sorted({e + ' (' + cl + ')' for cl, e in evs})))
    # Einzelplaene: WK-Klasse aus der Kaderaufstellung (Spalte 'WK-Klasse 26' fuer
    # Termine 2026, 'WK-Klasse 27' fuer 2027; 'U15 II' -> 'U15', 'AK' -> keine Jugendklasse).
    try:
        kws = openpyxl.load_workbook(KADER_FILE, data_only=True).worksheets[0]
        kader_cls = {}
        for r in kws.iter_rows(min_row=4, values_only=True):
            if r[1] and r[2]:
                def base(v):
                    m = re.match(r'(U\d+)', str(v or '').strip())
                    return m.group(1) if m else None
                kader_cls[norm_name(f'{r[1]} {r[2]}')] = {2026: base(r[3]), 2027: base(r[4])}
    except Exception as e:
        print('WK-CHECK: Kaderaufstellung nicht lesbar:', e)
        kader_cls = {}
    for key, wks in plans.items():
        if not key.startswith('a:'):
            continue
        name = key[2:]
        cls_by_year = kader_cls.get(norm_name(name))
        if not cls_by_year:
            print('WK-CHECK: keine WK-Klasse in der Kaderaufstellung fuer', name)
            continue
        for wk in (wks or {}).values():
            for d in wk.get('days', []):
                dt = d.get('date')
                if not dt or dt < today:
                    continue
                cl = cls_by_year.get(int(dt[:4]))
                evs = [(cl, e) for e in comps.get(cl, {}).get(dt, [])] if cl else []
                if not evs:
                    continue
                sess = [x for x in d.get('sessions', []) if x.get('ort') or any(c.get('items') for c in x.get('cats', []))]
                if not sess:
                    continue
                orte = ' '.join(str(x.get('ort') or '') for x in sess)
                if 'entf' in orte.lower() or 'pause' in orte.lower():
                    continue
                ev_tokens = {w.lower() for _, e in evs for w in re.findall(r'[A-Za-zÄÖÜäöü]{4,}', e)}
                if ev_tokens & {w.lower() for w in re.findall(r'[A-Za-zÄÖÜäöü]{4,}', orte)}:
                    continue
                hits.append((dt, name, orte.strip() or '(ohne Ort)', '', '', sorted({e + ' (' + c + ')' for c, e in evs})))
    for h in sorted(hits):
        print('WK-CHECK: %s %s | Training: %s %s %s | Wettkampf: %s' % (h[0], h[1], h[2], h[3], h[4], '; '.join(h[5])))
    if not hits:
        print('WK-CHECK: keine Trainings an WK-Tagen gefunden')
    return hits

# ------------------------------------------------------------ Jahresplanung --

# Bekannte kurze Phasen-Schlagworte -> normalisierte Kategorie (nur diese werden
# im Phasen-Ribbon eingefärbt; lange Freitext-Beschreibungen bleiben unfarbig
# und werden nur als Text angezeigt, statt sie zu erraten / zu erfinden).
def normalize_phase(raw):
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    low = s.lower()
    if low.startswith('max/sk') or low.startswith('max / sk'):
        return 'Max/SK'
    if low.startswith('fels + basis') or low.startswith('fels+basis'):
        return 'Fels + Basis'
    if low.startswith('frei/pause') or low.startswith('frei / pause') or low == 'pause':
        return 'Pause'
    if low.startswith('basis'):
        return 'Basis'
    if low.startswith('aufbau'):
        return 'Aufbau'
    if low.startswith('skill'):
        return 'Skill'
    if low.startswith('fels'):
        return 'Fels'
    if low.startswith('max'):
        return 'Max'
    if low == 'sk':
        return 'SK'
    if low == 'ka':
        return 'KA'
    if low == 'wk':
        return 'WK'
    return None

def get_fill_hex(cell):
    """Echte Zellfarbe (ARGB) als '#rrggbb' oder None (keine/transparente Füllung)."""
    try:
        fg = cell.fill.fgColor
        rgb = fg.rgb if fg else None
    except Exception:
        rgb = None
    if not isinstance(rgb, str) or len(rgb) != 8:
        return None
    if rgb[:2] == '00':
        return None
    return '#' + rgb[2:]

def is_red_font(cell):
    """True, wenn Floyd den Zellentext selbst rot eingefaerbt hat (Schriftfarbe
    der Zelle, nicht Zellfuellung) -- sein eigenes Signal fuer "wichtig/
    geaendert" (z.B. "entfaellt", geaenderte Uhrzeiten, Sondernotizen). Muss
    in der App genauso auffallen wie in seiner Excel-Datei."""
    try:
        c = cell.font.color if cell.font else None
        rgb = c.rgb if (c is not None and c.type == 'rgb') else None
    except Exception:
        rgb = None
    if not isinstance(rgb, str) or len(rgb) != 8:
        return False
    return rgb[-6:].upper() == 'FF0000'

def parse_jahresplanung(path):
    """Liest den echten Jahresplan (Phase/Trainingsumfang/WK-Termine Boulder+Lead/
    Fels/Schulferien/Sonstiges) aus dem Reiter 'Jahresplanung' einer Athlet:innen-
    Excel. Zeilen-Offsets variieren leicht pro Datei, daher werden sie über die
    Beschriftung in Spalte A gefunden statt über feste Zeilennummern."""
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception:
        return None
    if 'Jahresplanung' not in wb.sheetnames:
        return None
    ws = wb['Jahresplanung']

    kw_row = None
    for r in range(1, 10):
        v = ws.cell(row=r, column=1).value
        if v and str(v).strip().lower().startswith('kalenderwoche'):
            kw_row = r
            break
    if kw_row is None:
        return None
    phase_row = kw_row + 1
    umfang_row = kw_row + 2

    wk_row = None
    for r in range(umfang_row + 1, umfang_row + 8):
        v = ws.cell(row=r, column=1).value
        if v and str(v).strip().lower().startswith('wk termine'):
            wk_row = r
            break
    if wk_row is None:
        return None
    bouldern_row = wk_row
    lead_row = wk_row + 1
    fels_row = lead_row + 1
    ferien_row = fels_row + 1
    sonstiges_row = ferien_row + 1
    note_rows = list(range(umfang_row + 1, wk_row))

    title = str(ws.cell(row=1, column=3).value or '')
    m = re.search(r'(20\d{2})', title)
    start_year = int(m.group(1)) if m else date.today().year

    def cellstr(row, col):
        v = ws.cell(row=row, column=col).value
        if v is None:
            return None
        s = str(v).strip()
        return s if s and s.lower() != 'leer' else None

    # Farbe->Label-Zuordnung über ALLE Spalten vorab lernen (auch die reinen
    # Monats-Trennspalten ohne numerische KW) - Floyd trägt die Phasen-
    # Bezeichnung manchmal genau auf so einer Trennspalte ein, während die
    # Farbe sich schon auf die folgenden echten KW-Spalten fortsetzt.
    color_label_map = {}
    for c in range(3, ws.max_column + 1):
        praw = cellstr(phase_row, c)
        pnorm = normalize_phase(praw)
        pcolor = get_fill_hex(ws.cell(row=phase_row, column=c))
        if pnorm and pcolor:
            color_label_map[pcolor] = pnorm

    weeks = []
    year = start_year
    prev_kw = None
    for c in range(3, ws.max_column + 1):
        v = ws.cell(row=kw_row, column=c).value
        if isinstance(v, (int, float)):
            kw = int(v)
            if prev_kw is not None and kw < prev_kw - 5:
                year += 1
            prev_kw = kw
        else:
            # Monats-Trennspalte ohne eigene KW-Nummer: sitzt in Floyds Excel exakt
            # auf der dazwischenliegenden, sonst übersprungenen Kalenderwoche (z.B.
            # "Nov" zwischen KW43 und KW45 = KW44) - Phase/Notizen dort NICHT
            # verwerfen, sondern der errechneten KW zuordnen (04.09. Fix: vorher
            # gingen so ganze Wochen samt Phase/Notiz verloren).
            if prev_kw is None:
                continue
            year, kw = _next_iso_week(year, prev_kw)
            prev_kw = kw
        phase_raw = cellstr(phase_row, c)
        phase_color = get_fill_hex(ws.cell(row=phase_row, column=c))
        phase_norm = normalize_phase(phase_raw)
        if phase_norm and phase_color:
            color_label_map[phase_color] = phase_norm
        # Farbe nur für WIRKLICH leere Zellen (keine eigene Beschriftung)
        # von einer anderen Woche gleicher Farbe übernehmen. Steht in der
        # Zelle bereits eigener (auch unbekannter/freitextiger) Text, wird
        # der nie durch eine geratene Kurzphase ersetzt.
        if phase_raw:
            resolved_phase = phase_norm
        else:
            resolved_phase = color_label_map.get(phase_color) if phase_color else None
        umfang = cellstr(umfang_row, c)
        notes = []
        for nr in note_rows:
            label = str(ws.cell(row=nr, column=1).value or '').strip().rstrip(':') or 'Notiz'
            txt = cellstr(nr, c)
            if txt:
                notes.append({'label': label, 'text': txt})
        weeks.append({
            'year': year, 'kw': kw,
            'phase': resolved_phase,
            'phaseRaw': phase_raw,
            'phaseColor': phase_color,
            'reduziert': bool(umfang and umfang.lower().startswith('red')),
            'boulder': cellstr(bouldern_row, c),
            'lead': cellstr(lead_row, c),
            'fels': cellstr(fels_row, c),
            'ferien': cellstr(ferien_row, c),
            'sonstiges': cellstr(sonstiges_row, c),
            'notes': notes,
        })
    return weeks or None

def parse_group_jahresplanung(path):
    """Liest den echten Fokus-Verlauf (Lead/Bouldern/Speed, farbcodiert) aus dem
    Reiter 'Jahresplan <Gruppe>.xlsx'. Analog zu parse_jahresplanung, aber mit
    dem einfacheren Gruppen-Zeilenraster (nur 'Fokus'-Zeile statt 'Phase')."""
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception:
        return None
    ws = wb[wb.sheetnames[0]]

    kw_row = None
    for r in range(1, 10):
        v = ws.cell(row=r, column=1).value
        if v and str(v).strip().lower().startswith('kalenderwoche'):
            kw_row = r
            break
    if kw_row is None:
        return None

    # Es kann mehrere "Fokus..."-Zeilen geben (z.B. "Fokus Stand 08.2025" und
    # "Fokus Stand 01.2026") - die mit den meisten echten Einträgen gewinnt.
    fokus_candidates = []
    for r in range(kw_row + 1, kw_row + 5):
        v = ws.cell(row=r, column=1).value
        if v and str(v).strip().lower().startswith('fokus'):
            fokus_candidates.append(r)
    if not fokus_candidates:
        return None

    def cellstr(row, col):
        v = ws.cell(row=row, column=col).value
        if v is None:
            return None
        s = str(v).strip()
        return s if s and s.lower() != 'leer' else None

    def count_filled(r):
        return sum(1 for c in range(3, ws.max_column + 1) if cellstr(r, c))
    phase_row = max(fokus_candidates, key=count_filled)

    start_year = 2025
    for c in range(1, 10):
        v = ws.cell(row=1, column=c).value
        if v:
            m = re.search(r'(20\d{2})', str(v))
            if m:
                start_year = int(m.group(1))
                break

    # Farbe->Label über ALLE Spalten vorab lernen (auch Monats-Trennspalten
    # ohne numerische KW, auf denen das Label manchmal allein sitzt).
    color_label_map = {}
    for c in range(3, ws.max_column + 1):
        praw = cellstr(phase_row, c)
        pcolor = get_fill_hex(ws.cell(row=phase_row, column=c))
        if praw and pcolor:
            color_label_map[pcolor] = praw

    weeks = []
    year = start_year
    prev_kw = None
    for c in range(3, ws.max_column + 1):
        v = ws.cell(row=kw_row, column=c).value
        if isinstance(v, (int, float)):
            kw = int(v)
            if prev_kw is not None and kw < prev_kw - 5:
                year += 1
            prev_kw = kw
        else:
            # Monats-Trennspalte = dazwischenliegende, sonst übersprungene KW
            # (siehe parse_jahresplanung) - nicht verwerfen, sondern zuordnen.
            if prev_kw is None:
                continue
            year, kw = _next_iso_week(year, prev_kw)
            prev_kw = kw
        phase_raw = cellstr(phase_row, c)
        phase_color = get_fill_hex(ws.cell(row=phase_row, column=c))
        resolved_phase = phase_raw or (color_label_map.get(phase_color) if phase_color else None)
        weeks.append({
            'year': year, 'kw': kw,
            'phase': resolved_phase,
            'phaseRaw': phase_raw,
            'phaseColor': phase_color,
        })
    return weeks or None

# ----------------------------------------------------------------- Coaches --

COACHES_EXTRA = [
    {'n': 'Matteo', 'r': 'Coach', 'note': 'Athletik → U13/U15'},
    {'n': 'Naima', 'r': 'Coach', 'note': 'Springerin'},
]
HEADCOACHES = {'Floyd Simen', 'Mark Amann'}

def build_coaches(groups):
    seen = {}
    for g in groups:
        names = re.split(r'\s*\+\s*', g['coaches']) if g['coaches'] else []
        for n in names:
            n = n.strip()
            if not n:
                continue
            seen[n] = 'Headcoach' if n in HEADCOACHES else 'Coach'
    coaches = [{'n': n, 'r': r} for n, r in seen.items()]
    for extra in COACHES_EXTRA:
        if extra['n'] not in [c['n'] for c in coaches]:
            coaches.append({'n': extra['n'], 'r': 'Coach'})
    return coaches

# =============================================================== MAIN =====

def main():
    global DURCAT
    EXLIST_PATH = hours2027.find_latest_exercise_list(BASE) or (BASE + 'Projekt Jahresplanung/Übungssammlung Gesamt.xlsx')
    print('Uebungsliste:', os.path.relpath(EXLIST_PATH, BASE), datetime.fromtimestamp(os.path.getmtime(EXLIST_PATH)).strftime('%d.%m.%Y %H:%M'))
    DURCAT = hours2027.load_duration_catalog(EXLIST_PATH)
    print('Uebungsliste Gesamt: Dauern fuer', len(DURCAT), 'Uebungen')
    # LIVE-Modus (TP_LIVE=1): bisheriger Live-Umfang; neue Excel (2027) nur fuer die in TP_LIVE_KEYS genannten Plaene
    # (nur Einheitenplanung), ohne neuen Statistik-/Standardangaben-Nachlauf. Ohne TP_LIVE: voller Umfang (Beta).
    LIVE_MODE = os.environ.get('TP_LIVE') == '1'
    LIVE_KEYS = set(x.strip() for x in os.environ.get('TP_LIVE_KEYS', '').split(',') if x.strip())
    if LIVE_MODE:
        DURCAT = {}
        print('LIVE-MODUS: neue Excel nur fuer', sorted(LIVE_KEYS) or 'keine Plaene')
    EXHOW = {}
    DOC_BY_DATE, GROUP_NAMES = {}, {}
    ex = load_ex()
    catalog = build_catalog(ex)
    groups_kader = load_kader()
    coaches = build_coaches(groups_kader)
    bench_src = load_bench_source()

    INDIVIDUAL_FILES = {
        'Adrian Kathan': 'Adrian Kathan 26_27.xlsx',
        'Mariella Vierhauser': 'Mariella Vierhauser 26_27.xlsx',
        'Raphael Hubmann': 'Raphael Hubmann 26_27.xlsx',
        'Jakob Burtscher': 'Jakob Burtscher 26_27.xlsx',
        'Linus Pfleger': 'Linus Pfleger 26_27.xlsx',
        'Sophie Bickel': 'Sophie Bickel 26_27.xlsx',
        'Matthäus Kathan': 'Matthäus Kathan 26_27.xlsx',
        'Levi Strolz': 'Levi Strolz 26_27.xlsx',
    }
    # Individuen liegen jetzt im Unterordner "Einzelpläne/" (Floyd hat den
    # Trainingsplanung Live-Ordner neu strukturiert); resolve_file fällt bei Bedarf auf
    # den alten Wurzelpfad zurück und toleriert OneDrive-Konfliktkopien
    # (z.B. "Name 2.xlsx").
    # Alte Plaene: kuenftig unter 'Trainingspläne <Vorjahr>/' (Ordner automatisch erkannt),
    # bis dahin am bisherigen Ort direkt unter Trainingsplanung Live.
    OLDROOT = plans2027.old_root(BASE)
    def oldp(rel):
        return OLDROOT + rel if (OLDROOT and os.path.exists(BASE + OLDROOT + rel)) else rel
    INDIVIDUAL_PATHS = {
        name: resolve_file(BASE + OLDROOT + 'Einzelpläne/' + fname, BASE + 'Einzelpläne/' + fname, BASE + fname)
        for name, fname in INDIVIDUAL_FILES.items()
    }
    GROUP_FILES = {
        'U9': ('Gruppenpläne/U9/Einheitenplanung U9.xlsx', ['Einheitenplanung 26_27', 'Einheitenplanung']),
        'U11I': ('Gruppenpläne/U11 I/Einheitenplanung U11 I.xlsx', ['Einheitenplanung 26_27', 'Einheitenplanung']),
        'U11II': ('Gruppenpläne/U11 II/Einheitenplanung U11 II.xlsx', ['Einheitenplanung 26_27', 'Einheitenplanung']),
        'U13 I': ('Gruppenpläne/U13 I/Einheitenplanung U13 I.xlsx', ['Einheitenplanung 26_27', 'Einheitenplanung']),
        'U13II': ('Gruppenpläne/U13 II/Einheitenplanung U13 II.xlsx', ['Einheitenplanung 26_27', 'Einheitenplanung']),
        'U15I': ('Gruppenpläne/U15 I/EINHEITENPLANUNG U15 I.xlsx', ['Einheitenplanung 26_27', 'Einheitenplanung']),
        'U15 II': ('Gruppenpläne/U15 II/EINHEITENPLANUNG U15 II.xlsx', ['Einheitenplanung 26_27', 'Einheitenplanung']),
    }
    GROUP_JAHRESPLAN_FILES = {
        'U9': 'Gruppenpläne/U9/Jahresplan U9.xlsx',
        'U11I': 'Gruppenpläne/U11 I/Jahresplan U11 I.xlsx',
        'U11II': 'Gruppenpläne/U11 II/Jahresplan U11 II.xlsx',
        'U13 I': 'Gruppenpläne/U13 I/Jahresplan U13 I.xlsx',
        'U13II': 'Gruppenpläne/U13 II/Jahresplan U13 II.xlsx',
        'U15I': 'Gruppenpläne/U15 I/Jahresplanung U15.xlsx',
        'U15 II': 'Gruppenpläne/U15 II/Jahresplanung U15.xlsx',
    }

    GROUP_FILES = {g: (oldp(r), sh) for g, (r, sh) in GROUP_FILES.items()}
    GROUP_JAHRESPLAN_FILES = {g: oldp(r) for g, r in GROUP_JAHRESPLAN_FILES.items()}

    PLANS = {}
    WEEKS_BY_ATHLETE = {}
    CATS_BY_ATHLETE = {}
    BENCH = {}
    SOURCE_INFO = {}
    JAHRESPLAN = {}
    JAHRESPLAN_SOURCE = {}
    JAHRESPLAN_GROUP = {}
    JAHRESPLAN_GROUP_SOURCE = {}
    SEASON_STATS = {'25/26': {}, '26/27': {}}

    # Trainingsdoku (Forms) - einmal für alle Athlet:innen laden, gegen die
    # komplette Kaderliste (aus load_kader()) matchen. Kein Erfinden: Namen,
    # die nicht zugeordnet werden können, landen in DOKU_UNMATCHED statt
    # stillschweigend zu verschwinden.
    ALL_ROSTER_NAMES = sorted(set(a['n'] for g in groups_kader for a in g['athletes']))
    FORMS_BY_ATHLETE, DOKU_UNMATCHED = load_forms_doku(BASE + 'Trainingsdoku KVV.xlsx', ALL_ROSTER_NAMES)
    BENCH_FORMS_BY_ATHLETE, BENCH_UNMATCHED = load_bench_source_forms(BASE + 'Benchmark Update.xlsx', ALL_ROSTER_NAMES)
    TEST_BY_ATHLETE = load_testungen(ALL_ROSTER_NAMES)
    ROUTEN, ROUTEN_UNMATCHED = load_routen(BASE, ALL_ROSTER_NAMES)
    if ROUTEN is None:
        ROUTEN = []
    print('routen: %d Eintraege; nicht zugeordnet: %s' % (len(ROUTEN), ROUTEN_UNMATCHED))

    for name, fname in INDIVIDUAL_FILES.items():
        fpath = INDIVIDUAL_PATHS[name]
        cats_counter = {}
        weeks, weeks_out, doku_stats = parse_individual(
            fpath, name, catalog, ex, cats_counter, forms_records=FORMS_BY_ATHLETE.get(name))
        PLANS['a:' + name] = weeks
        WEEKS_BY_ATHLETE[name] = weeks_out
        CATS_BY_ATHLETE['a:' + name] = cats_counter
        SOURCE_INFO['a:' + name] = 'Einheitenplanung 26_27 · ' + os.path.basename(fpath)
        aufbau_n = count_aufbau_sessions(weeks)
        b = build_bench_for(name, BENCH_FORMS_BY_ATHLETE.get(name),
                             bench_src if name == 'Adrian Kathan' else None, aufbau_count=(aufbau_n or None),
                             test_vals=TEST_BY_ATHLETE.get(name))
        if b:
            BENCH[name] = b
        jp = parse_jahresplanung(fpath)
        if jp:
            JAHRESPLAN[name] = jp
            JAHRESPLAN_SOURCE[name] = 'Jahresplanung · ' + os.path.basename(fpath)
        ss = parse_season_individual(fpath)
        if ss:
            SEASON_STATS['25/26']['a:' + name] = ss
        # Saison 26/27: direkt aus den bereits geparsten Einheitenplanung-26_27-Daten
        # (parse_season_individual liest das alte alte Schema und ist für 26/27 nicht gültig)
        if cats_counter or weeks_out:
            SEASON_STATS['26/27']['a:' + name] = {
                'catCounts': [{'name': c, 'count': cats_counter.get(c, 0)} for c in CAT_ORDER],
                'weeks': weeks_out,
                'sheet': 'Einheitenplanung 26_27',
                'doku': doku_stats,
                'wallDays': count_wall_days_from_weeks(weeks, SEASON_WEEKS_2627),
            }
            # Trainingsdoku-Abgabequote auch fuer Einzelplaene (Floyd, 01.10.2026)
            q_end = date.today().isoformat()
            q_wall = count_planned_days_in_range(weeks, DOKU_QUOTE_START, q_end)
            SEASON_STATS['26/27']['a:' + name]['athleteDoku'] = aggregate_group_athlete_doku([name], FORMS_BY_ATHLETE, q_wall, DOKU_QUOTE_START, q_end)
            SEASON_STATS['26/27']['a:' + name]['dokuQuote'] = {'from': DOKU_QUOTE_START, 'to': q_end, 'wallDays': q_wall, 'basis': 'planned'}

    for gid, (relpath, sheet_cands) in GROUP_FILES.items():
        cats_counter = {}
        weeks, sheetname = parse_group(BASE + relpath, sheet_cands, catalog, ex, cats_counter)
        PLANS['g:' + gid] = weeks
        CATS_BY_ATHLETE['g:' + gid] = cats_counter
        SOURCE_INFO['g:' + gid] = f'{sheetname or "?"} · {relpath.split("/")[-1]}'
        ss = parse_season_group(BASE + relpath, SEASON_WEEKS)
        if ss:
            SEASON_STATS['25/26']['g:' + gid] = ss
        # Gruppen-Doku (26/27 = aktuelle/laufende Saison): Motivation/Trainingsdauer/Load
        # über alle Athlet:innen der Gruppe, aus allen Forms-Antworten - bewusst NICHT
        # auf SEASON_WEEKS_2627 (KW38+) gefiltert, da Live-Doku (wie bei den Einzelplänen)
        # unabhängig vom Kalender-Saisonstart gezählt wird (sonst fehlen z.B. Testeinträge
        # von vor KW38 komplett, obwohl sie real und aktuell sind).
        group_names = [a['n'] for a in next((g['athletes'] for g in groups_kader if g['id'] == gid), [])]
        forms_2627 = {n: FORMS_BY_ATHLETE[n] for n in group_names if FORMS_BY_ATHLETE.get(n)}
        group_doku_season = aggregate_group_doku_season(group_names, forms_2627)
        _per = {}
        for _n, _recs in forms_2627.items():
            for _r in _recs:
                if _r.get('date') and _r.get('dur') is not None:
                    _per.setdefault(_r['date'], {}).setdefault(_n, 0.0)
                    _per[_r['date']][_n] += _r['dur']
        doc_by_date = {d: sum(v.values()) / len(v) for d, v in _per.items()}
        DOC_BY_DATE[gid] = doc_by_date; GROUP_NAMES[gid] = group_names
        ss27 = build_group_season_stats_from_weeks(weeks, SEASON_WEEKS_2627, sheetname or 'Einheitenplanung 26_27', doc_by_date, gid)
        group_doku_weeks = aggregate_group_doku_weeks(group_names, forms_2627)
        # Pro-Athlet:in Doku-Abgabequote (Balken im Statistik-Tab): Doku-Tage
        # im Verhaeltnis zu den Tagen mit Training an der Wand der Gruppe.
        # Ausdruecklich nur fuer U15 I und U15 II (Floyds Vorgabe, 30.09.26) -
        # bewusst nicht generisch fuer alle Gruppen.
        ATHLETE_DOKU_GROUPS = ('U15I', 'U15 II')
        quote_end = date.today().isoformat()
        quote_wall_days = count_wall_days_in_range(weeks, DOKU_QUOTE_START, quote_end) if gid in ATHLETE_DOKU_GROUPS else 0
        athlete_doku = aggregate_group_athlete_doku(group_names, FORMS_BY_ATHLETE, quote_wall_days, DOKU_QUOTE_START, quote_end) if gid in ATHLETE_DOKU_GROUPS else None
        if ss27:
            for _d in ss27.get('dash', []):
                _d['load'] = (group_doku_weeks.get((_d['year'], _d['kw'])) or {}).get('avgLoad')
            ss27['doku'] = group_doku_season
            ss27['athleteDoku'] = athlete_doku
            ss27['dokuQuote'] = {'from': DOKU_QUOTE_START, 'to': quote_end, 'wallDays': quote_wall_days, 'basis': 'wall'} if athlete_doku is not None else None
            SEASON_STATS['26/27']['g:' + gid] = ss27
        elif group_doku_season:
            SEASON_STATS['26/27']['g:' + gid] = {
                'catCounts': [{'name': c, 'count': cats_counter.get(c, 0)} for c in CAT_ORDER],
                'weeks': [], 'sheet': sheetname or 'Einheitenplanung 26_27', 'doku': group_doku_season,
                'wallDays': 0, 'athleteDoku': athlete_doku,
            }
        for wk_key, wk_entry in weeks.items():
            yk = (wk_entry.get('year'), wk_entry.get('kw'))
            wk_entry['doku'] = group_doku_weeks.get(yk)
        jp_path = GROUP_JAHRESPLAN_FILES.get(gid)
        if jp_path:
            jpg = parse_group_jahresplanung(BASE + jp_path)
            if jpg:
                JAHRESPLAN_GROUP[gid] = jpg
                JAHRESPLAN_GROUP_SOURCE[gid] = 'Jahresplan · ' + jp_path.split('/')[-1]

    # ---- Neue Jahrespläne 2027 (eine Excel je Athlet:in/Gruppe; nur gelesen, nie geschrieben) ----
    # Pfade/Policy: build/plans2027_config.json. Jahresplan (Zeitstrahl) kommt aus der neuen Excel,
    # die Einheitenplanung wird je nach Policy mit den bisherigen Plänen zusammengeführt.
    P27 = plans2027.load_config()
    JAHRESPLAN2027 = {}
    PLANS2027_INFO = {}
    def _mk27(text, red):
        return {'ex': text, 'match': fuzzy_match(text, catalog, ex), 'explicitTime': extract_explicit_time(text), 'red': red}
    P27_TARGETS = [('a:' + n, n, n) for n in INDIVIDUAL_FILES] + [
        ('g:U9', 'U9', 'U9'), ('g:U11I', 'U11 I', 'U11I'), ('g:U11II', 'U11 II', 'U11II'),
        ('g:U13 I', 'U13 I', 'U13 I'), ('g:U13II', 'U13 II', 'U13II'),
        ('g:U15I', 'U15 I', 'U15I'), ('g:U15 II', 'U15 II', 'U15 II'),
        ('g:SPOGY Gruppe', 'SPOGY-Gruppe', 'SPOGY Gruppe'),
    ]
    for key27, fname27, gid27 in P27_TARGETS:
        if LIVE_MODE and key27 not in LIVE_KEYS:
            continue
        f27 = plans2027.resolve_plan_file(BASE, fname27, P27)
        if not f27:
            PLANS2027_INFO[key27] = {'file': None}
            continue
        jp27 = plans2027.parse_jahresplanung(f27, P27)
        info27 = {'file': os.path.relpath(f27, BASE), 'policy': P27['einheiten_policy']}
        if jp27 and not LIVE_MODE:
            if key27.startswith('g:') and gid27 in WK_CLASS_BY_GROUP:
                try:
                    _gk = _GK_EVENTS if '_GK_EVENTS' in globals() else globals().setdefault('_GK_EVENTS', load_gk_events())
                    import copy as _cp
                    _t = _cp.deepcopy(jp27)
                    _n = add_gk_regional(_t, gid27, _gk, b1_classes(f27))
                    if os.environ.get('TP_GK') == '1':   # Floyd 25.11.2026: App folgt nur den WK im Plan; Gesamtkalender nur Pruefung
                        jp27['wk'] = _t['wk']
                    print('GK-Wettkaempfe', key27, '(nur Pruefung) laut Gesamtkalender fehlen im Plan:', _n, b1_classes(f27), [e['date'][5:] + ' ' + e['name'][:30] for e in _t['wk'] if e.get('src')])
                except Exception as _e:
                    print('GK-Wettkaempfe nicht lesbar:', _e)
            JAHRESPLAN2027[key27] = jp27
            legacy27 = plans2027.legacy_phase_weeks(jp27)
            src27 = 'Jahresplanung 2027 · ' + os.path.basename(f27)
            if key27.startswith('a:'):
                JAHRESPLAN[gid27] = legacy27
                JAHRESPLAN_SOURCE[gid27] = src27
            else:
                JAHRESPLAN_GROUP[gid27] = legacy27
                JAHRESPLAN_GROUP_SOURCE[gid27] = src27
        if (key27.startswith('a:') or key27.startswith('g:')) and not LIVE_MODE:
            # Einzelathleten UND Gruppen (Struktur ab 16.11.2026): Einheit aus 'Trainingsplanung' + 'Notizen' + Google-Kalender
            _bd = os.path.dirname(os.path.abspath(__file__))
            if key27.startswith('a:'):
                _ekal = plans_einzel.load_calendar(os.path.join(_bd, 'einzel_kalender.json'))
            else:
                _ekal = (plans_einzel.load_calendar(os.path.join(_bd, 'gruppen_kalender.json')) or {}).get(fname27, {})
            _disc = None
            if key27.startswith('g:'):   # Gruppen: Disziplin je Tag laut Google Kalender (build/ort_kalender.json)
                try:
                    _disc = json.load(open(os.path.join(_bd, 'ort_kalender.json'), encoding='utf-8')).get(gid27)
                except Exception:
                    _disc = None
            _nw = plans_einzel.compose(f27, _mk27, _ekal, pause=key27.startswith('a:'), disc=_disc)
            _tg = PLANS.setdefault(key27, {})
            for _wk, _w in _nw.items():
                _old = _tg.get(_wk)
                if _old and _old.get('days'):
                    _od = {d['date']: d for d in _old['days']}
                    for i, d in enumerate(_w['days']):
                        if d['date'] < plans_einzel.START_DATE.isoformat() and d['date'] in _od:
                            _w['days'][i] = _od[d['date']]
                        elif d['date'] in _od:
                            _o = _od[d['date']]
                            if _o.get('doku') and not d.get('doku'):
                                d['doku'] = _o['doku']
                            # Vergangene Tage ohne Inhalt in 'Trainingsplanung': bisherigen Inhalt behalten (Zeit/Ort/Trainer neu)
                            _has = lambda x: any(c['items'] for s in x.get('sessions', []) for c in s['cats'] if c['name'] in ('Technik/Taktik', 'Physis Klettern', 'Aufwärmen'))
                            if d['date'] < date.today().isoformat() and not _has(d) and _has(_o):
                                _ns = d['sessions']
                                d['sessions'] = _o['sessions']
                                for _i, _s in enumerate(d['sessions']):
                                    if _i < len(_ns):
                                        for _k in ('time', 'end', 'dur', 'trainer'):
                                            if _ns[_i].get(_k):
                                                _s[_k] = _ns[_i][_k]
                _tg[_wk] = _w
            # Tage ab START_DATE in Wochen, die die neue Struktur nicht mehr enthaelt, leeren
            for _wk, _w in list(_tg.items()):
                if _wk in _nw:
                    continue
                for d in _w.get('days', []):
                    if d['date'] >= plans_einzel.START_DATE.isoformat() and d.get('sessions'):
                        d['sessions'] = []; d['sonstiges'] = None; d['ort'] = None
                        for k in ('zeit', 'trainer', 'ortType'):
                            d.pop(k, None)
            info27['merge'] = {'neu_aus_trainingsplanung': len(_nw)}
            info27['weeksWithContent'] = len(_nw)
        elif P27['einheiten_policy'] != 'off':
            new_weeks27 = plans2027.parse_einheitenplanung(f27, _mk27)
            if new_weeks27:
                target27 = PLANS.setdefault(key27, {})
                info27['merge'] = plans2027.merge_weeks(target27, new_weeks27, P27['einheiten_policy'])
                info27['weeksWithContent'] = len(new_weeks27)
        PLANS2027_INFO[key27] = info27
    # Ort-Farben (Bouldern=Blau, Lead=Gruen) laut Google Kalender "KVV Gesamt" (build/ort_kalender.json,
    # wird bei "aktualisiere" aus dem Kalender neu erzeugt); Kalender gilt vor Excel-Farbe.
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ort_kalender.json'), encoding='utf-8') as _f:
            _ORTCAL = json.load(_f)
    except Exception:
        _ORTCAL = {}
    _ortn = 0
    for _gid, _dm in _ORTCAL.items():
        for _wk in (PLANS.get('g:' + _gid) or {}).values():
            for _d in _wk.get('days', []):
                if _d.get('date') in _dm:
                    _d['ortType'] = _dm[_d['date']]
                    _ortn += 1
    print('ort_kalender: %d Tage gefaerbt' % _ortn)
    print('plans2027:', {k: (v.get('file') and (v.get('merge') or 'nur Jahresplan')) for k, v in PLANS2027_INFO.items()})

    # Missing sources -> explicit empty markers (kein Erfinden)
    for missing in ['Levi Strolz']:
        if ('a:' + missing) not in PLANS:
            PLANS['a:' + missing] = {}
            SOURCE_INFO['a:' + missing] = 'Keine Excel-Datei im Trainingsplanung Live-Ordner hinterlegt'
    if 'g:SPOGY Gruppe' not in PLANS:
        PLANS['g:SPOGY Gruppe'] = {}
        SOURCE_INFO['g:SPOGY Gruppe'] = 'Keine Gruppen-Excel für SPOGY im Trainingsplanung Live-Ordner hinterlegt (Athlet:innen haben Einzelpläne)'

    if not LIVE_MODE:
        # ---- Standardangaben + Kurzbeschreibung je Uebung aus "Uebungssammlung Gesamt" (Floyd, 02.11.2026) ----
        EXCAT = hours2027.load_exercise_catalog(EXLIST_PATH)
        EXHOW = {}
        _std_hit = _std_all = 0
        for _k, _wks in PLANS.items():
            for _wk in (_wks.values() if isinstance(_wks, dict) else []):
                for _day in _wk.get('days', []):
                    for _se in _day.get('sessions', []):
                        for _c in _se.get('cats', []):
                            for _it in _c.get('items', []):
                                _std_all += 1
                                _e = hours2027.find_entry(_it.get('ex'), EXCAT)
                                if _e:
                                    _std_hit += 1
                                    _key = hours2027.norm(_e['name'])
                                    _it['match'] = {'name': _e['name'], 'min': _e['min'], 'sets': _e['sets'], 'vol': _e['vol'], 'pause': _e['pause']}
                                    _it['sx'] = _key
                                    if _e['how']:
                                        EXHOW[_key] = _e['how']
                                else:
                                    _it['match'] = None
                                    _it.pop('sx', None)
        import std_week
        print('Standardwoche-Dauer (Fallback):', std_week.apply(PLANS, hours2027.parse_dauer), 'Inhalte')
        print('Gesamte Trainingszeit (Kalender/Standardwoche):', std_week.apply_total(PLANS), 'Tage')
        print('Standardangaben aus Uebungssammlung Gesamt:', _std_hit, 'von', _std_all, 'Inhalten gefunden;', len(EXHOW), 'Kurzbeschreibungen')

        # ---- Exakte Stunden (Floyd, 02.11.2026): nach dem Merge ueber ALLE Plaene neu berechnen ----
        # Doku der Einheit > Floyds eigene Zeit > Summe der Inhalte mit Durchschnittszeiten aus der Uebungsliste Gesamt.
        today_iso = date.today().isoformat()
        kz = load_kalender_zeiten() or {}
        HOURS_MISSING.clear()
        for _k, _wks in PLANS.items():
            for _wk in (_wks.values() if isinstance(_wks, dict) else []):
                for _day in _wk.get('days', []):
                    if _day.get('sessions'):
                        if _k.startswith('g:'):
                            _h = hours2027.group_day(_day, DURCAT, None, ((kz.get('stunden', {}).get(_day.get('date'), {}) or {}).get(_k[2:])), None)['h']
                        else:
                            _h = round(sum(hours2027.session_planned(_s, DURCAT)[0] for _s in _day['sessions']), 2)
                        _day['planH'] = _h if _h else None
        S27 = SEASON_STATS['26/27']
        for name in INDIVIDUAL_FILES:
            key = 'a:' + name
            wks = PLANS.get(key) or {}
            if not wks:
                continue
            ss = S27.get(key)
            if ss is None:
                ss = {'catCounts': [], 'weeks': [], 'sheet': 'Einheitenplanung 26_27', 'doku': None, 'wallDays': 0}
                S27[key] = ss
            idx = {(w['year'], w['kw']): w for w in ss['weeks']}
            cat_cnt = {c: 0 for c in CAT_ORDER}
            sum_eff = sum_dok = sum_plan = 0.0; past_days = 0
            for wk in wks.values():
                yk = (wk.get('year'), wk.get('kw'))
                if yk not in SEASON_WEEKS_2627:
                    continue
                tot = dok = plan = wk_total = 0.0; pdays = 0; plan_days = 0
                for day in wk.get('days', []):
                    d = day.get('date')
                    past = bool(d and d <= today_iso)
                    r = hours2027.individual_day(day, DURCAT, HOURS_MISSING if past else None)
                    wk_total += r['h']
                    if day.get('sessions'):
                        plan_days += 1
                        for se in day['sessions']:
                            for c in se.get('cats', []):
                                cat_cnt[c['name']] = cat_cnt.get(c['name'], 0) + len(c.get('items') or [])
                    if past and (day.get('sessions') or r['dok'] > 0):
                        tot += r['h']; dok += r['dok']; plan += r['plan']
                        if day.get('sessions'): pdays += 1
                e = idx.get(yk)
                if e is None:
                    e = {'year': yk[0], 'kw': yk[1], 'load': 0, 'hrs': 0, 'rpe': None, 'mot': None, 'eb': None, 'fit': None,
                         'umPct': None, 'days': 0}
                    ss['weeks'].append(e); idx[yk] = e
                e.update({'planDays': plan_days, 'planDaysPast': pdays, 'hrsEff': round(tot, 2), 'hrsDok': round(dok, 2),
                          'hrsPlan': round(plan, 2), 'hrsWeekTotal': round(wk_total, 2), 'wallDays': count_wall_days_from_weeks([wk])})
                sum_eff += tot; sum_dok += dok; sum_plan += plan; past_days += pdays
            ss['weeks'].sort(key=lambda w: (w['year'], w['kw']))
            ss['catCounts'] = [{'name': c, 'count': cat_cnt.get(c, 0)} for c in CAT_ORDER]
            dk = ss.get('doku')
            if dk is None and sum_eff > 0:
                dk = {'hrsSaison': None, 'dokuDays': 0, 'loadSaison': None, 'avgLoad': None, 'avgMotivation': None,
                      'avgErschoepfungBeginn': None, 'avgFitness': None, 'pctUmsetzung': None}
            if dk is not None:
                dk['hrsSaison'] = round(sum_eff, 2)
                dk['hrsDok'] = round(sum_dok, 2); dk['hrsPlan'] = round(sum_plan, 2); dk['planDaysSaison'] = past_days
                ss['doku'] = dk
            ss['wallDays'] = count_wall_days_from_weeks(wks, SEASON_WEEKS_2627)
            q_wall = count_planned_days_in_range(wks, DOKU_QUOTE_START, today_iso)
            ss['athleteDoku'] = aggregate_group_athlete_doku([name], FORMS_BY_ATHLETE, q_wall, DOKU_QUOTE_START, today_iso)
            ss['dokuQuote'] = {'from': DOKU_QUOTE_START, 'to': today_iso, 'wallDays': q_wall, 'basis': 'planned'}
        for gid in GROUP_FILES:
            key = 'g:' + gid
            old = S27.get(key)
            if not old or 'dash' not in old or gid not in DOC_BY_DATE:
                continue
            new = build_group_season_stats_from_weeks(PLANS[key], SEASON_WEEKS_2627, old.get('sheet'), DOC_BY_DATE[gid], gid)
            if not new:
                continue
            loads = {(d['year'], d['kw']): d.get('load') for d in old.get('dash', [])}
            for d in new['dash']:
                d['load'] = loads.get((d['year'], d['kw']))
            for k in ('catCounts', 'dash', 'trainingDays', 'estHours', 'hrsSaison', 'hrsDok', 'hrsKalender', 'hrsZeit', 'hrsInhalt', 'hrsFallback', 'wallDays'):
                old[k] = new[k]
            if old.get('dokuQuote'):
                qw = count_wall_days_in_range(PLANS[key], DOKU_QUOTE_START, today_iso)
                old['athleteDoku'] = aggregate_group_athlete_doku(GROUP_NAMES[gid], FORMS_BY_ATHLETE, qw, DOKU_QUOTE_START, today_iso)
                old['dokuQuote'] = {'from': DOKU_QUOTE_START, 'to': today_iso, 'wallDays': qw, 'basis': 'wall'}
        _miss = sorted(HOURS_MISSING.items(), key=lambda x: -x[1])
        print('Inhalte OHNE Dauer in der Uebungsliste (zaehlen 0 h):', len(_miss), 'verschiedene,', sum(v for _, v in _miss), 'Vorkommen')
        print('  Top:', _miss[:30])
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'hours_missing.json'), 'w', encoding='utf-8') as f:
                json.dump(_miss, f, ensure_ascii=False)
        except Exception:
            pass

    # Gesamtkalender: nur Pruefgrundlage, nicht mehr in der App angezeigt (Floyd, 02.10.2026)
    check_wk_conflicts(PLANS)
    gk = {}

    data = {
        'GENERATED': datetime.now().strftime('%d.%m.%Y, %H:%M'),
        'GROUPS': groups_kader,
        'COACHES': coaches,
        'EX': ex,
        'PLANS': PLANS,
        'EXHOW': EXHOW,
        'CATS_BY_VIEW': {k: [{'name': c, 'count': v.get(c, 0)} for c in CAT_ORDER] for k, v in CATS_BY_ATHLETE.items()},
        'WEEKS_BY_ATHLETE': WEEKS_BY_ATHLETE,
        'BENCH': BENCH,
        'ROUTEN': ROUTEN,
        'GK': gk,
        'SOURCE_INFO': SOURCE_INFO,
        'JAHRESPLAN': JAHRESPLAN,
        'JAHRESPLAN_SOURCE': JAHRESPLAN_SOURCE,
        'JAHRESPLAN_GROUP': JAHRESPLAN_GROUP,
        'JAHRESPLAN_GROUP_SOURCE': JAHRESPLAN_GROUP_SOURCE,
        'JAHRESPLAN2027': JAHRESPLAN2027,
        'PLANS2027_INFO': PLANS2027_INFO,
        'SEASON_STATS': SEASON_STATS,
        'SEASON_LABEL': SEASON_LABEL,
        'SEASONS': SEASONS,
        'DOKU': (_DOKU := build_doku_by_day(FORMS_BY_ATHLETE)),
        'LOADW': build_load_weeks(PLANS, SEASON_STATS, _DOKU),
        'DOKU_START': DOKU_QUOTE_START,
    }

    js = 'window.TPDATA = ' + json.dumps(data, ensure_ascii=False, default=str) + ';\n'
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write(js)
    print('wrote', OUT, len(js), 'bytes')
    print('athletes with plans:', {k: len(v) for k, v in PLANS.items() if k.startswith('a:')})
    print('groups with plans:', {k: len(v) for k, v in PLANS.items() if k.startswith('g:')})
    print('bench:', list(BENCH.keys()))
    print('doku: athletes with forms-daten:', sorted(FORMS_BY_ATHLETE.keys()))
    if DOKU_UNMATCHED:
        print('doku: NICHT zugeordnete Namen in Trainingsdoku KVV.xlsx:', DOKU_UNMATCHED)

if __name__ == '__main__':
    main()
