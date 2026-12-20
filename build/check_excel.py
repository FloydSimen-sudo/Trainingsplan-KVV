#!/usr/bin/env python3
"""Vor jedem Build: alle Plan-Excel muessen lesbar sein (OneDrive 'nur in der Cloud' liefert sonst leere Plaene). Exit 1 bei Fehler."""
import glob, os, sys, openpyxl
base = os.path.join(os.path.expanduser('~'), 'mnt', 'Trainingsplanung Live', 'Trainingspläne 2027')
bad = []
for f in sorted(glob.glob(os.path.join(base, '*', '*.xlsx'))):
    if os.path.basename(f).startswith('~'): continue
    try: openpyxl.load_workbook(f, read_only=True).close()
    except Exception as e: bad.append(os.path.relpath(f, base))
if bad:
    print('NICHT LESBAR (OneDrive nur in der Cloud?):', ', '.join(bad)); sys.exit(1)
print('Excel-Check ok')
