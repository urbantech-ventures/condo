#!/usr/bin/env python3
"""Import sites.csv into the .condo directory with auto-categorization
and stock ticker detection."""

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

CSV_PATH = './sites.csv'
SITES_FILE = Path(__file__).parent / 'sites.json'

# ── Category Definitions ────────────────────────────────────
# Each: (slug, description, keywords, regex_to_match_domain_or_keywords)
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

# ── Pattern Matchers ────────────────────────────────────────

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
    """Return list of category slugs for this domain."""
    cats = ['real-estate']  # All sites get the base category
    matched_specific = False

    for cat, pattern in PATTERNS.items():
        if pattern.search(domain):
            cats.append(cat)
            matched_specific = True

    # Region categorization
    for region_cat, suffixes in REGION_TLDS.items():
        if any(domain.endswith(s) for s in suffixes):
            cats.append(region_cat)
            break

    return cats


def extract_keywords(domain):
    """Extract keywords from a domain name."""
    # Remove TLD
    base = domain
    for suffix in sorted(['.co.jp', '.com.hk', '.com.sg', '.com.au', '.com.cn',
                          '.com.tw', '.com.br', '.com.my', '.co.uk', '.co.za',
                          '.co.kr', '.co.nz', '.co'], key=len, reverse=True):
        if base.endswith(suffix):
            base = base[:-len(suffix)]
            break
    else:
        # Standard TLD removal
        if '.' in base:
            base = base.rsplit('.', 1)[0]

    # Split on dots, dashes, underscores
    parts = re.split(r'[.\-_]', base)
    # Filter to meaningful tokens
    keywords = []
    for p in parts:
        p = p.lower().strip()
        if len(p) >= 3 and not p.isdigit() and p not in ('www', 'com', 'org'):
            keywords.append(p)

    # Always add a "real estate" tag
    keywords.append('real estate')
    keywords.append('property')

    return keywords[:15]


def detect_ticker(domain):
    """Try to detect a stock ticker from the domain name.
    Returns ticker symbol or None."""
    parts = domain.split('.')
    first = parts[0]

    # Pattern: numeric prefix + country TLD = stock code
    if first.isdigit():
        if domain.endswith('.com.hk') or domain.endswith('.hk'):
            # Hong Kong: 4-digit codes
            return f'{first.zfill(4)}.HK'
        elif domain.endswith('.jp') or domain.endswith('.co.jp'):
            # Tokyo: 4-digit codes
            return f'{first.zfill(4)}.T'
        elif domain.endswith('.cn') or domain.endswith('.com.cn'):
            # Shanghai/Shenzhen: 6-digit
            if first.startswith('6'):
                return f'{first.zfill(6)}.SS'  # Shanghai
            else:
                return f'{first.zfill(6)}.SZ'  # Shenzhen
        elif domain.endswith('.com.tw'):
            return f'{first}.TW'

    return None


def main():
    # Load existing sites
    with open(SITES_FILE) as f:
        data = json.load(f)

    existing_urls = {s['url'] for s in data.get('sites', [])}
    existing_hosts = set()
    for s in data.get('sites', []):
        try:
            from urllib.parse import urlparse
            h = urlparse(s['url']).hostname
            if h:
                existing_hosts.add(h)
        except:
            pass

    # Add new categories
    if 'categories' not in data:
        data['categories'] = {}

    added_cats = 0
    for slug, info in NEW_CATEGORIES.items():
        if slug not in data['categories']:
            data['categories'][slug] = info
            added_cats += 1

    print(f'Added {added_cats} new categories')

    # Read CSV
    with open(CSV_PATH) as f:
        domains = [l.strip() for l in f.readlines()[1:] if l.strip()]
    domains = [d for d in domains if not d.replace('.', '').replace(':', '').isdigit()]

    # Process each domain
    added = 0
    with_ticker = 0
    cat_counts = defaultdict(int)

    for domain in domains:
        if domain in existing_hosts:
            continue
        url = f'https://{domain}'
        if url in existing_urls:
            continue

        cats = categorize(domain)
        keywords = extract_keywords(domain)
        ticker = detect_ticker(domain)

        site = {
            'url': url,
            'title': domain,
            'keywords': keywords,
            'categories': cats,
            'priority': 5,
            '_imported_csv': True,
        }
        if ticker:
            site['ticker'] = ticker
            with_ticker += 1

        data['sites'].append(site)
        added += 1
        for c in cats:
            cat_counts[c] += 1

    print(f'\nAdded {added} new sites')
    print(f'  With auto-detected tickers: {with_ticker}')
    print(f'\nCategory distribution:')
    for cat, cnt in sorted(cat_counts.items(), key=lambda x: -x[1]):
        print(f'  {cat}: {cnt}')

    # Save
    with open(SITES_FILE, 'w') as f:
        json.dump(data, f, ensure_ascii=False)
    print(f'\nSaved to {SITES_FILE}')


if __name__ == '__main__':
    main()
