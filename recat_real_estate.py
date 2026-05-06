"""
recat_real_estate.py — Re-categorize real_estate_db.json with the fixed
20-category taxonomy (8 sectors, 8 roles, 4 regions).

- Region is deterministic by TLD.
- Sector + Role: heuristic pass on hostname; remaining sites batched
  through Groq (40 per request).
- Cache responses in recat_cache.json keyed by host.
- Save the output every 200 AI responses.
- Preserves url, host, title, keywords, ticker, ticker_exchange.
"""

import os
import json
import re
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).parent
DB_FILE = ROOT / 'real_estate_db.json'
CACHE_FILE = ROOT / 'recat_cache.json'

# ── Groq config (mirrors discovery.py) ────────────────────────
GROQ_API = 'https://api.groq.com/openai/v1/chat/completions'
GROQ_KEY = os.environ.get('GROQ_KEY', '')
GROQ_MODEL = 'llama-3.3-70b-versatile'

BATCH_SIZE = 40
SAVE_EVERY = 200  # save after this many AI responses applied

# ── Taxonomy ──────────────────────────────────────────────────
SECTORS = [
    'residential', 'commercial', 'industrial', 'hospitality',
    'healthcare-real-estate', 'land-development',
    'data-center-infra', 'agriculture-rural',
]
ROLES = [
    'reit', 'private-equity-fund', 'investment-firm',
    'property-management', 'brokerage', 'development-construction',
    'architecture-design', 'proptech',
]
REGIONS = [
    'real-estate-japan', 'real-estate-europe',
    'real-estate-asia-pacific', 'real-estate-americas',
]
ALL_SECTOR = set(SECTORS)
ALL_ROLE = set(ROLES)

CATEGORY_META = {
    # Sectors
    'residential': {
        'description': 'Homes, apartments, condos, multifamily and single-family rental real estate.',
        'keywords': ['home', 'apartment', 'condo', 'house', 'residential',
                     'multifamily', 'rental', 'tenant', 'lease', 'housing',
                     'flat', 'townhome', 'community', 'living'],
    },
    'commercial': {
        'description': 'Office buildings, retail spaces, shopping centers and mixed-use commercial property.',
        'keywords': ['office', 'retail', 'commercial', 'mall', 'plaza',
                     'shopping', 'mixed-use', 'tower', 'workplace', 'corporate',
                     'storefront', 'CBD', 'tenant'],
    },
    'industrial': {
        'description': 'Warehouses, logistics, distribution centers, fulfillment and manufacturing facilities.',
        'keywords': ['warehouse', 'logistics', 'industrial', 'distribution',
                     'fulfillment', 'manufacturing', 'factory', 'storage',
                     'cold-storage', 'depot', 'supply-chain', 'cargo'],
    },
    'hospitality': {
        'description': 'Hotels, resorts, vacation rentals and leisure lodging.',
        'keywords': ['hotel', 'resort', 'hospitality', 'lodging', 'inn',
                     'vacation', 'travel', 'tourism', 'leisure', 'suites',
                     'ryokan', 'spa', 'rooms'],
    },
    'healthcare-real-estate': {
        'description': 'Senior living, medical office buildings, hospitals and care facilities.',
        'keywords': ['hospital', 'medical', 'senior', 'healthcare', 'clinic',
                     'nursing', 'care', 'wellness', 'assisted-living', 'rehab',
                     'pharmacy', 'biotech', 'health'],
    },
    'land-development': {
        'description': 'Raw land, land banking, master-planned communities and subdivisions.',
        'keywords': ['land', 'lot', 'parcel', 'subdivision', 'masterplan',
                     'community', 'plat', 'tract', 'development', 'acreage',
                     'zoning', 'survey'],
    },
    'data-center-infra': {
        'description': 'Data centers, telecom towers and fiber infrastructure real estate.',
        'keywords': ['datacenter', 'colocation', 'cloud', 'tower', 'fiber',
                     'infrastructure', 'edge', 'server', 'hyperscale',
                     'telecom', 'network', 'rack'],
    },
    'agriculture-rural': {
        'description': 'Farmland, ranchland, timberland and agricultural real estate.',
        'keywords': ['farm', 'ranch', 'agriculture', 'timber', 'crop',
                     'rural', 'orchard', 'vineyard', 'pasture', 'farmland',
                     'agribusiness', 'forestry'],
    },
    # Roles
    'reit': {
        'description': 'Publicly traded Real Estate Investment Trusts.',
        'keywords': ['REIT', 'trust', 'dividend', 'listed', 'ticker',
                     'shareholder', 'public', 'distribution', 'NAV',
                     'portfolio', 'income'],
    },
    'private-equity-fund': {
        'description': 'Private real estate funds, family offices and club deals.',
        'keywords': ['fund', 'partners', 'capital', 'equity', 'private',
                     'LP', 'GP', 'family-office', 'club', 'allocation',
                     'IRR', 'closed-end'],
    },
    'investment-firm': {
        'description': 'Capital management firms, investment platforms, syndication and crowdfunding.',
        'keywords': ['investment', 'capital', 'asset', 'management',
                     'platform', 'syndication', 'crowdfunding', 'investor',
                     'wealth', 'advisory', 'finance', 'group'],
    },
    'property-management': {
        'description': 'Companies that manage properties on behalf of owners.',
        'keywords': ['management', 'manager', 'leasing', 'maintenance',
                     'operations', 'tenant', 'rent', 'building', 'service',
                     'concierge', 'facility', 'HOA'],
    },
    'brokerage': {
        'description': 'Buy/sell intermediaries, real estate agencies and listing platforms.',
        'keywords': ['realty', 'realtor', 'brokerage', 'broker', 'agent',
                     'agency', 'listing', 'MLS', 'estate', 'homes', 'sale',
                     'buy', 'sell', 'realestate'],
    },
    'development-construction': {
        'description': 'Builders, developers, general contractors and project sponsors.',
        'keywords': ['developer', 'development', 'builder', 'construction',
                     'contractor', 'projects', 'group', 'homes', 'build',
                     'general-contractor', 'sponsor', 'engineering'],
    },
    'architecture-design': {
        'description': 'Architects, urban planners and interior designers.',
        'keywords': ['architect', 'architecture', 'design', 'studio',
                     'planning', 'interior', 'urban', 'designer', 'planner',
                     'atelier', 'workshop', 'arch'],
    },
    'proptech': {
        'description': 'Software, SaaS, data and technology platforms serving real estate.',
        'keywords': ['proptech', 'software', 'SaaS', 'app', 'platform',
                     'data', 'AI', 'technology', 'tech', 'analytics',
                     'API', 'CRM', 'automation', 'digital'],
    },
    # Regions
    'real-estate-japan': {
        'description': 'Real estate companies and properties in Japan.',
        'keywords': ['japan', 'fudosan', 'tokyo', 'osaka', 'jp', 'mansion',
                     'apaato', 'reit-japan', 'kabushiki', 'kk',
                     'jinkou', 'prefecture'],
    },
    'real-estate-europe': {
        'description': 'Real estate companies and properties across Europe and the UK.',
        'keywords': ['europe', 'uk', 'london', 'germany', 'france', 'spain',
                     'italy', 'netherlands', 'paris', 'berlin', 'eu',
                     'switzerland', 'ireland'],
    },
    'real-estate-asia-pacific': {
        'description': 'Real estate companies and properties across the Asia-Pacific region.',
        'keywords': ['asia', 'pacific', 'singapore', 'hong-kong', 'sydney',
                     'australia', 'shanghai', 'beijing', 'seoul', 'taipei',
                     'malaysia', 'indonesia', 'thailand', 'apac'],
    },
    'real-estate-americas': {
        'description': 'Real estate companies and properties across North, Central and South America.',
        'keywords': ['america', 'usa', 'canada', 'brazil', 'mexico',
                     'newyork', 'losangeles', 'toronto', 'chicago', 'miami',
                     'sao-paulo', 'latam', 'states'],
    },
}

assert set(CATEGORY_META.keys()) == set(SECTORS + ROLES + REGIONS), \
    'CATEGORY_META keys mismatch'

# ── Region by TLD ─────────────────────────────────────────────
TLD_JAPAN = {'jp', 'co.jp', 'or.jp', 'ne.jp', 'ac.jp', 'go.jp'}
TLD_EUROPE = {
    'uk', 'co.uk', 'org.uk', 'ac.uk', 'me.uk', 'de', 'fr', 'it',
    'es', 'pt', 'ch', 'nl', 'se', 'eu', 'at', 'ie', 'be', 'dk', 'no',
    'fi', 'pl', 'cz', 'gr', 'lu', 'is', 'hu', 'sk', 'ee', 'lv', 'lt',
    'ro', 'bg', 'hr', 'si',
}
TLD_APAC = {
    'hk', 'com.hk', 'sg', 'com.sg', 'my', 'com.my', 'cn', 'com.cn',
    'tw', 'com.tw', 'kr', 'co.kr', 'id', 'co.id', 'th', 'co.th',
    'au', 'com.au', 'nz', 'co.nz', 'ph', 'com.ph', 'vn', 'com.vn',
    'in', 'co.in', 'pk', 'com.pk', 'lk', 'lk',
}
TLD_AMERICAS = {
    'us', 'ca', 'com.br', 'br', 'com.mx', 'mx', 'cl', 'co', 'pe',
    'ar', 'com.ar', 've', 'uy', 'py', 'bo', 'ec', 'cr', 'gt', 'pa',
    'com.co',
}
# Generic gTLDs default to Americas (catch-all)
TLD_GENERIC_AMERICAS = {
    'com', 'net', 'org', 'io', 'biz', 'info', 'co', 'us',
    'app', 'tech', 'realty', 'house', 'homes', 'estate', 'properties',
    'cloud', 'group', 'capital', 'invest', 'fund', 'agency', 'company',
    'pro', 'live', 'land', 'build', 'design', 'studio', 'consulting',
    'global', 'world', 'online', 'site', 'website', 'space', 'xyz',
    'hk',  # already covered, fallthrough safe
}


def detect_region(host: str) -> str:
    h = host.lower().strip('.')
    if h.startswith('www.'):
        h = h[4:]
    parts = h.split('.')
    # try multi-part TLD (last 2)
    last2 = '.'.join(parts[-2:]) if len(parts) >= 2 else ''
    last1 = parts[-1] if parts else ''

    if last2 in TLD_JAPAN or last1 in TLD_JAPAN:
        return 'real-estate-japan'
    if last2 in TLD_EUROPE or last1 in TLD_EUROPE:
        return 'real-estate-europe'
    if last2 in TLD_APAC or last1 in TLD_APAC:
        return 'real-estate-asia-pacific'
    if last2 in TLD_AMERICAS or last1 in TLD_AMERICAS:
        return 'real-estate-americas'
    # default catch-all
    return 'real-estate-americas'


# ── Heuristic patterns (host-based) ───────────────────────────
# Compiled patterns: list of (regex, [sectors], [roles])
HEURISTIC_PATTERNS = [
    # REIT
    (re.compile(r'reit', re.I), [], ['reit']),
    # Hospitality
    (re.compile(r'hotel|resort|inn\b|ryokan|hospitality|lodge|lodging|suites|stay\w*', re.I),
     ['hospitality'], []),
    (re.compile(r'vacationrental|airbnb|holidayhome|villas?', re.I),
     ['hospitality'], []),
    # Healthcare
    (re.compile(r'hospital|medical|seniorliving|seniorscare|nursinghome|healthcare|caregroup|clinic|medbuild|medoffice', re.I),
     ['healthcare-real-estate'], []),
    # Industrial / Logistics
    (re.compile(r'logistic|warehous|industrial|distrib|fulfilment|fulfillment|coldstorage|freight|cargo|supplychain', re.I),
     ['industrial'], []),
    # Data centers
    (re.compile(r'datacenter|datacentre|colo\b|colocation|hyperscale|edgedc|fibrenet|fiberinfra', re.I),
     ['data-center-infra'], []),
    # Agriculture
    (re.compile(r'farmland|farms?\b|ranch|timber|agriculture|agri\b|vineyard|orchard|forestry', re.I),
     ['agriculture-rural'], []),
    # Land/dev
    (re.compile(r'landbank|landdev|masterplan|subdivision|landco', re.I),
     ['land-development'], []),
    # Residential
    (re.compile(r'apartment|residential|multifamily|condos?|townhomes?|housing|homesgroup|residenc|livingapt', re.I),
     ['residential'], []),
    # Commercial
    (re.compile(r'office\b|retail\b|commercialre|mixeduse|shoppingcenter|plaza\b|mall\b|workspace', re.I),
     ['commercial'], []),
    # Roles
    (re.compile(r'realty|realtor|realestate|homesales|propsearch|listings?\b|estateagents?', re.I),
     [], ['brokerage']),
    (re.compile(r'propertymanagement|propmanagement|propmanager|leasingmgmt|hoa\b', re.I),
     [], ['property-management']),
    (re.compile(r'developer|developmentgroup|builders?\b|construction|contractor|builds?\b|homebuilders?', re.I),
     [], ['development-construction']),
    (re.compile(r'architect|architecture|designstudio|urbanplanning|interiordesign|atelier', re.I),
     [], ['architecture-design']),
    (re.compile(r'proptech|propsoftware|saas\b|propertytech|listingplatform|crmre|estatesoftware', re.I),
     [], ['proptech']),
    (re.compile(r'capital\b|partners\b|fund\b|equity\b|asset(?:management|s)?|investmentgroup|holdings\b|wealth\b|invest\b', re.I),
     [], ['investment-firm']),
    (re.compile(r'privateequity|familyoffice', re.I),
     [], ['private-equity-fund']),
    # Japan-specific keywords
    (re.compile(r'fudosan|jutaku|mansion(?!st)|sumai|chintai|jisho', re.I),
     ['residential'], []),
    (re.compile(r'jreit', re.I),
     [], ['reit']),
]


def heuristic_categorize(host: str):
    """Return (sectors_set, roles_set) inferred from hostname."""
    h = host.lower()
    if h.startswith('www.'):
        h = h[4:]
    sectors, roles = set(), set()
    for pat, secs, rls in HEURISTIC_PATTERNS:
        if pat.search(h):
            sectors.update(secs)
            roles.update(rls)
    # cap to 2 each (keep order: by SECTORS / ROLES list order)
    sec_out = [s for s in SECTORS if s in sectors][:2]
    role_out = [r for r in ROLES if r in roles][:2]
    return sec_out, role_out


# ── Cache ────────────────────────────────────────────────────
def load_cache():
    if CACHE_FILE.exists():
        try:
            return json.loads(CACHE_FILE.read_text())
        except Exception:
            return {}
    return {}


def save_cache(cache):
    tmp = CACHE_FILE.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(cache, indent=2))
    tmp.replace(CACHE_FILE)


# ── Groq batch ────────────────────────────────────────────────
PROMPT_HEADER = (
    "You are categorizing real estate company websites for a directory.\n\n"
    "For each site, choose 1–2 SECTORS and 1–2 ROLES from these "
    "fixed lists:\n\n"
    f"SECTORS: {', '.join(SECTORS)}\n"
    f"ROLES:   {', '.join(ROLES)}\n\n"
    "If you cannot tell from the domain alone, default to [\"commercial\"] "
    "and [\"investment-firm\"] (the most common combination).\n\n"
    "Reply with ONLY a JSON object: "
    "{\"site_index\": {\"sectors\": [...], \"roles\": [...]}, ...}\n\n"
    "Sites:\n"
)


def call_groq(batch_hosts):
    """Call Groq with a batch of hostnames. Returns parsed dict.
    Raises HTTPError(429) with Retry-After when rate-limited."""
    lines = [f'{i+1}. {h}' for i, h in enumerate(batch_hosts)]
    prompt = PROMPT_HEADER + '\n'.join(lines)
    req_data = json.dumps({
        'model': GROQ_MODEL,
        'messages': [{'role': 'user', 'content': prompt}],
        'temperature': 0.2,
        'max_tokens': 1500,
    }).encode()
    req = urllib.request.Request(GROQ_API, data=req_data, headers={
        'Content-Type': 'application/json',
        'Authorization': f'Bearer {GROQ_KEY}',
        'User-Agent': 'condo/1.0',
    })
    resp = urllib.request.urlopen(req, timeout=90)
    result = json.loads(resp.read())
    content = result['choices'][0]['message']['content'].strip()
    # strip fences
    if content.startswith('```'):
        content = content.split('\n', 1)[1] if '\n' in content else content[3:]
    if content.endswith('```'):
        content = content[:-3]
    if content.lower().startswith('json'):
        content = content[4:]
    return json.loads(content.strip())


def _retry_after_seconds(err):
    """Best-effort extraction of Retry-After from an HTTPError."""
    try:
        ra = err.headers.get('Retry-After') if err.headers else None
        if ra:
            try:
                return float(ra)
            except ValueError:
                pass
        # parse body for {"error": {"message": "...try again in 13.4s..."}}
        body = err.read().decode('utf-8', 'replace')
        m = re.search(r'try again in ([0-9.]+)s', body)
        if m:
            return float(m.group(1))
    except Exception:
        pass
    return None


def safe_call_groq(batch_hosts):
    """Call Groq with retry + 429 backoff. Returns parsed dict or None."""
    max_attempts = 6
    for attempt in range(1, max_attempts + 1):
        try:
            return call_groq(batch_hosts)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                wait = _retry_after_seconds(e) or (2 ** attempt)
                wait = min(wait + 0.5, 90.0)
                print(f'  [batch] rate-limited (attempt {attempt}), '
                      f'sleeping {wait:.1f}s', flush=True)
                time.sleep(wait)
                continue
            print(f'  [batch] attempt {attempt} HTTPError {e.code}: {e}',
                  flush=True)
            time.sleep(2 ** attempt)
        except Exception as e:
            print(f'  [batch] attempt {attempt} failed: {e}', flush=True)
            time.sleep(2 ** attempt)
    return None


def normalize_ai_result(parsed, batch_hosts):
    """Convert parsed JSON to {host: (sectors, roles)} with validation."""
    out = {}
    if not isinstance(parsed, dict):
        return out
    for k, v in parsed.items():
        # k is "1".."40" (or int)
        try:
            idx = int(str(k).strip()) - 1
        except Exception:
            continue
        if not (0 <= idx < len(batch_hosts)):
            continue
        if not isinstance(v, dict):
            continue
        secs = v.get('sectors') or []
        rls = v.get('roles') or []
        if not isinstance(secs, list):
            secs = []
        if not isinstance(rls, list):
            rls = []
        secs = [s for s in secs if s in ALL_SECTOR][:2]
        rls = [r for r in rls if r in ALL_ROLE][:2]
        if not secs:
            secs = ['commercial']
        if not rls:
            rls = ['investment-firm']
        out[batch_hosts[idx]] = (secs, rls)
    return out


# ── Main ─────────────────────────────────────────────────────
def main():
    print(f'[recat] loading {DB_FILE}')
    db = json.loads(DB_FILE.read_text())
    sites = db.get('sites', [])
    print(f'[recat] {len(sites)} sites loaded')

    cache = load_cache()
    print(f'[recat] cache has {len(cache)} hosts')

    # Pass 1: region (always) + heuristic sector/role
    regions_done = 0
    heuristic_full = 0  # got both sector and role from heuristics
    heuristic_partial = 0
    needs_ai_hosts = []  # hosts that need AI for sector or role
    site_state = []  # parallel list of (sectors, roles, region)

    for s in sites:
        host = s.get('host', '')
        region = detect_region(host)
        regions_done += 1
        sec, rol = heuristic_categorize(host)
        if sec and rol:
            heuristic_full += 1
        elif sec or rol:
            heuristic_partial += 1
        site_state.append([list(sec), list(rol), region])

    print(f'[recat] heuristic: {heuristic_full} full, '
          f'{heuristic_partial} partial, '
          f'{len(sites) - heuristic_full - heuristic_partial} none')

    # Pass 2: AI for any site missing either sector or role
    for i, s in enumerate(sites):
        sec, rol, _ = site_state[i]
        if sec and rol:
            continue
        host = s.get('host', '')
        if host in cache:
            cs, cr = cache[host]
            cs = [x for x in cs if x in ALL_SECTOR]
            cr = [x for x in cr if x in ALL_ROLE]
            if not cs:
                cs = ['commercial']
            if not cr:
                cr = ['investment-firm']
            site_state[i][0] = cs
            site_state[i][1] = cr
            continue
        needs_ai_hosts.append((i, host))

    print(f'[recat] {len(needs_ai_hosts)} sites need AI categorization '
          f'(after cache: {len(cache)} hits already applied)')

    # AI batches
    ai_applied = 0
    save_counter = 0

    def flush_save():
        # apply current site_state into db structures and save
        for j, st in enumerate(site_state):
            sec, rol, reg = st
            if not sec:
                sec = ['commercial']
            if not rol:
                rol = ['investment-firm']
            cats = []
            for x in sec:
                if x not in cats:
                    cats.append(x)
            for x in rol:
                if x not in cats:
                    cats.append(x)
            if reg not in cats:
                cats.append(reg)
            sites[j]['categories'] = cats
        db['sites'] = sites
        db['categories'] = CATEGORY_META
        tmp = DB_FILE.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(db, ensure_ascii=False, indent=2))
        tmp.replace(DB_FILE)

    total_batches = (len(needs_ai_hosts) + BATCH_SIZE - 1) // BATCH_SIZE
    for bi in range(0, len(needs_ai_hosts), BATCH_SIZE):
        batch = needs_ai_hosts[bi:bi + BATCH_SIZE]
        batch_hosts = [h for _, h in batch]
        bnum = bi // BATCH_SIZE + 1
        parsed = safe_call_groq(batch_hosts)
        if parsed is None:
            print(f'  [batch {bnum}/{total_batches}] failed twice, '
                  f'falling back to defaults for {len(batch)} sites',
                  flush=True)
            results = {h: (['commercial'], ['investment-firm']) for h in batch_hosts}
        else:
            results = normalize_ai_result(parsed, batch_hosts)
            # any missing get defaults
            for h in batch_hosts:
                if h not in results:
                    results[h] = (['commercial'], ['investment-firm'])

        # apply
        for (idx, host) in batch:
            secs, rls = results[host]
            site_state[idx][0] = secs
            site_state[idx][1] = rls
            cache[host] = [secs, rls]
            ai_applied += 1
            save_counter += 1

        print(f'  [batch {bnum}/{total_batches}] applied '
              f'{len(batch)} sites (total AI: {ai_applied})',
              flush=True)

        # checkpoint
        if save_counter >= SAVE_EVERY:
            save_cache(cache)
            flush_save()
            print(f'  [checkpoint] cache + db saved (after {ai_applied} AI sites)',
                  flush=True)
            save_counter = 0

    # Final save
    save_cache(cache)
    flush_save()

    # Summary
    print()
    print('=== SUMMARY ===')
    print(f'Total sites: {len(sites)}')
    cnt = Counter()
    multi_cat = []
    ticker_kept = 0
    ticker_ex_kept = 0
    for s in sites:
        for c in s.get('categories', []):
            cnt[c] += 1
        multi_cat.append(len(s.get('categories', [])))
        if 'ticker' in s:
            ticker_kept += 1
        if 'ticker_exchange' in s:
            ticker_ex_kept += 1

    print(f'Tickers preserved: {ticker_kept} (was 944)')
    print(f'Ticker exchanges preserved: {ticker_ex_kept} (was 944)')
    print(f'Avg categories per site: {sum(multi_cat)/len(multi_cat):.2f}')
    print(f'Min/Max categories per site: {min(multi_cat)} / {max(multi_cat)}')

    print()
    print('Distribution per category:')
    print('-- SECTORS --')
    for c in SECTORS:
        print(f'  {c:32s} {cnt.get(c, 0):6d}')
    print('-- ROLES --')
    for c in ROLES:
        print(f'  {c:32s} {cnt.get(c, 0):6d}')
    print('-- REGIONS --')
    for c in REGIONS:
        print(f'  {c:32s} {cnt.get(c, 0):6d}')

    heuristic_only = sum(
        1 for s in sites if s.get('host', '') not in cache
    )
    print()
    print(f'AI categorized hosts in cache: {len(cache)}')
    print(f'Heuristic-only sites (no AI needed): {heuristic_only}')
    print()
    print(f'[recat] DONE')


if __name__ == '__main__':
    main()
