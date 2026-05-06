#!/usr/bin/env python3
"""Build real_estate_db.json from sites.csv with categorization + ticker lookup.

Two-pass ticker detection:
  Pass 1: numeric-prefix domains map to stock codes deterministically.
  Pass 2: Yahoo Finance search_ticker() for the remainder (rate-limited).

Output: ./real_estate_db.json
"""

import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
# We re-implement the Yahoo search inline below so we can distinguish
# "valid response, no equities" (very common — a normal outcome for
# obscure real-estate domains) from "network/HTTP error" (rate-limit,
# timeout, etc) — only the latter should count toward the abort budget.
YAHOO_SEARCH = 'https://query2.finance.yahoo.com/v1/finance/search'
HEADERS = {'User-Agent': 'condo/1.0'}


class YahooNetworkError(Exception):
    pass


def yahoo_search(query, max_results=5):
    """Direct Yahoo Finance search. Raises YahooNetworkError on HTTP/network
    failures; returns [] on a valid empty response."""
    params = urllib.parse.urlencode({
        'q': query,
        'quotesCount': max_results,
        'newsCount': 0,
        'listsCount': 0,
    })
    req = urllib.request.Request(f'{YAHOO_SEARCH}?{params}', headers=HEADERS)
    try:
        resp = urllib.request.urlopen(req, timeout=10)
        data = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        raise YahooNetworkError(f'HTTP {e.code}') from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise YahooNetworkError(str(e)) from e
    except json.JSONDecodeError as e:
        raise YahooNetworkError(f'bad JSON: {e}') from e

    results = []
    for q in data.get('quotes', []):
        results.append({
            'symbol': q.get('symbol', ''),
            'name': q.get('shortname', q.get('longname', '')),
            'type': q.get('quoteType', ''),
            'exchange': q.get('exchange', ''),
            'sector': q.get('sector', ''),
        })
    return results

CSV_PATH = './sites.csv'
OUT_PATH = Path('./real_estate_db.json')
QUERIED_LOG = Path('./real_estate_db.queried.txt')

# ── Category Definitions (mirrored from import_sites_csv.py) ────
NEW_CATEGORIES = {
    'real-estate': {
        'description': 'Real estate companies, agencies, and platforms',
        'keywords': ['property', 'estate', 'realty', 'realtor', 'home', 'land',
                     'building', 'apartment', 'house', 'fudosan', 'immobilier',
                     'wohnen', 'imobiliario', 'inmuebles', 'broker', 'agency'],
    },
    'reit': {
        'description': 'Real Estate Investment Trusts (REITs)',
        'keywords': ['reit', 'trust', 'fund', 'dividend', 'yield', 'investment',
                     'portfolio', 'income', 'distribution', 'unitholder', 'fund'],
    },
    'real-estate-capital': {
        'description': 'Capital, investment, and wealth management firms in real estate',
        'keywords': ['capital', 'invest', 'wealth', 'fund', 'securities', 'finance',
                     'holding', 'partners', 'asset', 'management', 'advisory',
                     'private equity', 'family office'],
    },
    'property-development': {
        'description': 'Property developers and construction firms',
        'keywords': ['development', 'developer', 'construction', 'build', 'project',
                     'engineering', 'general contractor', 'master plan', 'zoning'],
    },
    'hospitality-real-estate': {
        'description': 'Hotels, resorts, and hospitality real estate',
        'keywords': ['hotel', 'resort', 'hospitality', 'leisure', 'lodging',
                     'guest', 'suite', 'room', 'booking', 'tourism'],
    },
    'commercial-real-estate': {
        'description': 'Commercial real estate: offices, retail, malls',
        'keywords': ['commercial', 'office', 'retail', 'mall', 'shopping',
                     'tenant', 'lease', 'space', 'workspace', 'business park'],
    },
    'industrial-real-estate': {
        'description': 'Industrial real estate: warehouses, logistics, fulfillment',
        'keywords': ['industrial', 'warehouse', 'logistics', 'distribution',
                     'fulfillment', 'manufacturing', 'business park', 'storage'],
    },
    'residential-real-estate': {
        'description': 'Residential real estate: homes, apartments, senior living',
        'keywords': ['residential', 'home', 'house', 'apartment', 'condo',
                     'living', 'senior', 'student', 'multifamily', 'rental'],
    },
    'real-estate-japan': {
        'description': 'Real estate companies in Japan',
        'keywords': ['fudosan', 'japan', 'tokyo', 'osaka', 'real estate',
                     'property', 'mansion', 'apartment', 'residential', 'commercial'],
    },
    'real-estate-uk': {
        'description': 'Real estate companies in the United Kingdom',
        'keywords': ['property', 'estate', 'london', 'uk', 'britain', 'homes',
                     'agent', 'lettings', 'sales', 'commercial'],
    },
    'real-estate-asia': {
        'description': 'Real estate companies across Asia (HK, SG, MY, CN, TW, KR)',
        'keywords': ['property', 'real estate', 'asia', 'hong kong', 'singapore',
                     'malaysia', 'china', 'taiwan', 'korea', 'commercial'],
    },
    'real-estate-europe': {
        'description': 'Real estate companies across Europe (DE, FR, IT, ES, etc.)',
        'keywords': ['immobilier', 'immobilien', 'wohnen', 'inmuebles', 'imobiliario',
                     'property', 'estate', 'europe', 'commercial', 'residential'],
    },
}

PATTERNS = {
    'reit': re.compile(r'reit|trust\b|estatetrust', re.I),
    'hospitality-real-estate': re.compile(r'hospitality|hotel|resort|leisure|lodging', re.I),
    'commercial-real-estate': re.compile(r'commercial|office|retail|mall|shopping|business[\-\.]?park', re.I),
    'industrial-real-estate': re.compile(r'industrial|warehouse|logistic|fulfillment', re.I),
    'residential-real-estate': re.compile(r'living|residential|seniorliving|wohn|home|housing|apartment|condo', re.I),
    'property-development': re.compile(r'development|developer|construct|build|engineer', re.I),
    'real-estate-capital': re.compile(r'capital|invest|wealth|fund|sec(urities)?|finance|holding|partners?\b|equity|asset', re.I),
}

REGION_TLDS = {
    'real-estate-japan': ['.co.jp', '.jp'],
    'real-estate-uk': ['.co.uk'],
    'real-estate-asia': ['.com.hk', '.hk', '.com.sg', '.sg', '.com.my', '.my',
                        '.com.cn', '.cn', '.com.tw', '.co.kr', '.id'],
    'real-estate-europe': ['.de', '.fr', '.it', '.es', '.pt', '.ch', '.nl', '.se',
                          '.eu', '.at'],
}


def categorize(domain):
    cats = ['real-estate']
    for cat, pattern in PATTERNS.items():
        if pattern.search(domain):
            cats.append(cat)
    for region_cat, suffixes in REGION_TLDS.items():
        if any(domain.endswith(s) for s in suffixes):
            cats.append(region_cat)
            break
    return cats


# Sorted longest-first so multi-part suffixes match before their parents
KNOWN_TLDS = sorted([
    '.co.jp', '.com.hk', '.com.sg', '.com.au', '.com.cn',
    '.com.tw', '.com.br', '.com.my', '.co.uk', '.co.za',
    '.co.kr', '.co.nz', '.co',
], key=len, reverse=True)


def strip_tld(domain):
    base = domain
    for suffix in KNOWN_TLDS:
        if base.endswith(suffix):
            return base[:-len(suffix)]
    if '.' in base:
        return base.rsplit('.', 1)[0]
    return base


def extract_keywords(domain):
    base = strip_tld(domain)
    parts = re.split(r'[.\-_]', base)
    keywords = []
    for p in parts:
        p = p.lower().strip()
        if len(p) >= 3 and not p.isdigit() and p not in ('www', 'com', 'org'):
            keywords.append(p)
    keywords.append('real estate')
    keywords.append('property')
    return keywords[:15]


def derive_title(domain):
    """Pretty-ish title for the site."""
    base = strip_tld(normalize_domain(domain))
    # Replace separators with spaces, title-case
    cleaned = re.sub(r'[\-_.]+', ' ', base).strip()
    if not cleaned:
        return domain
    # Title case but preserve all-cap acronyms <= 3 letters
    words = []
    for w in cleaned.split():
        if len(w) <= 3 and w.isalpha():
            words.append(w.upper())
        else:
            words.append(w.capitalize())
    return ' '.join(words)


def detect_ticker_pass1(domain):
    """Numeric-prefix → stock code mapping. Returns (symbol, exchange) or None."""
    domain = normalize_domain(domain)
    parts = domain.split('.')
    first = parts[0]
    if not first.isdigit():
        return None
    if domain.endswith('.com.hk') or domain.endswith('.hk'):
        return (f'{first.zfill(4)}.HK', 'HKEX')
    if domain.endswith('.jp') or domain.endswith('.co.jp'):
        return (f'{first.zfill(4)}.T', 'TYO')
    if domain.endswith('.cn') or domain.endswith('.com.cn'):
        if first.startswith('6'):
            return (f'{first.zfill(6)}.SS', 'SSE')
        return (f'{first.zfill(6)}.SZ', 'SZSE')
    if domain.endswith('.com.tw'):
        return (f'{first}.TW', 'TWSE')
    return None


def normalize_domain(domain):
    """Strip leading www. so we don't poison queries with the literal token 'www'."""
    if domain.startswith('www.'):
        return domain[4:]
    return domain


def query_from_domain(domain):
    base = strip_tld(normalize_domain(domain))
    if not base or base.isdigit():
        return None
    cleaned = re.sub(r'[\-_.]+', ' ', base).strip()
    if not cleaned:
        return None
    return cleaned


# ── Build ───────────────────────────────────────────────────────

def load_domains():
    with open(CSV_PATH) as f:
        lines = [l.strip() for l in f.readlines()[1:] if l.strip()]
    # Filter out IP-only addresses
    domains = []
    for d in lines:
        if d.replace('.', '').replace(':', '').isdigit():
            continue
        domains.append(d)
    return domains


def save(data):
    tmp = OUT_PATH.with_suffix('.json.tmp')
    with open(tmp, 'w') as f:
        json.dump(data, f, ensure_ascii=False)
    tmp.replace(OUT_PATH)


def main():
    domains = load_domains()
    print(f'Loaded {len(domains)} domains from {CSV_PATH}', flush=True)

    # Load any previous snapshot to recover already-found tickers.
    prior_tickers = {}
    if OUT_PATH.exists():
        try:
            with open(OUT_PATH) as f:
                prior = json.load(f)
            for s in prior.get('sites', []):
                if 'ticker' in s:
                    prior_tickers[s.get('host', '')] = (
                        s.get('ticker'), s.get('ticker_exchange', ''))
            print(f'Recovered {len(prior_tickers)} tickers from previous snapshot', flush=True)
        except Exception as e:
            print(f'Could not load prior snapshot: {e}', flush=True)

    sites = []
    cat_counts = defaultdict(int)

    # ── Pass 0: build all site records + Pass 1 tickers ──
    pass1_hits = 0
    recovered_hits = 0
    for domain in domains:
        cats = categorize(domain)
        kw = extract_keywords(domain)
        site = {
            'url': f'https://{domain}',
            'host': domain,
            'title': derive_title(domain),
            'keywords': kw,
            'categories': cats,
        }
        t1 = detect_ticker_pass1(domain)
        if t1:
            site['ticker'], site['ticker_exchange'] = t1
            pass1_hits += 1
        elif domain in prior_tickers:
            sym, exch = prior_tickers[domain]
            if sym:
                site['ticker'] = sym
                site['ticker_exchange'] = exch
                recovered_hits += 1
        sites.append(site)
        for c in cats:
            cat_counts[c] += 1

    print(f'Pass 1 (numeric-prefix) ticker hits: {pass1_hits}', flush=True)
    print(f'Recovered Pass 2 tickers from prior run: {recovered_hits}', flush=True)

    data = {
        'sites': sites,
        'categories': dict(NEW_CATEGORIES),
    }

    # Snapshot before Pass 2
    save(data)
    print(f'Initial snapshot saved to {OUT_PATH}', flush=True)

    # ── Pass 2: Yahoo Finance lookup for the rest ──
    # Load skip list of previously-queried hosts (so we don't redo known misses).
    queried_before = set()
    if QUERIED_LOG.exists():
        try:
            queried_before = {l.strip() for l in QUERIED_LOG.read_text().splitlines() if l.strip()}
            print(f'Loaded {len(queried_before)} already-queried hosts from skip list', flush=True)
        except Exception as e:
            print(f'Could not load skip list: {e}', flush=True)

    print('Starting Pass 2 (Yahoo Finance lookups)...', flush=True)
    pass2_hits = 0
    consecutive_net_failures = 0
    skip_pass2 = False
    processed = 0
    empty_streak = 0  # for visibility only
    backoff_events = 0
    skipped_via_log = 0

    queried_log_fp = open(QUERIED_LOG, 'a')

    for site in sites:
        if skip_pass2:
            break
        if 'ticker' in site:
            continue  # already set by Pass 1 / recovered

        domain = site['host']
        if domain in queried_before:
            skipped_via_log += 1
            continue

        query = query_from_domain(domain)
        if not query:
            continue

        try:
            results = yahoo_search(query)
            consecutive_net_failures = 0
        except YahooNetworkError as e:
            consecutive_net_failures += 1
            backoff_events += 1
            print(f'[NET-ERR {consecutive_net_failures}/{20}] {domain}: {e}', flush=True)
            if consecutive_net_failures > 20:
                print('Too many consecutive NETWORK failures (>20), aborting Pass 2.', flush=True)
                skip_pass2 = True
                break
            # Exponential-ish backoff before continuing
            time.sleep(min(30, 2 ** min(consecutive_net_failures, 5)))
            continue
        except Exception as e:
            print(f'[ERR] {domain}: {e!r}', flush=True)
            results = []

        processed += 1
        # Record that we queried this host (regardless of result).
        queried_log_fp.write(domain + '\n')
        queried_log_fp.flush()

        equities = [r for r in results if r.get('type') == 'EQUITY']
        if equities:
            eq = equities[0]
            sym = eq.get('symbol', '')
            if sym:
                site['ticker'] = sym
                site['ticker_exchange'] = eq.get('exchange', '')
                pass2_hits += 1
                empty_streak = 0
            else:
                empty_streak += 1
        else:
            empty_streak += 1

        # Progress
        if processed % 100 == 0:
            print(f'  Pass 2: {processed} queried (skipped {skipped_via_log} via log), '
                  f'{pass2_hits} new tickers, net_fails={backoff_events}, '
                  f'empty_streak={empty_streak}', flush=True)

        # Periodic save
        if processed % 200 == 0:
            save(data)
            print(f'  -> snapshot saved at processed={processed}', flush=True)

        time.sleep(0.3)

    queried_log_fp.close()

    # Final save
    save(data)

    total_with_ticker = sum(1 for s in sites if 'ticker' in s)
    print('', flush=True)
    print('==============================================', flush=True)
    print(f'Final summary:', flush=True)
    print(f'  Total sites:       {len(sites)}', flush=True)
    print(f'  With ticker:       {total_with_ticker}', flush=True)
    print(f'    via Pass 1:      {pass1_hits}', flush=True)
    print(f'    via Pass 2:      {pass2_hits}', flush=True)
    print(f'  Pass 2 processed:  {processed}', flush=True)
    print(f'  Pass 2 net errors: {backoff_events}', flush=True)
    print(f'  Categories: {len(data["categories"])}', flush=True)
    print('', flush=True)
    print('Category distribution:', flush=True)
    for cat, cnt in sorted(cat_counts.items(), key=lambda x: -x[1]):
        print(f'  {cat:32s} {cnt}', flush=True)
    print(f'\nWrote {OUT_PATH}', flush=True)


if __name__ == '__main__':
    main()
