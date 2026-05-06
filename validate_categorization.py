#!/usr/bin/env python3
"""Validate the 20-category assignments in real_estate_db.json.
Flags suspicious/weird classifications and prints a quality report.

Heuristics for spotting weirdness:
1. Distribution: no category should hold >70% of sites
2. Implausible combos: e.g., agriculture-rural + proptech is rare
3. Domain-name sanity: if the domain has a strong word (hotel, reit, fudosan)
   the matching category should be in the assigned list
4. Overlap: every site should have at least 1 sector + 1 role + 1 region
"""

import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

DB_FILE = Path(__file__).parent / 'real_estate_db.json'

SECTORS = {'residential','commercial','industrial','hospitality','healthcare-real-estate',
           'land-development','data-center-infra','agriculture-rural'}
ROLES = {'reit','private-equity-fund','investment-firm','property-management','brokerage',
         'development-construction','architecture-design','proptech'}
REGIONS = {'real-estate-japan','real-estate-europe','real-estate-asia-pacific','real-estate-americas'}

# Strong domain-name signals → expected categories
STRONG_SIGNALS = {
    re.compile(r'\bhotel|resort|hospitality\b', re.I): {'expected': 'hospitality', 'tier': 'sector'},
    re.compile(r'\breit\b', re.I): {'expected': 'reit', 'tier': 'role'},
    re.compile(r'fudosan', re.I): {'expected': 'property-management', 'tier': 'role'},
    re.compile(r'\bbroker|realt|sothebys|agency\b', re.I): {'expected': 'brokerage', 'tier': 'role'},
    re.compile(r'\barchitect\b', re.I): {'expected': 'architecture-design', 'tier': 'role'},
    re.compile(r'\b(industrial|warehouse|logistic)\b', re.I): {'expected': 'industrial', 'tier': 'sector'},
    re.compile(r'\bsenior|nursing|hospice\b', re.I): {'expected': 'healthcare-real-estate', 'tier': 'sector'},
    re.compile(r'data[\s\-]?center|datacenter', re.I): {'expected': 'data-center-infra', 'tier': 'sector'},
    re.compile(r'\bfarm|agri(?:culture)?\b', re.I): {'expected': 'agriculture-rural', 'tier': 'sector'},
    re.compile(r'\bdevelop(er|ment|ments|ing)?\b', re.I): {'expected': 'development-construction', 'tier': 'role'},
    re.compile(r'\bconstruct(ion|or|ors)?\b', re.I): {'expected': 'development-construction', 'tier': 'role'},
    re.compile(r'wohn(en)?', re.I): {'expected': 'residential', 'tier': 'sector'},
}

# Implausible combinations (rare, suspect)
WEIRD_COMBOS = [
    ('agriculture-rural', 'proptech'),
    ('agriculture-rural', 'architecture-design'),
    ('data-center-infra', 'agriculture-rural'),
    ('data-center-infra', 'hospitality'),
    ('healthcare-real-estate', 'industrial'),
]


def main():
    with open(DB_FILE) as f:
        db = json.load(f)
    sites = db.get('sites', [])
    print(f'Validating {len(sites)} sites...')
    print()

    # 1. Coverage check
    issues = {
        'no_sector': [],
        'no_role': [],
        'no_region': [],
        'multi_sector_excessive': [],  # 3+ sectors
        'multi_role_excessive': [],    # 3+ roles
        'invalid_category': [],        # category not in our 20
        'missing_strong_signal': [],   # domain says X but X not assigned
        'weird_combo': [],
    }

    for s in sites:
        cats = set(s.get('categories', []))
        host = s.get('host') or urlparse(s.get('url','')).hostname or ''

        sec = cats & SECTORS
        rol = cats & ROLES
        reg = cats & REGIONS
        unknown = cats - SECTORS - ROLES - REGIONS

        if unknown:
            issues['invalid_category'].append((host, list(unknown)))
        if not sec:
            issues['no_sector'].append(host)
        if not rol:
            issues['no_role'].append(host)
        if not reg:
            issues['no_region'].append(host)
        if len(sec) >= 3:
            issues['multi_sector_excessive'].append((host, list(sec)))
        if len(rol) >= 3:
            issues['multi_role_excessive'].append((host, list(rol)))

        # Strong signal check
        for pat, info in STRONG_SIGNALS.items():
            if pat.search(host) and info['expected'] not in cats:
                issues['missing_strong_signal'].append((host, info['expected'], list(cats)))
                break

        # Weird combo
        for a, b in WEIRD_COMBOS:
            if a in cats and b in cats:
                issues['weird_combo'].append((host, a, b))

    # 2. Distribution
    dist = Counter()
    for s in sites:
        for c in s.get('categories', []):
            dist[c] += 1
    print('=== Distribution ===')
    n = len(sites)
    for cat, count in dist.most_common():
        pct = count/n*100
        flag = '  ⚠ DOMINANT' if pct > 70 else ''
        print(f'  {cat:30s} {count:5d}  ({pct:5.1f}%){flag}')

    # 3. Issue report
    print()
    print('=== Issues ===')
    for k, v in issues.items():
        n_issues = len(v)
        print(f'  {k:28s} {n_issues}')
        if n_issues > 0 and n_issues <= 10:
            for item in v[:10]:
                print(f'    - {item}')
        elif n_issues > 10:
            for item in v[:5]:
                print(f'    - {item}')
            print(f'    ... and {n_issues-5} more')

    return issues


if __name__ == '__main__':
    main()
