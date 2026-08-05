"""
fix_sites.py — Corrige les entrées malformées dans sites.json.
Lance : python fix_sites.py
"""
import json
import re
from pathlib import Path

SITES_FILE = Path(__file__).parent / 'sites.json'

data = json.loads(SITES_FILE.read_text(encoding='utf-8'))
sites = data.get('sites', [])

fixed = 0
removed = 0
kept = []

for s in sites:
    # Fix hostname manquant
    if not s.get('hostname'):
        url = s.get('url', '')
        m = re.sub(r'^https?://', '', url).split('/')[0]
        if m and '.' in m:
            s['hostname'] = m
        else:
            removed += 1
            continue

    # Fix URL malformée
    url = s.get('url', '')
    if not url.startswith('http'):
        s['url'] = f"https://{s['hostname']}"
        fixed += 1

    # Fix categories : doit être une liste de strings
    cats = s.get('categories', [])
    if isinstance(cats, str):
        s['categories'] = [cats] if cats else []
        fixed += 1
    elif not isinstance(cats, list):
        s['categories'] = []
        fixed += 1
    else:
        # Filtre les valeurs non-string dans la liste
        s['categories'] = [c for c in cats if isinstance(c, str)]

    # Fix keywords : doit être une liste de strings
    kw = s.get('keywords', [])
    if isinstance(kw, str):
        s['keywords'] = [kw] if kw else []
        fixed += 1
    elif not isinstance(kw, list):
        s['keywords'] = []
        fixed += 1
    else:
        s['keywords'] = [k for k in kw if isinstance(k, str)]

    # Fix score : doit être un nombre
    score = s.get('score', 0)
    if not isinstance(score, (int, float)):
        s['score'] = 0
        fixed += 1

    kept.append(s)

data['sites'] = kept
SITES_FILE.write_text(
    json.dumps(data, indent=2, ensure_ascii=True),
    encoding='utf-8'
)

print(f'Sites traites  : {len(sites)}')
print(f'Sites gardes   : {len(kept)}')
print(f'Sites supprimes: {removed}')
print(f'Champs corriges: {fixed}')
print('sites.json sauvegarde.')