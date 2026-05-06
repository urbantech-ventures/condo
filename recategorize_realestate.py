#!/usr/bin/env python3
"""Re-categorize the 5505 real-estate sites using comprehensive substring heuristics.
Most domain names contain enough signal (capital, invest, hotel, reit, fudosan, etc.)
to assign sectors and roles without AI calls."""

import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

DB_FILE = Path(__file__).parent / 'real_estate_db.json'

# ── 20 categories with rich keyword sets ───────────────────────
CATEGORY_DEFS = {
    # Sector
    'residential': {
        'description': 'Residential real estate: homes, apartments, condos, multifamily housing',
        'keywords': ['home', 'house', 'apartment', 'condo', 'residence', 'living', 'multifamily',
                     'tenant', 'rental', 'lease', 'wohnen', 'mieten', 'logement', 'fudosan'],
    },
    'commercial': {
        'description': 'Commercial real estate: office buildings, retail, malls, mixed-use',
        'keywords': ['office', 'commercial', 'retail', 'mall', 'shopping', 'workspace',
                     'mixed-use', 'cbd', 'high-street', 'plaza', 'tower', 'headquarters'],
    },
    'industrial': {
        'description': 'Industrial real estate: warehouses, logistics, distribution',
        'keywords': ['warehouse', 'logistics', 'industrial', 'distribution', 'fulfillment',
                     'manufacturing', 'business-park', 'storage', 'cold-storage', 'last-mile'],
    },
    'hospitality': {
        'description': 'Hotels, resorts, vacation rentals, leisure properties',
        'keywords': ['hotel', 'resort', 'lodging', 'hospitality', 'vacation', 'leisure',
                     'inn', 'suite', 'boutique', 'guest', 'tourism', 'spa'],
    },
    'healthcare-real-estate': {
        'description': 'Senior living, medical office buildings, hospitals, care facilities',
        'keywords': ['senior', 'medical', 'hospital', 'care', 'assisted', 'nursing',
                     'clinic', 'health', 'wellness', 'rehab', 'memory'],
    },
    'land-development': {
        'description': 'Raw land, master-planned communities, subdivisions',
        'keywords': ['land', 'parcel', 'lot', 'subdivision', 'master-plan', 'tract',
                     'zoning', 'entitlement', 'site', 'farmland'],
    },
    'data-center-infra': {
        'description': 'Data centers, telecom infrastructure, fiber',
        'keywords': ['datacenter', 'data-center', 'colocation', 'telecom', 'tower',
                     'fiber', 'infrastructure', 'edge', 'cloud', 'hyperscale'],
    },
    'agriculture-rural': {
        'description': 'Farmland, ranches, timberland, agricultural REITs',
        'keywords': ['farm', 'ranch', 'agriculture', 'agri', 'rural', 'timber',
                     'orchard', 'vineyard', 'cattle', 'crop'],
    },
    # Role
    'reit': {
        'description': 'Publicly-traded Real Estate Investment Trusts',
        'keywords': ['reit', 'trust', 'dividend', 'yield', 'unitholder', 'distribution',
                     'public', 'listed', 'ftse-nareit', 'epra'],
    },
    'private-equity-fund': {
        'description': 'Private RE funds, family offices, club deals',
        'keywords': ['fund', 'partners', 'private-equity', 'family-office', 'pe',
                     'closed-end', 'sponsor', 'gp', 'lp', 'club-deal'],
    },
    'investment-firm': {
        'description': 'Capital management, investment platforms, syndication',
        'keywords': ['capital', 'investment', 'invest', 'asset', 'wealth', 'syndicate',
                     'crowdfund', 'platform', 'allocator', 'opportunistic', 'core-plus'],
    },
    'property-management': {
        'description': 'Manages properties on behalf of owners',
        'keywords': ['management', 'property-management', 'pm', 'asset-management',
                     'facilities', 'maintenance', 'leasing', 'operations', 'fudosan-kanri'],
    },
    'brokerage': {
        'description': 'Buy/sell intermediaries, agencies, listing platforms',
        'keywords': ['broker', 'brokerage', 'agent', 'agency', 'realty', 'realtor',
                     'sothebys', 'estate-agent', 'listings', 'mls', 'kunst', 'mediator'],
    },
    'development-construction': {
        'description': 'Builders, developers, general contractors',
        'keywords': ['developer', 'development', 'developments', 'construction', 'builder',
                     'engineering', 'general-contractor', 'gc', 'design-build', 'turnkey'],
    },
    'architecture-design': {
        'description': 'Architects, urban planners, interior designers',
        'keywords': ['architect', 'architecture', 'design', 'studio', 'planning',
                     'urbanism', 'interior', 'aia', 'riba', 'landscape-architect'],
    },
    'proptech': {
        'description': 'Software, SaaS, data, tech serving real estate',
        'keywords': ['proptech', 'tech', 'app', 'platform', 'software', 'data', 'saas',
                     'analytics', 'ai', 'digital', 'startup'],
    },
    # Region
    'real-estate-japan': {
        'description': 'Real estate in Japan',
        'keywords': ['japan', 'tokyo', 'osaka', 'kyoto', 'fudosan', 'nihon', 'mansion',
                     'jp', 'nikkei', 'jreit'],
    },
    'real-estate-europe': {
        'description': 'Real estate in Europe (UK, DE, FR, IT, ES, etc.)',
        'keywords': ['europe', 'eu', 'uk', 'london', 'paris', 'berlin', 'milan',
                     'madrid', 'wohnen', 'immobilien', 'immobilier', 'property', 'estate'],
    },
    'real-estate-asia-pacific': {
        'description': 'Real estate across Asia-Pacific (HK, SG, MY, CN, TW, KR, AU)',
        'keywords': ['asia', 'pacific', 'apac', 'hongkong', 'singapore', 'malaysia',
                     'china', 'taiwan', 'korea', 'australia', 'sydney', 'melbourne'],
    },
    'real-estate-americas': {
        'description': 'Real estate across the Americas (US, CA, BR, MX) — default global',
        'keywords': ['us', 'usa', 'america', 'americas', 'canada', 'brazil', 'mexico',
                     'sao-paulo', 'cdmx', 'toronto', 'nyc', 'chicago', 'la'],
    },
}

# ── Heuristic patterns ────────────────────────────────────────
# Each entry: (compiled regex, sectors, roles, weight)
SECTOR_PATTERNS = [
    (re.compile(r'reit|trust(?!worthy|y)', re.I),       ['commercial']),  # REIT trusts often commercial
    (re.compile(r'hotel|resort|lodging|leisure|hospital(?!ity)?\b', re.I), ['hospitality']),
    (re.compile(r'\bhospitality\b|vacation', re.I),     ['hospitality']),
    (re.compile(r'senior[\s\-]?(living|housing|care)|medical|hospital(?:s|ity)|\bnursing\b|\bcare(?!er)\b', re.I), ['healthcare-real-estate']),
    (re.compile(r'industrial|warehouse|logistic|fulfill|distribution|cold[\s\-]?storage', re.I), ['industrial']),
    (re.compile(r'office|retail|mall|shopping|commercial|workspace', re.I), ['commercial']),
    (re.compile(r'residential|apartment|condo|wohn|home(?:s|less)?\b|housing|multifamily|living', re.I), ['residential']),
    (re.compile(r'\bland\b|farmland|ranch(?:es|ing|land)?|timber|orchard|vineyard', re.I), ['land-development']),
    (re.compile(r'data[\s\-]?cent(?:er|re)|colocation|colo\b|hyperscale|\bfiber\b', re.I), ['data-center-infra']),
    (re.compile(r'agri(?:culture|cultural)?|\bfarm', re.I), ['agriculture-rural']),
    (re.compile(r'student[\s\-]?(housing|living)', re.I), ['residential']),
    (re.compile(r'mixed[\s\-]?use', re.I),              ['commercial', 'residential']),
]

ROLE_PATTERNS = [
    (re.compile(r'reit\b', re.I),                       ['reit']),
    (re.compile(r'\btrust\b(?!worthy|y)', re.I),        ['reit']),  # often, but not always
    (re.compile(r'\bcapital\b|\bcap\b(?!ital)', re.I),  ['investment-firm']),
    (re.compile(r'invest(ment|or|ing|s)?', re.I),       ['investment-firm']),
    (re.compile(r'\bwealth\b|family[\s\-]?office', re.I), ['private-equity-fund']),
    (re.compile(r'partners?\b', re.I),                  ['private-equity-fund']),
    (re.compile(r'\bequity\b|private[\s\-]?equity', re.I), ['private-equity-fund']),
    (re.compile(r'\bfund(s|ing)?\b', re.I),             ['investment-firm']),
    (re.compile(r'asset[\s\-]?management|\basset\b', re.I), ['investment-firm']),
    (re.compile(r'\b(group|holdings?|holding)\b', re.I), ['investment-firm']),
    (re.compile(r'broker|realt(or|y|ies)|estate[\s\-]?agent|sothebys|coldwell|engel|knight[\s\-]?frank|cushman|cbre|jll', re.I), ['brokerage']),
    (re.compile(r'\bagency\b|\bagent\b|listings?', re.I), ['brokerage']),
    (re.compile(r'manag(e|er|ers|ement|ing)', re.I),    ['property-management']),
    (re.compile(r'fudosan', re.I),                      ['property-management']),
    (re.compile(r'develop(er|ment|ments|ing)?', re.I),  ['development-construction']),
    (re.compile(r'construct(ion|or|ors)?|\bbuild(er|ers|ing|ings)?\b|engineer(ing)?', re.I), ['development-construction']),
    (re.compile(r'\bgc\b|general[\s\-]?contractor|design[\s\-]?build', re.I), ['development-construction']),
    (re.compile(r'architect(ure|s|ural)?|\bdesign\b|studio|planner|landscape', re.I), ['architecture-design']),
    (re.compile(r'proptech|saas|platform|tech|digital|app|softw|analytics|\bai\b|crowdfund|syndic', re.I), ['proptech']),
]

REGION_TLDS = {
    'real-estate-japan': ['.co.jp', '.jp'],
    'real-estate-europe': ['.co.uk', '.uk', '.de', '.fr', '.it', '.es', '.pt', '.ch',
                            '.nl', '.se', '.eu', '.at', '.ie', '.dk', '.no', '.fi', '.be',
                            '.lu', '.cz', '.pl', '.gr'],
    'real-estate-asia-pacific': ['.hk', '.com.hk', '.sg', '.com.sg', '.my', '.com.my',
                                  '.cn', '.com.cn', '.tw', '.com.tw', '.kr', '.co.kr',
                                  '.id', '.th', '.au', '.com.au', '.nz', '.co.nz', '.vn',
                                  '.ph', '.ae'],
    # Americas catches everything else (.com, .net, .org, .io, etc. default here)
}


def _strip_tld(domain):
    """Get the meaningful base name from a domain."""
    base = domain.lower()
    # Strip 2-part TLDs first
    for suffix in sorted(['.co.jp', '.com.hk', '.com.sg', '.com.au', '.com.cn',
                          '.com.tw', '.com.br', '.com.my', '.co.uk', '.co.za',
                          '.co.kr', '.co.nz', '.co'], key=len, reverse=True):
        if base.endswith(suffix):
            return base[:-len(suffix)]
    # Strip simple TLD
    if '.' in base:
        return base.rsplit('.', 1)[0]
    return base


def categorize_site(domain, title=''):
    """Return (sectors, roles, regions) for a single domain."""
    base = _strip_tld(domain)
    # Combine domain base + title for richer matching
    text = base + ' ' + (title or '').lower()

    sectors = set()
    roles = set()

    for pat, tags in SECTOR_PATTERNS:
        if pat.search(text):
            sectors.update(tags)

    for pat, tags in ROLE_PATTERNS:
        if pat.search(text):
            roles.update(tags)

    # Region by TLD
    region = 'real-estate-americas'  # default
    for r, suffixes in REGION_TLDS.items():
        if any(domain.lower().endswith(s) for s in suffixes):
            region = r
            break

    # Smart fallbacks for opaque branded names
    if not sectors and not roles:
        # Pure brand name with no signal — assume commercial investment firm by default
        # but keep region accurate
        sectors.add('commercial')
        roles.add('investment-firm')
    elif not sectors:
        # Has a role but no sector — most roles imply commercial unless otherwise stated
        sectors.add('commercial')
    elif not roles:
        # Has a sector but no role — most sites are investment firms or property managers
        roles.add('investment-firm')

    return list(sectors), list(roles), [region]


def main():
    with open(DB_FILE) as f:
        db = json.load(f)

    sites = db.get('sites', [])
    print(f'processing {len(sites)} sites...')

    distribution = Counter()
    sector_signal = 0
    role_signal = 0
    no_signal = 0

    for site in sites:
        host = site.get('host') or urlparse(site.get('url', '')).hostname or ''
        title = site.get('title', '')
        sectors, roles, regions = categorize_site(host, title)
        # Track signal coverage
        had_sector_signal = any(s != 'commercial' for s in sectors)
        had_role_signal = any(r not in ('investment-firm',) for r in roles)
        if had_sector_signal: sector_signal += 1
        if had_role_signal: role_signal += 1
        if not had_sector_signal and not had_role_signal:
            no_signal += 1

        cats = sectors + roles + regions
        site['categories'] = cats
        for c in cats:
            distribution[c] += 1

    # Replace categories dict with the new 20
    db['categories'] = CATEGORY_DEFS

    with open(DB_FILE, 'w') as f:
        json.dump(db, f, ensure_ascii=False)

    print(f'\nWrote {len(sites)} sites with new 20-category schema.')
    print(f'Sector signal hit: {sector_signal} ({sector_signal/len(sites)*100:.1f}%)')
    print(f'Role signal hit:   {role_signal} ({role_signal/len(sites)*100:.1f}%)')
    print(f'No specific signal: {no_signal} ({no_signal/len(sites)*100:.1f}%)')
    print()
    print('Distribution per category:')
    for cat, n in distribution.most_common():
        print(f'  {cat:30s} {n}')


if __name__ == '__main__':
    main()
