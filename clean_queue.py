"""
clean_queue.py — Inspecte et nettoie discovery_queue.json.
Garde uniquement les sites avec des signaux immobiliers.
Lance : python clean_queue.py
"""
import json
import re
from pathlib import Path

QUEUE_FILE = Path(__file__).parent / 'discovery_queue.json'

REALESTATE_SIGNALS = frozenset("""
    real estate realestate property properties immobilier immobilien
    immobiliare inmobiliaria condo condominium apartment apartments
    appartement appartements wohnung wohnungen housing homes home
    rental rentals rent loyer lease leasing mortgage hypotheque
    hypothek ipoteca hipoteca reit broker courtier makler agente
    realtor mls listing listings cbre jll cushman savills knight
    residential commercial office retail warehouse industrial
    landlord tenant locataire locatario miete affitto alquiler
    building buildings tower towers plaza centre center mall
    development developer promoteur promotor bautraeger invest
    investment fund fonds foncier fonciere fondi fondos
    sqft sqm bedroom bathroom studio penthouse villa chalet
    maison house townhouse duplex triplex foreclosure auction
    valuation appraisal realty fudosan sumai chintai bukken
    mansion jutaku tochi jisho
""".split())

def is_realestate(entry):
    hostname = entry.get('hostname', '')
    title = entry.get('title', '').lower()
    keywords = [k.lower() for k in entry.get('keywords', [])]

    host_tokens = set(re.split(r'[\.\-_]', hostname.lower()))
    kw_set = set(keywords)
    title_tokens = set(title.split())
    combined = host_tokens | kw_set | title_tokens

    return bool(combined & REALESTATE_SIGNALS)

def main():
    if not QUEUE_FILE.exists():
        print("discovery_queue.json introuvable.")
        return

    with open(QUEUE_FILE, encoding='utf-8') as f:
        queue = json.load(f)

    print(f"Queue actuelle : {len(queue)} sites\n")

    kept = []
    removed = []
    for entry in queue:
        if is_realestate(entry):
            kept.append(entry)
        else:
            removed.append(entry['hostname'])

    print(f"✅ Gardés  : {len(kept)}")
    print(f"❌ Supprimés : {len(removed)}")

    if removed:
        print(f"\nSites supprimés (off-topic) :")
        for h in removed[:30]:
            print(f"  - {h}")
        if len(removed) > 30:
            print(f"  ... et {len(removed)-30} autres")

    print(f"\nSites conservés (immobilier) :")
    for e in kept[:20]:
        print(f"  ✓ {e['hostname']} | {e.get('title','')[:50]}")
    if len(kept) > 20:
        print(f"  ... et {len(kept)-20} autres")

    confirm = input(f"\nSauvegarder la queue nettoyée ({len(kept)} sites) ? [o/N] ")
    if confirm.lower() == 'o':
        with open(QUEUE_FILE, 'w', encoding='utf-8') as f:
            json.dump(kept, f, indent=2, ensure_ascii=False)
        print(f"✅ Queue sauvegardée avec {len(kept)} sites.")
        print("\nRelance ensuite :")
        print("  python discovery.py batch")
    else:
        print("Annulé, rien n'a été modifié.")

if __name__ == '__main__':
    main()