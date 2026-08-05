"""
refresh_keywords.py — Force le recalcul des keywords TF-IDF pour les 101 sites whitelistés.
Lance : python refresh_keywords.py
"""
import json
import sys
import time
from pathlib import Path

# Ajoute le dossier courant au path pour importer discovery
sys.path.insert(0, str(Path(__file__).parent))
import discovery

SITES_FILE = Path(__file__).parent / 'sites.json'

def main():
    data = json.loads(SITES_FILE.read_text(encoding='utf-8'))
    sites = data.get('sites', [])

    total = len(sites)
    updated = 0
    no_data = 0

    print(f"Refresh keywords pour {total} sites...\n")

    for i, site in enumerate(sites):
        hostname = site.get('hostname') or ''
        if not hostname:
            # Essaie d'extraire depuis l'url
            from urllib.parse import urlparse
            hostname = urlparse(site.get('url', '')).hostname or ''
        if not hostname:
            continue

        print(f"[{i+1:>3}/{total}] {hostname}", end=" ... ", flush=True)

        try:
            keywords_scored = discovery.extract_keywords_tfidf(hostname)
            keywords = [kw for kw, _ in keywords_scored]

            if keywords:
                site['keywords'] = keywords
                # Assure que hostname est bien dans l'entrée
                site['hostname'] = hostname
                updated += 1
                print(f"✓ {len(keywords)} keywords: {', '.join(keywords[:5])}")
            else:
                no_data += 1
                print("⚠ aucun keyword (site pas encore crawlé par YaCy)")
        except Exception as e:
            no_data += 1
            print(f"✗ {e}")

        # Petite pause pour ne pas surcharger Solr
        time.sleep(0.2)

    # Sauvegarde
    data['sites'] = sites
    SITES_FILE.write_text(
        json.dumps(data, indent=2, ensure_ascii=True),
        encoding='utf-8'
    )

    print(f"\n✅ {updated} sites mis à jour avec keywords")
    print(f"⚠  {no_data} sites sans données (pas encore crawlés)")
    if no_data > 0:
        print("\nPour les sites sans keywords, attend que YaCy les crawle et relance ce script.")

if __name__ == '__main__':
    main()