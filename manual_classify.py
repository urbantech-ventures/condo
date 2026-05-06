#!/usr/bin/env python3
"""Manual keyword-based classifier for the 2400 still-default-bucketed sites.
Uses cached homepage text (title + desc + body) — no AI calls.
Each category has ~50 distinguishing keywords. Sites get tagged with any category
whose keywords appear at least N times in their cached text."""

import json
import re
from collections import Counter
from pathlib import Path

DB = Path('./real_estate_db.json')
CRAWL = Path('./crawl_cache.json')

SECTORS = {'residential','commercial','industrial','hospitality','healthcare-real-estate',
           'land-development','data-center-infra','agriculture-rural'}
ROLES = {'reit','private-equity-fund','investment-firm','property-management','brokerage',
         'development-construction','architecture-design','proptech'}

# Rich keyword dictionaries — multi-language where useful
KEYWORDS = {
    # ── Sectors ────────────────────────────────────────────
    'residential': [
        'apartment', 'apartments', 'condo', 'condominium', 'home', 'homes', 'house',
        'housing', 'multifamily', 'multi-family', 'single-family', 'townhouse',
        'duplex', 'residence', 'residential', 'tenant', 'tenants', 'renter', 'lease',
        'rental', 'rentals', 'studio', 'bedrooms', 'bedroom', 'living', 'student housing',
        'wohnen', 'wohnung', 'mieten', 'maison', 'logement', 'appartement', 'casa',
        'vivienda', 'piso', 'マンション', '賃貸', 'アパート', 'fudosan', '住宅',
    ],
    'commercial': [
        'office', 'offices', 'retail', 'mall', 'shopping center', 'shopping centre',
        'workspace', 'mixed-use', 'mixed use', 'cbd', 'high street', 'storefront',
        'business park', 'class a', 'class b', 'office tower', 'corporate park',
        'commercial real estate', 'commercial property', 'flagship', 'tenancy',
        'コマーシャル', 'オフィス',
    ],
    'industrial': [
        'warehouse', 'warehouses', 'logistics', 'industrial', 'distribution',
        'distribution center', 'fulfillment', 'manufacturing', 'cold storage',
        'last-mile', 'last mile', 'flex space', 'industrial park', 'storage facility',
        'self storage', 'self-storage', '物流', '倉庫', 'logistique',
    ],
    'hospitality': [
        'hotel', 'hotels', 'resort', 'resorts', 'hospitality', 'lodging', 'leisure',
        'vacation', 'vacation rental', 'inn ', 'suite', 'suites', 'boutique hotel',
        'guest', 'tourism', 'spa', 'golf', 'casino', 'short stay', 'short-stay',
        'concierge', 'food and beverage', 'f&b', 'restaurant', 'banquet', 'ホテル',
        'リゾート',
    ],
    'healthcare-real-estate': [
        'senior living', 'assisted living', 'memory care', 'medical office',
        'medical office building', 'mob', 'hospital', 'clinic', 'nursing home',
        'skilled nursing', 'continuing care', 'ccrc', 'rehabilitation', 'hospice',
        'wellness center', 'healthcare facility', 'life sciences', 'biotech campus',
    ],
    'land-development': [
        'land bank', 'master planned', 'master-planned', 'subdivision', 'lot ',
        'parcel', 'parcels', 'tract', 'entitlement', 'entitlements', 'zoning',
        'rezoning', 'site plan', 'master plan', 'farmland', 'raw land',
        'undeveloped land', 'land development',
    ],
    'data-center-infra': [
        'data center', 'data centre', 'datacenter', 'colocation', 'colo ',
        'hyperscale', 'edge data', 'cell tower', 'cellular tower', 'fiber optic',
        'fiber network', 'fibre network', 'telecom infrastructure', 'edge facility',
        'compute capacity', 'megawatt',
    ],
    'agriculture-rural': [
        'farmland', 'farm ', ' farm', 'ranch', 'ranches', 'agricultural', 'agriculture',
        'timberland', 'timber', 'orchard', 'vineyard', 'vineyards', 'crop', 'cattle',
        'rural', 'agribusiness', 'pastureland', '農地', '農業',
    ],
    # ── Roles ──────────────────────────────────────────────
    'reit': [
        'reit', 'real estate investment trust', 'investment trust', 'unitholder',
        'unitholders', 'distribution per unit', 'dpu', 'dividend per unit',
        'j-reit', 'jreit', 'epra', 'nareit', 'ftse nareit', '投資法人', 'real estate trust',
    ],
    'private-equity-fund': [
        'private equity', 'family office', 'closed-end fund', 'closed end fund',
        'general partner', 'limited partner', 'gp ', ' lp ', 'club deal',
        'co-invest', 'co invest', 'fund vintage', 'committed capital',
        'opportunistic fund', 'value-add fund', 'value add fund', 'private equity fund',
    ],
    'investment-firm': [
        'asset management', 'asset manager', 'investment manager', 'capital partners',
        'investment platform', 'syndicate', 'syndication', 'crowdfunding',
        'wealth management', 'wealth manager', 'allocator', 'core-plus', 'core plus',
        'investment firm', 'investment company', 'investment advisor',
    ],
    'property-management': [
        'property management', 'property manager', 'asset management',
        'facility management', 'facilities management', 'building management',
        'leasing services', 'tenant services', 'property administration',
        'fudosan kanri', '不動産管理', 'gestion immobilière', 'verwaltung',
        'gestion de inmuebles',
    ],
    'brokerage': [
        'broker', 'brokerage', 'real estate agent', 'realtor', 'realty', 'sothebys',
        'coldwell banker', 'engel & völkers', 'engel volkers', 'knight frank',
        'cushman & wakefield', 'jll', 'cbre', 'savills', 'estate agent',
        'mls', 'multiple listing', 'listing agent', 'buyer agent', 'seller agent',
        'agence immobilière', 'immobilien makler', 'inmobiliaria',
    ],
    'development-construction': [
        'developer', 'development', 'real estate developer', 'property developer',
        'construction', 'general contractor', 'design-build', 'turnkey',
        'home builder', 'homebuilder', 'project sponsor', 'breaking ground',
        'groundbreaking', 'project pipeline', 'pre-construction', 'preconstruction',
        '建設', 'construction company', 'développement immobilier', 'bauträger',
        'desarrollador', 'incorporadora',
    ],
    'architecture-design': [
        'architect', 'architects', 'architecture', 'architectural', 'urban planner',
        'urban planning', 'master planner', 'interior design', 'interior designer',
        'landscape architect', 'aia', 'riba', 'design studio', 'architectural firm',
        'studio architects', 'arquitecto', 'architecte', '建築',
    ],
    'proptech': [
        'proptech', 'prop-tech', 'platform', 'saas', 'software as a service',
        'real estate technology', 'real estate tech', 'real estate data', 'data analytics',
        'machine learning', 'artificial intelligence', 'crowdfunding platform',
        'real estate app', 'mobile app', 'api ', 'real estate marketplace',
        'real estate platform', 'digital tools for real estate',
    ],
}

# Stop words / generic terms that shouldn't count toward category match
NOISE = {'investment', 'capital', 'real estate', 'property', 'properties'}


def classify(host, text):
    """Return (sectors_added, roles_added) based on keyword match counts.
    Each category needs at least 1 distinct keyword hit (excluding noise) to be added.
    The strongest 1-2 categories per tier are kept."""
    text_l = text.lower()
    title = ''
    if not text_l:
        return [], []

    sec_scores = {}
    rol_scores = {}
    for cat, kws in KEYWORDS.items():
        score = 0
        for kw in kws:
            kwl = kw.lower()
            if kwl in NOISE: continue
            # Count occurrences (capped at 5 per kw to avoid keyword stuffing)
            n = min(text_l.count(kwl), 5)
            score += n
        if score > 0:
            (sec_scores if cat in SECTORS else rol_scores)[cat] = score

    # Top 1-2 sectors (must score >=2)
    sec_added = []
    if sec_scores:
        ranked = sorted(sec_scores.items(), key=lambda x: -x[1])
        if ranked[0][1] >= 2:
            sec_added.append(ranked[0][0])
            if len(ranked) > 1 and ranked[1][1] >= 3 and ranked[1][1] >= ranked[0][1] * 0.5:
                sec_added.append(ranked[1][0])

    # Top 1-2 roles (must score >=2)
    rol_added = []
    if rol_scores:
        ranked = sorted(rol_scores.items(), key=lambda x: -x[1])
        if ranked[0][1] >= 2:
            rol_added.append(ranked[0][0])
            if len(ranked) > 1 and ranked[1][1] >= 3 and ranked[1][1] >= ranked[0][1] * 0.5:
                rol_added.append(ranked[1][0])

    return sec_added, rol_added


def main():
    with open(DB) as f: db = json.load(f)
    with open(CRAWL) as f: crawl = json.load(f)

    sites = db['sites']
    changed = 0
    no_text = 0
    no_signal = 0
    distribution_added = Counter()

    for s in sites:
        cats = set(s.get('categories', []))
        sec = cats & SECTORS
        rol = cats & ROLES
        # Only re-classify default-bucketed ones
        if sec != {'commercial'} or rol != {'investment-firm'}:
            continue

        host = s.get('host', '')
        c = crawl.get(host, {})
        text = ' '.join([c.get('title',''), c.get('desc',''), c.get('body','')])
        if not text.strip():
            no_text += 1
            continue

        sec_new, rol_new = classify(host, text)
        if not sec_new and not rol_new:
            no_signal += 1
            continue

        # Replace defaults: drop commercial+investment-firm if we found something better
        if sec_new:
            cats.discard('commercial')
            cats.update(sec_new)
        if rol_new:
            cats.discard('investment-firm')
            cats.update(rol_new)
        # Safety: ensure at least one sector and one role remain
        if not (cats & SECTORS):
            cats.add('commercial')
        if not (cats & ROLES):
            cats.add('investment-firm')

        s['categories'] = list(cats)
        for c2 in (sec_new + rol_new):
            distribution_added[c2] += 1
        changed += 1

    with open(DB, 'w') as f: json.dump(db, f, ensure_ascii=False)

    print(f'Sites changed:      {changed}')
    print(f'No cached text:     {no_text}')
    print(f'No keyword signal:  {no_signal}')
    print()
    print('New tags added per category:')
    for cat, n in distribution_added.most_common():
        print(f'  {cat:30s} +{n}')

    # Final distribution
    print()
    final = Counter()
    for s in sites:
        for c in s.get('categories', []):
            final[c] += 1
    print('Final distribution (all 5505 sites):')
    for k, v in final.most_common():
        print(f'  {k:30s} {v}')


if __name__ == '__main__':
    main()
