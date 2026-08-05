"""
scrape_keywords.py — Télécharge chaque site directement et extrait les keywords TF-IDF.
Ne dépend pas de YaCy. Lance : python scrape_keywords.py
"""
import json
import re
import time
import urllib.request
import urllib.error
from collections import Counter
from math import log
from pathlib import Path

SITES_FILE = Path(__file__).parent / 'sites.json'

STOPWORDS = frozenset("""
a about above after again against all am an and any are as at be because been
before being below between both but by can cannot could did do does doing down
during each few for from further get got had has have having he her here hers
herself him himself his how i if in into is it its itself just know let me more
most my no nor not now of off on once only or other our out over own re said same
she should since so some than that the their them then there these they this
those through to too under until up us very was we were what when where which
while who will with would you your have been able also back been between both
about after against before below between both down during each following from have
here into like most near new only open own per round same set since than that the
them then there these they this those through to together under until up upon very
was we what when where which while who will with within without would you your
www http https com org net
""".split())

def fetch_page(url, timeout=15):
    """Télécharge une page et retourne (html_brut, texte_propre, titre)."""
    try:
        req = urllib.request.Request(url, headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Accept-Language': 'en,ja;q=0.9',
        })
        resp = urllib.request.urlopen(req, timeout=timeout)
        html = resp.read().decode('utf-8', errors='ignore')

        # Extrait le <title>
        title_match = re.search(r'<title[^>]*>(.*?)</title>', html, re.IGNORECASE | re.DOTALL)
        title = ''
        if title_match:
            title = re.sub(r'<[^>]+>', '', title_match.group(1)).strip()
            title = re.sub(r'\s+', ' ', title)
            # Garde seulement la première partie avant | - —
            title = re.split(r'[|\-—–]', title)[0].strip()
            title = title[:80]  # max 80 chars

        # Extrait le texte
        text = re.sub(r'<script[^>]*>.*?</script>', ' ', html, flags=re.DOTALL|re.IGNORECASE)
        text = re.sub(r'<style[^>]*>.*?</style>', ' ', text, flags=re.DOTALL|re.IGNORECASE)
        text = re.sub(r'<[^>]+>', ' ', text)
        text = re.sub(r'&[a-z]+;', ' ', text)
        return text.lower(), title
    except Exception:
        return None, ''

def extract_keywords(text, top_n=20):
    """Extrait les top keywords par fréquence (TF simple)."""
    words = re.findall(r'[a-zA-Z]{4,}', text)
    words = [w for w in words if w not in STOPWORDS and not w.isdigit()]
    counts = Counter(words)
    return [w for w, _ in counts.most_common(top_n)]

def main():
    data = json.loads(SITES_FILE.read_text(encoding='utf-8'))
    sites = data.get('sites', [])

    total = len(sites)
    updated = 0
    failed = 0
    failed_list = []

    print(f"Scraping keywords pour {total} sites...\n")

    for i, site in enumerate(sites):
        hostname = site.get('hostname', '')
        url = site.get('url', f'https://{hostname}')
        existing_kw = site.get('keywords', [])
        existing_title = site.get('title', '')

        # Skip si déjà des keywords ET un vrai titre
        if existing_kw and len(existing_kw) >= 5 and existing_title and '.' not in existing_title.split()[0]:
            print(f"[{i+1:>3}/{total}] {hostname} ... ok ({len(existing_kw)} kw, titre: {existing_title[:30]})")
            continue

        print(f"[{i+1:>3}/{total}] {url}", end=" ... ", flush=True)

        text, title = fetch_page(url)
        if not text or len(text) < 200:
            # Essaie sans www
            alt = url.replace('://www.', '://')
            if alt != url:
                text, title = fetch_page(alt)

        if text and len(text) >= 200:
            keywords = extract_keywords(text)
            if keywords:
                site['keywords'] = keywords
                site['hostname'] = hostname
                # Met à jour le titre seulement si on a trouvé un vrai titre
                if title and len(title) > 3:
                    site['title'] = title
                updated += 1
                display_title = site.get('title', hostname)[:30]
                print(f"ok | titre: {display_title} | {', '.join(keywords[:5])}")
            else:
                failed += 1
                failed_list.append(hostname)
                print("aucun keyword extrait")
        else:
            failed += 1
            failed_list.append(hostname)
            print("inaccessible")

        time.sleep(0.3)

    # Retry des sites échoués avec un timeout plus long
    if failed_list:
        print(f"\nRetry de {len(failed_list)} sites inaccessibles (timeout 30s)...\n")
        retry_ok = 0
        for hostname in failed_list:
            site = next((s for s in sites if s.get('hostname') == hostname), None)
            if not site:
                continue
            url = site.get('url', f'https://{hostname}')
            print(f"  retry {hostname}", end=" ... ", flush=True)
            text, title = fetch_page(url, timeout=30)
            if text and len(text) >= 200:
                keywords = extract_keywords(text)
                if keywords:
                    site['keywords'] = keywords
                    if title and len(title) > 3:
                        site['title'] = title
                    retry_ok += 1
                    failed -= 1
                    print(f"ok | {', '.join(keywords[:4])}")
                    continue
            print("toujours inaccessible")
            time.sleep(1)
        print(f"Retry: {retry_ok} recuperes")

    data['sites'] = sites
    SITES_FILE.write_text(
        json.dumps(data, indent=2, ensure_ascii=True),
        encoding='utf-8'
    )

    print(f"\n{updated} sites mis a jour avec keywords + titre")
    print(f"{failed} sites inaccessibles")

if __name__ == '__main__':
    main()