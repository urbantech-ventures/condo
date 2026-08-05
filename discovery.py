"""
discovery.py — Self-sustaining site discovery pipeline for .condo

Polls YaCy Solr for new hostnames, extracts keywords locally via TF-IDF,
batches AI calls for categorization + translation, and adds sites to the
directory automatically.

Usage:
    Called from server.py as a background thread.
    Can also be run standalone for testing: python3 discovery.py
"""

import os
import json
import math
import re
import time
import threading
import urllib.request
import urllib.parse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from openai import OpenAI

YACY_URL = 'http://localhost:8090'
SITES_FILE = Path(__file__).parent / 'sites.json'
QUEUE_FILE = Path(__file__).parent / 'discovery_queue.json'

SITE_CAP = 20_000
BATCH_SIZE = 10         # sites per AI categorization call (réduit pour Ollama/llama3.2)
DISCOVERY_INTERVAL = 600  # check for new hosts every 10 minutes
BATCH_INTERVAL = 3600     # run batch categorization every hour

# ── Whitelist : seuls ces domaines sont autorisés dans sites.json ──────────
ALLOWED_HOSTNAMES = {
    'dfamerica.com', 'dfitaly.com', 'dgh-hk.com', 'dh-realestate.jp', 'dhbholding.com',
    'digitalcorereit.com', 'dils.com', 'dinkelacker-ag.de', 'dirc.ae', 'discoverylandco.com',
    'divcowest.com', 'dkproperties.com.my', 'dldc.com.cn', 'dlinvest.pl', 'dlpr.co.jp',
    'dmginvestments.com', 'domagroup.com.au', 'domicil-group.de', 'donatiimmobiliaregroup.com',
    'dongbucorp.com', 'dorsett.com', 'douglasdevelopment.com', 'douji-c.com', 'dpipartners.co.jp',
    'draft-japan.net', 'dream-dhr.com', 'dream.ca', 'dresden-invest.com',
    'drevercapitalmanagement.com', 'drhc.com', 'drm-drm.com', 'drmamerica.com',
    'dsrealestate.co.uk', 'dtre.com', 'dtxs.com', 'dukemountcapitalplc.com', 'dunmoore.co.uk',
    'dunningcapital.com', 'duplex-g.co.jp', 'dutaanggadarealty.com', 'dutaland.com.my',
    'dweckproperties.com', 'dyna888.com', 'dynastyholding.com', 'e-grand.co.jp', 'e-mifuku.co.jp',
    'e-rockwell.com', 'e-sunpia.co.jp', 'eastdilsecured.com', 'easterlyreit.com',
    'easternandoriental.com', 'eastgroup.net', 'eastwood.uk.net', 'ebgca.com.hk', 'ebois.co.jp',
    'ecajapan.com', 'echelonproperty.co', 'eclipsehotelsgroup.com', 'ecoprop.co.jp', 'ecoworld.my',
    'ecoworldinternational.com', 'edens.com', 'edgevl.com.au', 'eg.com.au', 'egh.com.hk',
    'egwam.com', 'ehproperty.com.my', 'ekovest.com.my', 'eldev.com.sg', 'electra-re.com',
    'elevee.id', 'elionpartners.com', 'elitz-holdings.co.jp', 'elmecommunities.com',
    'elwoodfunds.com', 'elysianresidences.com', 'emi-nk.com', 'eminence-partners.com',
    'emira.co.za', 'emlakkonut.com.tr', 'en.aoyuan.com.cn', 'en.aoyuanjksh.com',
    'en.argylehotels.com', 'en.asrrealestate.nl', 'en.cnhuafag.com', 'en.eehjapan.com',
    'en.gemdalepi.com', 'en.jinkeservice.com', 'en.ming-fa.com', 'en.onewo.com',
    'en.uninest-japan.com', 'en.weiyeholdings.com', 'en.yincheng.hk', 'en.zensunenterprises.com',
    'energyshares.jp', 'enewill.com', 'eng.booyoung.co.kr', 'eng.daishin.com',
    'engelhardt.group', 'english.bucg.com', 'english.ktcu.or.kr',
}

OPENAI_API_KEY = 'ollama'  # Ollama n'a pas besoin de vraie clé
OPENAI_MODEL = 'llama3.2'

# Client OpenAI (initialisé une seule fois)
_openai_client = None

def _get_openai_client():
    """Retourne (ou crée) le client OpenAI."""
    global _openai_client
    if _openai_client is None:
        _openai_client = OpenAI(base_url='http://localhost:11434/v1', api_key='ollama')
    return _openai_client


# ── Stopwords ─────────────────────────────────────────────────

# Minimal EN stopwords (high-frequency, no semantic value)
STOPWORDS_EN = frozenset("""
a about above after again against all am an and any are aren't as at be
because been before being below between both but by can cannot could couldn't
did didn't do does doesn't doing don't down during each few for from further
get got had hadn't has hasn't have haven't having he he'd he'll he's her here
here's hers herself him himself his how how's i i'd i'll i'm i've if in into
is isn't it it's its itself just let's me might more most mustn't my myself no
nor not of off on once only or other ought our ours ourselves out over own same
shan't she she'd she'll she's should shouldn't so some such than that that's
the their theirs them themselves then there there's these they they'd they'll
they're they've this those through to too under until up us very was wasn't we
we'd we'll we're we've were weren't what what's when when's where where's which
while who who's whom why why's will with won't would wouldn't you you'd you'll
you're you've your yours yourself yourselves also like just even still one two
new use make get can way back also many well also however using used may per
via also without within using also also been being much now see also well
also click here read more next previous page home skip main content menu close
open search site web http https www com org net html htm php asp jsp
copyright rights reserved privacy policy terms conditions contact us help faq
support about blog news press media follow share twitter facebook linkedin
""".split())

# Common JP particles/filler (hiragana fragments and particles)
STOPWORDS_JA = frozenset("""
の に は を た が で て と し れ さ ある いる する から なる こと よう これ
それ ため もの ない ます です また ており され され から まで よる べき
あり なっ まし その この ため られ でき その また その ので における
として への なった ている できる について しかし ものの さらに
して てい いま ていま います ました しま した ため てお おり
ため られ きま でき きます ってい ること
及び 及ぶ 以上 以下 以内 れた した
""".split())

# Common ZH stopwords
STOPWORDS_ZH = frozenset("""
的 了 在 是 我 有 和 就 不 人 都 一 一个 上 也 很 到 说 要 去 你 会 着
没有 看 好 自己 这 他 她 它 们 那 些 什么 没 把 让 被 从 以 而 为 对
""".split())

# Web boilerplate patterns to strip
BOILERPLATE_RE = re.compile(
    r'(?:copyright|©|all rights reserved|privacy policy|cookie|terms of use'
    r'|terms and conditions|site map|powered by|\.{3,})',
    re.IGNORECASE
)


# ── Real-Estate DB (curated 5500 properties/REITs/capital firms) ────

REALESTATE_DB_FILE = Path(__file__).parent / 'real_estate_db.json'
_realestate_cache = None

def _load_realestate_db():
    """Load and cache the real estate site database."""
    global _realestate_cache
    if _realestate_cache is not None:
        return _realestate_cache
    if not REALESTATE_DB_FILE.exists():
        _realestate_cache = {'sites': [], 'categories': {}}
        return _realestate_cache
    try:
        with open(REALESTATE_DB_FILE) as f:
            _realestate_cache = json.load(f)
        return _realestate_cache
    except Exception as e:
        print(f'[REALESTATE] Failed to load DB: {e}', flush=True)
        _realestate_cache = {'sites': [], 'categories': {}}
        return _realestate_cache


def _norm_cat(s):
    """Normalize category for matching: lowercase, spaces ↔ dashes."""
    return (s or '').lower().replace(' ', '-').replace('_', '-').strip()


def discover_realestate_db(keywords=None, category_match=None, max_results=200):
    """Search the curated real-estate database.
    Matches by category slug (if it exists) and/or keyword overlap with site keywords.
    Category matching is tolerant of spaces vs dashes ('real estate' == 'real-estate').
    Returns list of {url, title, host, keywords, categories, ticker, _source}."""
    db = _load_realestate_db()
    sites = db.get('sites', [])
    if not sites:
        return []

    keywords = [k.lower() for k in (keywords or [])]
    kw_set = set(keywords)
    cat_norm = _norm_cat(category_match) if category_match else ''

    matches = []
    for site in sites:
        score = 0
        site_cats_norm = [_norm_cat(c) for c in site.get('categories', [])]
        if cat_norm:
            if cat_norm in site_cats_norm:
                score += 5
            else:
                # Partial match (e.g., 'real-estate-japan' matches when user asks 'real-estate')
                for sc in site_cats_norm:
                    if cat_norm in sc or sc in cat_norm:
                        score += 2
                        break
        # Keyword overlap
        site_kws = set(k.lower() for k in site.get('keywords', []))
        overlap = kw_set & site_kws
        score += len(overlap) * 2

        if score > 0:
            matches.append((score, site))

    # Sort by relevance, take top N
    matches.sort(key=lambda x: -x[0])
    out = []
    for score, site in matches[:max_results]:
        url = site.get('url') or f'https://{site.get("host", "")}'
        out.append({
            'url': url,
            'title': site.get('title', site.get('host', '')),
            'host': site.get('host', ''),
            'keywords': site.get('keywords', []),
            'categories': site.get('categories', []),
            'description': site.get('description', ''),
            'ticker': site.get('ticker'),
            'ticker_exchange': site.get('ticker_exchange'),
            '_source': 'realestate',
            '_score': score,
        })
    return out


# ── Wikidata Company Discovery ───────────────────────────────

WIKIDATA_SPARQL = 'https://query.wikidata.org/sparql'

def discover_companies_wikidata(keywords, max_results=50):
    """Search Wikidata for real companies/organizations matching keywords.
    Uses the fast wbsearchentities API + property lookup.
    Returns list of {url, title, host, description} for verified businesses."""
    results = []
    seen_hosts = set()

    for kw in keywords[:8]:
        try:
            # Step 1: Fast entity search
            search_url = (
                'https://www.wikidata.org/w/api.php?action=wbsearchentities'
                f'&search={urllib.parse.quote(kw)}&language=en&type=item&limit=20&format=json'
            )
            req = urllib.request.Request(search_url, headers={
                'User-Agent': 'condo-directory/1.0 (web directory project)'
            })
            resp = urllib.request.urlopen(req, timeout=10)
            entities = json.loads(resp.read()).get('search', [])

            # Step 2: For each entity, check if it has an official website (P856)
            qids = [e['id'] for e in entities[:15]]
            if not qids:
                continue

            props_url = (
                'https://www.wikidata.org/w/api.php?action=wbgetentities'
                f'&ids={"|".join(qids)}&props=claims|labels|descriptions&languages=en&format=json'
            )
            req2 = urllib.request.Request(props_url, headers={
                'User-Agent': 'condo-directory/1.0 (web directory project)'
            })
            resp2 = urllib.request.urlopen(req2, timeout=10)
            ents = json.loads(resp2.read()).get('entities', {})

            for qid, ent in ents.items():
                claims = ent.get('claims', {})
                # Must have official website (P856)
                if 'P856' not in claims:
                    continue
                # Check it's some kind of org/company (P31 = instance of)
                instance_of = claims.get('P31', [])
                # Known company/org types
                org_types = {'Q4830453', 'Q43229', 'Q783794', 'Q6881511', 'Q891723',
                             'Q163740', 'Q3918', 'Q7075', 'Q431289', 'Q178706',
                             'Q1058914', 'Q161726', 'Q740752', 'Q167037', 'Q11032',
                             'Q1365712', 'Q3914', 'Q15265344', 'Q1530022'}
                is_org = False
                for inst in instance_of:
                    try:
                        val = inst['mainsnak']['datavalue']['value']['id']
                        if val in org_types:
                            is_org = True
                            break
                    except (KeyError, TypeError):
                        pass
                if not is_org:
                    continue

                url_val = claims['P856'][0].get('mainsnak', {}).get('datavalue', {}).get('value', '')
                if not url_val:
                    continue
                try:
                    host = urlparse(url_val).hostname
                except Exception:
                    continue
                if not host or host in seen_hosts:
                    continue

                label = ent.get('labels', {}).get('en', {}).get('value', '')
                desc = ent.get('descriptions', {}).get('en', {}).get('value', '')
                if not label:
                    continue

                seen_hosts.add(host)
                results.append({
                    'url': url_val,
                    'title': label,
                    'host': host,
                    'description': desc or '',
                    '_source': 'wikidata',
                })
                if len(results) >= max_results:
                    return results
        except Exception as e:
            print(f'[WIKIDATA] Search failed for "{kw}": {e}', flush=True)
            continue
        time.sleep(0.5)

    return results


def discover_companies_by_industry(industry_keyword, max_results=100):
    """Search Wikidata for companies in a specific industry via simple SPARQL.
    Avoids expensive P279* traversal by matching industry labels directly."""
    try:
        # Simple query: companies with industry property matching keyword
        query = (
            'SELECT DISTINCT ?item ?itemLabel ?website ?itemDescription WHERE {'
            '  ?item wdt:P31 wd:Q4830453 .'
            '  ?item wdt:P856 ?website .'
            '  ?item wdt:P452 ?industry .'
            '  ?industry rdfs:label ?indLabel . FILTER(LANG(?indLabel) = "en")'
            '  FILTER(CONTAINS(LCASE(?indLabel), "' + industry_keyword.lower().replace('"', '') + '"))'
            '  SERVICE wikibase:label { bd:serviceParam wikibase:language "en" }'
            '} LIMIT ' + str(max_results)
        )
        params = urllib.parse.urlencode({'query': query, 'format': 'json'})
        req = urllib.request.Request(
            f'{WIKIDATA_SPARQL}?{params}',
            headers={'User-Agent': 'condo-directory/1.0 (web directory project)', 'Accept': 'application/json'}
        )
        resp = urllib.request.urlopen(req, timeout=12)
        data = json.loads(resp.read())

        results = []
        seen = set()
        for binding in data.get('results', {}).get('bindings', []):
            url = binding.get('website', {}).get('value', '')
            label = binding.get('itemLabel', {}).get('value', '')
            desc = binding.get('itemDescription', {}).get('value', '')
            if not url or not label:
                continue
            try:
                host = urlparse(url).hostname
            except Exception:
                continue
            if not host or host in seen:
                continue
            seen.add(host)
            results.append({
                'url': url,
                'title': label,
                'host': host,
                'description': desc or '',
                '_source': 'wikidata',
            })
        return results
    except Exception as e:
        print(f'[WIKIDATA] Industry query failed for "{industry_keyword}": {e}', flush=True)
        # Fallback: try simpler entity search
        return discover_companies_wikidata([industry_keyword], max_results=max_results)


# ── TF-IDF Keyword Extraction ────────────────────────────────

def _tokenize(text):
    """Split text into tokens. Handles EN, JA, ZH.

    Strategy:
    - Latin/numeric: split on non-alnum boundaries, keep tokens >= 2 chars
    - CJK: keep whole runs of 2-8 chars (compound words). For longer runs,
      extract overlapping windows of 2, 3, and 4 chars to catch sub-compounds.
    - Katakana runs kept whole (often loanwords that are meaningful units)
    """
    tokens = []
    # Split on whitespace and common punctuation
    for segment in re.split(r'[\s\-_/\\|(){}[\]<>:;,!?.\'\"\u3000\u3001\u3002\uff0c\uff0e\uff1a\uff1b]+', text.lower()):
        if not segment:
            continue

        # Extract CJK runs and latin runs separately
        parts = re.findall(
            r'[\u4e00-\u9fff\u3040-\u309f\u30a0-\u30ff\uff66-\uff9f]+'
            r'|[a-z][a-z0-9]*',
            segment
        )
        for part in parts:
            if re.match(r'[a-z]', part):
                # Latin token
                if len(part) >= 2:
                    tokens.append(part)
            else:
                # CJK run
                # Separate katakana runs (usually whole loanwords)
                kata_runs = re.findall(r'[\u30a0-\u30ff\uff66-\uff9f]+', part)
                other_runs = re.split(r'[\u30a0-\u30ff\uff66-\uff9f]+', part)

                for run in kata_runs:
                    if len(run) >= 2:
                        tokens.append(run)  # keep whole katakana word

                for run in other_runs:
                    if not run:
                        continue
                    if 2 <= len(run) <= 8:
                        tokens.append(run)
                    elif len(run) > 8:
                        # Long CJK run: extract 2-4 char windows
                        for w in (4, 3, 2):
                            for i in range(len(run) - w + 1):
                                tokens.append(run[i:i + w])
    return tokens


def _is_stopword(token):
    """Check if a token is a stopword in any language."""
    if token in STOPWORDS_EN or token in STOPWORDS_JA or token in STOPWORDS_ZH:
        return True
    # Skip pure numbers
    if token.isdigit():
        return True
    # Skip very short tokens (1 char for latin)
    if len(token) < 2:
        return True
    return False


def extract_keywords_tfidf(hostname, yacy_url=YACY_URL, max_keywords=30):
    """Extract keywords from a hostname's Solr content using TF-IDF.

    Returns list of (keyword, score) tuples, sorted by score descending.
    """
    docs = _solr_docs(hostname, yacy_url)
    if not docs:
        return []

    # Weighted token extraction: title/h1 words worth more
    weighted_tokens = Counter()
    all_tokens = Counter()
    doc_count = len(docs)

    # Also collect raw meta-keywords from Solr (already curated by site owner)
    meta_keywords = set()

    for doc in docs:
        title = doc.get('title', '')
        if isinstance(title, list):
            title = ' '.join(title)
        h1 = doc.get('h1_txt', '')
        if isinstance(h1, list):
            h1 = ' '.join(h1)
        h2 = doc.get('h2_txt', '')
        if isinstance(h2, list):
            h2 = ' '.join(h2)
        text = doc.get('text_t', '')
        desc = doc.get('description_txt', '')
        if isinstance(desc, list):
            desc = ' '.join(desc)
        kw_field = doc.get('keywords', '')
        if isinstance(kw_field, list):
            kw_field = ' '.join(kw_field)

        # Collect meta keywords (split on commas, spaces, semicolons)
        for kw in re.split(r'[,;\s、]+', kw_field):
            kw = kw.strip().lower()
            if kw and len(kw) >= 2 and not _is_stopword(kw):
                meta_keywords.add(kw)

        # Strip boilerplate from body text
        text = BOILERPLATE_RE.sub('', text)

        # Tokenize with positional weights
        for token in _tokenize(title):
            if not _is_stopword(token):
                weighted_tokens[token] += 3.0  # title = 3x weight
                all_tokens[token] += 1
        for token in _tokenize(h1):
            if not _is_stopword(token):
                weighted_tokens[token] += 2.5
                all_tokens[token] += 1
        for token in _tokenize(h2):
            if not _is_stopword(token):
                weighted_tokens[token] += 1.5
                all_tokens[token] += 1
        for token in _tokenize(desc):
            if not _is_stopword(token):
                weighted_tokens[token] += 2.0
                all_tokens[token] += 1
        for token in _tokenize(text):
            if not _is_stopword(token):
                weighted_tokens[token] += 1.0
                all_tokens[token] += 1

    if not weighted_tokens:
        return [(kw, 1.0) for kw in list(meta_keywords)[:max_keywords]]

    # Simple TF-IDF: TF = weighted count, IDF approximated by inverse of
    # how many docs the term appears in (within this hostname's pages)
    total_weight = sum(weighted_tokens.values())
    doc_freqs = Counter()  # how many docs each token appears in
    for doc in docs:
        doc_text = ' '.join(str(doc.get(f, '')) for f in
                            ['title', 'text_t', 'h1_txt', 'h2_txt', 'description_txt', 'keywords'])
        doc_tokens = set(_tokenize(doc_text.lower()))
        for t in doc_tokens:
            doc_freqs[t] += 1

    scores = {}
    for token, weight in weighted_tokens.items():
        tf = weight / total_weight
        df = doc_freqs.get(token, 1)
        idf = math.log(1 + doc_count / df)
        scores[token] = tf * idf

    # Boost meta keywords (site owners usually curate these well)
    for kw in meta_keywords:
        if kw in scores:
            scores[kw] *= 2.0
        else:
            scores[kw] = 0.01  # include but with low score

    # Sort and return top N
    ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    return ranked[:max_keywords]


def _solr_docs(hostname, yacy_url=YACY_URL, max_pages=50):
    """Fetch all indexed pages for a hostname from Solr."""
    try:
        url = (f'{yacy_url}/solr/select?q=host_s:{urllib.parse.quote(hostname)}'
               f'&fl=sku,title,text_t,description_txt,keywords,h1_txt,h2_txt'
               f'&rows={max_pages}&wt=json')
        resp = urllib.request.urlopen(url, timeout=15)
        data = json.loads(resp.read())
        return data.get('response', {}).get('docs', [])
    except Exception as e:
        print(f'[DISCOVERY] Solr query failed for {hostname}: {e}', flush=True)
        return []


# ── Solr Host Discovery ──────────────────────────────────────

def discover_solr_hosts(yacy_url=YACY_URL, limit=10000):
    """Get all unique hostnames from YaCy's Solr index via facet query."""
    try:
        url = (f'{yacy_url}/solr/select?q=*:*&rows=0&wt=json'
               f'&facet=true&facet.field=host_s&facet.limit={limit}')
        resp = urllib.request.urlopen(url, timeout=30)
        data = json.loads(resp.read())
        facets = data['facet_counts']['facet_fields']['host_s']
        # facets is [host1, count1, host2, count2, ...]
        hosts = {}
        for i in range(0, len(facets), 2):
            hosts[facets[i]] = facets[i + 1]
        return hosts
    except Exception as e:
        print(f'[DISCOVERY] Solr facet query failed: {e}', flush=True)
        return {}


def get_known_hosts():
    """Get set of hostnames already in sites.json."""
    if not SITES_FILE.exists():
        return set()
    with open(SITES_FILE, encoding='utf-8') as f:
        data = json.load(f)
    hosts = set()
    for site in data.get('sites', []):
        parsed = urlparse(site['url'])
        host = parsed.hostname or parsed.netloc
        if host:
            hosts.add(host)
    return hosts


def get_site_count():
    """Return current number of sites in the directory."""
    if not SITES_FILE.exists():
        return 0
    with open(SITES_FILE, encoding='utf-8') as f:
        data = json.load(f)
    # Count unique hostnames
    hosts = set()
    for site in data.get('sites', []):
        parsed = urlparse(site['url'])
        host = parsed.hostname or parsed.netloc
        if host:
            hosts.add(host)
    return len(hosts)


# ── Discovery Queue ──────────────────────────────────────────

def load_queue():
    """Load the pending categorization queue."""
    if QUEUE_FILE.exists():
        try:
            with open(QUEUE_FILE, encoding='utf-8') as f:
                content = f.read().strip()
            if not content:
                return []
            return json.loads(content)
        except json.JSONDecodeError as e:
            print(f'[DISCOVERY] Queue file corrupted ({e}), resetting to empty.', flush=True)
            save_queue([])
            return []
    return []


def save_queue(queue):
    """Save the pending categorization queue."""
    with open(QUEUE_FILE, 'w', encoding='utf-8') as f:
        json.dump(queue, f, indent=2)


def add_to_queue(entry):
    """Add a discovered site to the categorization queue."""
    queue = load_queue()
    # Don't duplicate
    if any(q['hostname'] == entry['hostname'] for q in queue):
        return
    queue.append(entry)
    save_queue(queue)


# ── Batch AI Categorization ──────────────────────────────────

def _extract_json(text):
    """Extrait le premier tableau ou objet JSON valide depuis un texte bruité.
    Robuste aux réponses Ollama qui ajoutent du texte avant/après le JSON."""
    text = text.strip()
    # Supprime les blocs markdown ```json ... ```
    text = re.sub(r'^```(?:json)?\s*', '', text, flags=re.MULTILINE)
    text = re.sub(r'\s*```\s*$', '', text, flags=re.MULTILINE)
    text = text.strip()
    # Tentative directe
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # Cherche le premier '[' ou '{' et tente de parser depuis là
    for start_char, end_char in [('[', ']'), ('{', '}')]:
        start = text.find(start_char)
        if start == -1:
            continue
        depth = 0
        for i, ch in enumerate(text[start:], start):
            if ch == start_char:
                depth += 1
            elif ch == end_char:
                depth -= 1
                if depth == 0:
                    candidate = text[start:i+1]
                    try:
                        return json.loads(candidate)
                    except json.JSONDecodeError:
                        break
    # Dernier recours : tronque au dernier objet complet
    last = text.rfind('},')
    if last != -1:
        bracket = text.find('[')
        if bracket != -1:
            candidate = text[bracket:last+1] + ']'
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                pass
    return None


def batch_categorize(entries, existing_categories):
    """Envoie un batch de sites à Ollama (llama3.2) pour catégorisation.

    Each entry: {hostname, title, keywords}
    Returns list of {hostname, categories, keywords_ja, keywords_zh} or None on failure.
    """
    if not entries:
        return []

    cat_list = ', '.join(existing_categories[:30]) if existing_categories else 'real-estate'

    sites_lines = []
    for e in entries:
        kw = ', '.join(e.get('keywords', [])[:10])
        sites_lines.append(f'{e["hostname"]} | {e.get("title", e["hostname"])} | {kw}')
    sites_block = '\n'.join(sites_lines)

    prompt = f"""Categorize these real estate websites. Return ONLY a JSON array, nothing else.

Known categories: {cat_list}

Sites (domain | title | keywords):
{sites_block}

Return this exact JSON structure, using "hostname" as the key:
[
  {{
    "hostname": "example.com",
    "categories": ["real-estate"],
    "keywords_ja": {{}},
    "keywords_zh": {{}},
    "keywords_fr": {{}},
    "keywords_it": {{}},
    "keywords_de": {{}},
    "keywords_ko": {{}},
    "keywords_es": {{}}
  }}
]

IMPORTANT: use exactly the key name "hostname" (not "domain", not "host", not "url").
Output ONLY the JSON array. No explanation. No markdown. No text before or after."""

    try:
        client = _get_openai_client()
        response = client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[
                {
                    'role': 'system',
                    'content': 'You are a JSON API. Output only a valid JSON array. No markdown. No explanation. Use "hostname" as the key for the domain.',
                },
                {'role': 'user', 'content': prompt},
            ],
            temperature=0.1,
            max_tokens=4000,
        )
        content = response.choices[0].message.content
        print(f'[DISCOVERY] Raw AI response (first 300 chars): {content[:300]}', flush=True)

        data = _extract_json(content)
        if data is None:
            print('[DISCOVERY] Could not extract JSON from response.', flush=True)
            return None

        # Normalise : accepte liste directe ou {"results": [...]}
        if isinstance(data, list):
            results = data
        else:
            results = next((v for v in data.values() if isinstance(v, list)), None)
            if results is None:
                print('[DISCOVERY] No list found in JSON response.', flush=True)
                return None

        # Normalise les clés : llama peut retourner "domain"/"host" au lieu de "hostname"
        for r in results:
            if 'hostname' not in r:
                for alt in ('domain', 'host', 'url', 'site', 'name'):
                    if alt in r:
                        val = str(r[alt])
                        val = re.sub(r'^https?://', '', val).rstrip('/')
                        r['hostname'] = val
                        break

        return results

    except Exception as e:
        print(f'[DISCOVERY] Batch AI categorization failed: {e}', flush=True)
        return None


def apply_batch_results(results):
    """Apply batch categorization results to sites.json."""
    if not results:
        return 0

    with open(SITES_FILE, encoding='utf-8') as f:
        data = json.load(f)

    sites = data.get('sites', [])
    categories = data.get('categories', {})
    applied = 0

    # Extract new category translations if provided by AI
    _new_cat_trans = {}
    for r in results:
        if '_new_categories' in r:
            _new_cat_trans = r['_new_categories']
            break
    # Normalise les clés : llama peut retourner "domain" ou "host" au lieu de "hostname"
    for r in results:
        if 'hostname' not in r:
            for alt in ('domain', 'host', 'url', 'site'):
                if alt in r:
                    val = r[alt]
                    # Nettoie les éventuels https:// devant
                    val = re.sub(r'^https?://', '', val).rstrip('/')
                    r['hostname'] = val
                    break
    results = [r for r in results if 'hostname' in r]

    for result in results:
        hostname = result.get('hostname', '')
        if not hostname:
            continue

        # Find the site entry (may have been added by discovery step)
        idx = None
        for i, s in enumerate(sites):
            parsed = urlparse(s['url'])
            if (parsed.hostname or parsed.netloc) == hostname:
                idx = i
                break

        if idx is None:
            continue

        # Update categories
        new_cats = result.get('categories', [])
        if new_cats:
            existing = set(sites[idx].get('categories', []))
            existing.update(new_cats)
            sites[idx]['categories'] = sorted(existing)

        # Update translations for all supported languages
        for lang in ('ja', 'zh', 'fr', 'it', 'de', 'ko', 'es'):
            kw_trans = result.get(f'keywords_{lang}', {})
            # llama3.2 sometimes returns a set or list instead of a dict — skip it
            if not isinstance(kw_trans, dict):
                continue
            if kw_trans:
                existing = sites[idx].get(f'keywords_{lang}', {})
                if not isinstance(existing, dict):
                    existing = {}
                existing.update(kw_trans)
                sites[idx][f'keywords_{lang}'] = existing

        # Auto-create new categories with translations
        for cat_slug in new_cats:
            if cat_slug not in categories:
                categories[cat_slug] = {
                    'description': f'Auto-discovered: {cat_slug}',
                    'keywords': [],
                }
                # Check if batch result included translations for new categories
                if _new_cat_trans and cat_slug in _new_cat_trans:
                    ct = _new_cat_trans[cat_slug]
                    for lang in ('ja', 'zh', 'fr', 'it', 'de', 'ko', 'es'):
                        if ct.get(lang): categories[cat_slug][f'slug_{lang}'] = ct[lang]

        applied += 1

    data['sites'] = sites
    data['categories'] = categories
    with open(SITES_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)

    return applied


# ── Keyword Refresh ──────────────────────────────────────────

def refresh_keywords_from_solr():
    """Re-extract TF-IDF keywords for existing sites using latest Solr content.
    Call this periodically so that when peers update the index,
    our sites.json keywords reflect the new content."""
    with open(SITES_FILE, encoding='utf-8') as f:
        data = json.load(f)

    sites = data.get('sites', [])
    updated = 0

    for site in sites:
        parsed = urlparse(site['url'])
        hostname = parsed.hostname or parsed.netloc
        if not hostname:
            continue

        # Only refresh discovered sites (not manually added ones)
        if not site.get('_discovered'):
            continue

        keywords_scored = extract_keywords_tfidf(hostname)
        if not keywords_scored:
            continue

        new_kws = [kw for kw, _ in keywords_scored]
        if new_kws != site.get('keywords', []):
            site['keywords'] = new_kws
            updated += 1

    if updated > 0:
        data['sites'] = sites
        with open(SITES_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)
        print(f'[DISCOVERY] Refreshed keywords for {updated} sites', flush=True)

    return updated


# ── Wake Dormant Sites ───────────────────────────────────────

def wake_dormant_sites():
    """Check dormant sites: if their Solr content matches a category's
    keywords, activate them (remove _dormant flag).
    Called periodically by the discovery worker."""
    with open(SITES_FILE, encoding='utf-8') as f:
        data = json.load(f)

    sites = data.get('sites', [])
    categories = data.get('categories', {})
    woken = 0

    for site in sites:
        if not site.get('_dormant'):
            continue

        hostname = urlparse(site['url']).hostname
        if not hostname:
            continue

        # Re-extract keywords from Solr (if content is available now)
        kw_scored = extract_keywords_tfidf(hostname)
        if not kw_scored:
            continue  # not indexed yet, stay dormant

        site_kws = set(kw for kw, _ in kw_scored)
        site['keywords'] = [kw for kw, _ in kw_scored]

        # Check if site keywords match any of its assigned categories
        matched = False
        for cat_slug in site.get('categories', []):
            cat = categories.get(cat_slug, {})
            cat_kws = set(cat.get('keywords', []))
            overlap = site_kws & cat_kws
            if len(overlap) >= 1:
                matched = True
                break

        if matched:
            del site['_dormant']
            woken += 1

    if woken > 0:
        data['sites'] = sites
        with open(SITES_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)
        print(f'[DISCOVERY] Woke {woken} dormant sites', flush=True)

    return woken


# ── Seed Crawl ────────────────────────────────────────────────

def submit_seed(url, depth=3):
    """Submit a seed URL to YaCy with deep crawl + external link following."""
    try:
        params = urllib.parse.urlencode({
            'crawlingURL': url,
            'crawlingDepth': depth,
            'crawlingQ': 'true',
            'indexText': 'on',
            'indexMedia': 'on',
            'followFrames': 'on',
            'obeyHtmlRobotsNoindex': 'on',
            'obeyHtmlRobotsNofollow': 'off',
            'crawlOrder': 'off',  # local only
            'xsstopw': 'off',
            'storeHTCache': 'on',
        })
        req = urllib.request.Request(
            f'{YACY_URL}/Crawler_p.html?{params}',
            method='GET'
        )
        urllib.request.urlopen(req, timeout=10)
        print(f'[DISCOVERY] Seed submitted: {url} (depth={depth})', flush=True)
        return True
    except Exception as e:
        print(f'[DISCOVERY] Seed crawl failed for {url}: {e}', flush=True)
        return False


# ── P2P Discovery ────────────────────────────────────────────

P2P_INTERVAL = 1800  # search P2P every 30 minutes
P2P_MAX_PER_KEYWORD = 20  # max results per keyword search

def run_p2p_discovery():
    """Search YaCy P2P network using category keywords, crawl found URLs.

    This feeds new sites into the local Solr index, where the normal
    discovery cycle will then pick them up and add them to sites.json.
    """
    with open(SITES_FILE, encoding='utf-8') as f:
        data = json.load(f)

    categories = data.get('categories', {})
    known_hosts = get_known_hosts()

    # Collect search terms from category keywords
    search_terms = set()
    for slug, cat in categories.items():
        # Use the slug itself and top keywords
        search_terms.add(slug.replace('_', ' ').replace('-', ' '))
        for kw in cat.get('keywords', [])[:5]:
            search_terms.add(kw)

    if not search_terms:
        return 0

    found_urls = set()

    for term in search_terms:
        try:
            query = urllib.parse.quote(term)
            url = f'{YACY_URL}/yacysearch.json?query={query}&resource=global&maximumRecords={P2P_MAX_PER_KEYWORD}'
            resp = urllib.request.urlopen(url, timeout=15)
            result = json.loads(resp.read())

            channels = result.get('channels', [{}])
            items = channels[0].get('items', []) if channels else []

            for item in items:
                link = item.get('link', '')
                if not link:
                    continue
                try:
                    parsed = urlparse(link)
                    hostname = parsed.hostname
                    if hostname and hostname not in known_hosts:
                        found_urls.add(link)
                except Exception:
                    continue

        except Exception as e:
            print(f'[P2P] Search failed for "{term}": {e}', flush=True)
            continue

        time.sleep(1)  # rate limit between searches

    if not found_urls:
        print('[P2P] No new URLs found from peers', flush=True)
        return 0

    # Submit found URLs to LOCAL YaCy for crawling (not P2P)
    crawled = 0
    for url in list(found_urls)[:50]:  # cap at 50 per cycle
        try:
            crawl_url = (f'{YACY_URL}/Crawler_p.html?'
                        f'crawlingURL={urllib.parse.quote(url)}&'
                        f'crawlingDepth=0&'  # only this page
                        f'crawlingQ=true&'
                        f'directDocByURL=true&'
                        f'range=subpath&'
                        f'mustnotmatch=&'
                        f'indexText=on&'
                        f'indexMedia=off&'
                        f'crawlOrder=off')  # don't distribute crawl to peers
            urllib.request.urlopen(crawl_url, timeout=10)
            crawled += 1
        except Exception:
            continue

    print(f'[P2P] Found {len(found_urls)} new URLs from peers, submitted {crawled} for crawling', flush=True)
    return crawled


# ── Discovery Cycle ───────────────────────────────────────────

def run_discovery_cycle():
    """One cycle: find new hosts in Solr, extract keywords, queue for AI."""
    current_count = get_site_count()
    if current_count >= SITE_CAP:
        print(f'[DISCOVERY] Site cap reached ({current_count}/{SITE_CAP}), skipping', flush=True)
        return 0

    solr_hosts = discover_solr_hosts()
    known_hosts = get_known_hosts()
    # Also check queue to avoid re-processing
    queue = load_queue()
    queued_hosts = {q['hostname'] for q in queue}

    new_hosts = set(solr_hosts.keys()) - known_hosts - queued_hosts
    # ── Whitelist stricte : on n'accepte QUE les 101 sites autorisés ──────
    new_hosts = new_hosts & ALLOWED_HOSTNAMES
    if not new_hosts:
        return 0

    # Respect cap: only process up to cap - current
    remaining = SITE_CAP - current_count
    new_hosts = list(new_hosts)[:remaining]

    added = 0
    skipped = 0
    for hostname in new_hosts:
        doc_count = solr_hosts[hostname]

        # Extract keywords locally via TF-IDF
        keywords_scored = extract_keywords_tfidf(hostname)
        keywords = [kw for kw, _ in keywords_scored]

        print(f'[DISCOVERY] New host: {hostname} ({doc_count} docs)', flush=True)

        # Get title from first Solr doc
        docs = _solr_docs(hostname, max_pages=1)
        title = hostname
        url = f'https://{hostname}'
        if docs:
            t = docs[0].get('title', '')
            if isinstance(t, list):
                t = t[0] if t else ''
            if t:
                title = t
            sku = docs[0].get('sku', '')
            if sku:
                url = sku

        # Add to sites.json immediately (with keywords, no categories yet)
        _add_site_to_json(hostname, url, title, keywords)

        # Queue for batch AI categorization
        add_to_queue({
            'hostname': hostname,
            'title': title,
            'keywords': keywords[:20],
            'discovered_at': datetime.now(timezone.utc).isoformat(),
        })
        added += 1

    print(f'[DISCOVERY] Cycle complete: {added} added, {skipped} off-topic skipped', flush=True)
    return added


def _add_site_to_json(hostname, url, title, keywords):
    """Add a newly discovered site to sites.json with keywords but no categories."""
    # Whitelist : bloque tout site hors de la liste autorisée
    if hostname not in ALLOWED_HOSTNAMES:
        return
    with open(SITES_FILE, encoding='utf-8') as f:
        data = json.load(f)

    sites = data.get('sites', [])

    # Check if already exists
    for s in sites:
        parsed = urlparse(s['url'])
        if (parsed.hostname or parsed.netloc) == hostname:
            return  # already there

    sites.append({
        'url': url,
        'title': title,
        'keywords': keywords,
        'keywords_ja': {},
        'keywords_zh': {},
        'categories': [],
        'priority': 5,
        '_discovered': True,
    })

    data['sites'] = sites
    with open(SITES_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)


def run_batch_cycle():
    """One cycle: take queued sites and batch-categorize with AI."""
    queue = load_queue()
    if not queue:
        return 0

    # Take up to BATCH_SIZE
    batch = queue[:BATCH_SIZE]
    remaining = queue[BATCH_SIZE:]

    # Get existing categories
    with open(SITES_FILE, encoding='utf-8') as f:
        data = json.load(f)
    existing_cats = list(data.get('categories', {}).keys())

    print(f'[DISCOVERY] Batch categorizing {len(batch)} sites...', flush=True)
    results = batch_categorize(batch, existing_cats)

    if results:
        applied = apply_batch_results(results)
        print(f'[DISCOVERY] Applied categorization to {applied} sites', flush=True)
        # Remove processed entries from queue
        save_queue(remaining)
        return applied
    else:
        # AI call failed — keep in queue for retry
        print('[DISCOVERY] Batch failed, keeping in queue for retry', flush=True)
        return 0


# ── Background Worker Thread ─────────────────────────────────

REFRESH_INTERVAL = 7200  # refresh keywords from Solr every 2 hours

def discovery_worker():
    """Background thread: discovery, batch categorization, and keyword refresh.
    Auto-discovery et P2P désactivés — seuls les sites de la whitelist sont traités."""
    print('[DISCOVERY] Worker started (discover every 600s, batch every 3600s)', flush=True)

    now = time.time()
    # Initialise à now pour ne pas déclencher immédiatement au démarrage
    last_discovery = now
    last_batch = now
    last_refresh = now
    last_p2p = now

    while True:
        now = time.time()

        # Run batch categorization (whitelist only, toutes les heures)
        if now - last_batch >= BATCH_INTERVAL:
            try:
                run_batch_cycle()
            except Exception as e:
                print(f'[DISCOVERY] Batch error: {e}', flush=True)
            last_batch = now

        # Refresh keywords toutes les REFRESH_INTERVAL secondes
        if now - last_refresh >= REFRESH_INTERVAL:
            try:
                refresh_keywords_from_solr()
                wake_dormant_sites()
            except Exception as e:
                print(f'[DISCOVERY] Refresh error: {e}', flush=True)
            last_refresh = now

        time.sleep(60)  # check every minute


def start_worker():
    """Start the discovery worker as a daemon thread."""
    t = threading.Thread(target=discovery_worker, daemon=True, name='discovery-worker')
    t.start()
    return t


# ── Standalone testing ────────────────────────────────────────

if __name__ == '__main__':
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == 'tfidf':
        # Test TF-IDF on a specific hostname
        hostname = sys.argv[2] if len(sys.argv) > 2 else None
        if not hostname:
            # Use first host from Solr
            hosts = discover_solr_hosts()
            if hosts:
                hostname = next(iter(hosts))
                print(f'Using first Solr host: {hostname}')
            else:
                print('No hosts in Solr index')
                sys.exit(1)

        print(f'\nExtracting keywords for: {hostname}')
        keywords = extract_keywords_tfidf(hostname)
        print(f'Found {len(keywords)} keywords:')
        for kw, score in keywords:
            print(f'  {score:.6f}  {kw}')

    elif len(sys.argv) > 1 and sys.argv[1] == 'discover':
        print('Running discovery cycle...')
        added = run_discovery_cycle()
        print(f'Added {added} new hosts')

    elif len(sys.argv) > 1 and sys.argv[1] == 'batch':
        print('Running batch categorization...')
        applied = run_batch_cycle()
        print(f'Applied to {applied} sites')

    elif len(sys.argv) > 1 and sys.argv[1] == 'seed':
        url = sys.argv[2] if len(sys.argv) > 2 else None
        depth = int(sys.argv[3]) if len(sys.argv) > 3 else 3
        if not url:
            print('Usage: python3 discovery.py seed <url> [depth]')
            sys.exit(1)
        submit_seed(url, depth)

    elif len(sys.argv) > 1 and sys.argv[1] == 'status':
        hosts = discover_solr_hosts()
        known = get_known_hosts()
        queue = load_queue()
        count = get_site_count()
        print(f'Solr hosts:   {len(hosts)}')
        print(f'Known sites:  {count} / {SITE_CAP}')
        print(f'New in Solr:  {len(set(hosts.keys()) - known)}')
        print(f'Queue:        {len(queue)} pending categorization')

    else:
        print('Usage: python3 discovery.py <command>')
        print('  tfidf [hostname]  — Test TF-IDF keyword extraction')
        print('  discover          — Run one discovery cycle')
        print('  batch             — Run one batch categorization cycle')
        print('  seed <url> [depth] — Submit seed URL for deep crawl')
        print('  status            — Show pipeline status')