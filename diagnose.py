"""
diagnose.py — Vérifie combien de sites de la queue sont dans sites.json.
Lance : python diagnose.py
"""
import json
from pathlib import Path
from urllib.parse import urlparse

SITES_FILE = Path(__file__).parent / 'sites.json'
QUEUE_FILE = Path(__file__).parent / 'discovery_queue.json'

with open(SITES_FILE, encoding='utf-8') as f:
    data = json.load(f)
with open(QUEUE_FILE, encoding='utf-8') as f:
    queue = json.load(f)

# Hosts dans sites.json
known = set()
for s in data.get('sites', []):
    h = urlparse(s['url']).hostname or urlparse(s['url']).netloc
    if h:
        known.add(h)

print(f"sites.json     : {len(known)} hosts")
print(f"Queue          : {len(queue)} entries")

# Combien de la queue sont dans sites.json
in_sites = [e for e in queue if e['hostname'] in known]
not_in   = [e for e in queue if e['hostname'] not in known]

print(f"Queue ∩ sites  : {len(in_sites)} (seront appliqués)")
print(f"Queue - sites  : {len(not_in)} (manquants dans sites.json)")

if not_in:
    print(f"\nExemples manquants :")
    for e in not_in[:10]:
        print(f"  ✗ {e['hostname']}")

if in_sites:
    print(f"\nExemples présents :")
    for e in in_sites[:10]:
        print(f"  ✓ {e['hostname']}")