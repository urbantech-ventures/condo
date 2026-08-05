#!/usr/bin/env python3
"""
yacy-search -- Local search engine with category/keyword ranking.
Uses YaCy for crawling + custom ranking layer on top.
Web interface for managing sites and searching.

Usage: python3 server.py [--port 8787]
"""

import hashlib
import json
import math
import markdown
import os
import re
import sys
import subprocess
import threading
import time
import urllib.request
import urllib.parse
from http.server import HTTPServer, SimpleHTTPRequestHandler
from socketserver import ThreadingMixIn
from pathlib import Path
from urllib.parse import urlparse
from datetime import datetime, timezone
import ssl
import html.parser

import users as user_mgmt
import discovery
import mailer
import finance
try:
    import trading
except ImportError:
    trading = None
from navbar import navbar_css, navbar_html, navbar_full
from dossier_page import DOSSIER_PAGE

# Pending verification codes: {email: {code, username, password, interests, email_freq, expires}}
_pending_verifications = {}

# News briefing cache: {cache_key: (timestamp, data)}  -- 15 min TTL
_briefing_cache = {}
BRIEFING_TTL = 900  # 15 minutes

# Dossier cache: {query_key: (timestamp, data)}  -- 15 min TTL
_dossier_cache = {}
DOSSIER_TTL = 900  # 15 minutes

# X-Ray analysis cache: {url: (timestamp, result)}  -- 10 min TTL
_xray_cache = {}
XRAY_TTL = 600  # 10 minutes

# Dispatch digest cache: {cache_key: (timestamp, data)}  -- 5 min TTL
_dispatch_cache = {}
DISPATCH_TTL = 300  # 5 minutes

# Topology cache: {key: (timestamp, data)}  -- 10 min TTL
_topology_cache = {}
TOPOLOGY_TTL = 3600  # 1 hour

PORT = int(sys.argv[sys.argv.index('--port') + 1]) if '--port' in sys.argv else 8787
DATA_DIR = Path(__file__).parent / 'data'
SITES_FILE = Path(__file__).parent / 'sites.json'
WATCHDOG_FILE = Path(__file__).parent / 'watchdog_history.json'
DICT_DB = Path(__file__).parent / 'dictionary.db'
YACY_URL = 'http://localhost:8090'

# -- Translation Dictionary ------------------------------------

import sqlite3

def translate_term(term, lang=None):
    """Look up translations for a term using JMdict (EN↔JA) and CC-CEDICT (EN↔ZH).
    Returns dict: {'ja': [...], 'zh': [...], 'en': [...]} with clean single words.
    If lang is specified, returns list for that language only."""
    if not DICT_DB.exists():
        return {} if lang is None else []
    term_lower = term.lower().strip()
    conn = sqlite3.connect(str(DICT_DB))
    result = {'ja': set(), 'zh': set(), 'en': set()}

    # EN→JA
    for ja, _ in conn.execute('SELECT ja, freq FROM dict WHERE en = ? ORDER BY freq DESC LIMIT 10', (term_lower,)).fetchall():
        result['ja'].add(ja)
    # JA→EN
    for en, _ in conn.execute('SELECT en, freq FROM dict WHERE ja = ? ORDER BY freq DESC LIMIT 10', (term_lower,)).fetchall():
        result['en'].add(en)
    # EN→ZH
    try:
        for zh, _ in conn.execute('SELECT zh, freq FROM dict_zh WHERE en = ? LIMIT 10', (term_lower,)).fetchall():
            result['zh'].add(zh)
    except:
        pass
    # ZH→EN
    try:
        for en, _ in conn.execute('SELECT en, freq FROM dict_zh WHERE zh = ? LIMIT 10', (term_lower,)).fetchall():
            result['en'].add(en)
    except:
        pass
    conn.close()

    # Clean results: strip parentheticals, split to single words
    def clean(terms):
        out = set()
        for r in terms:
            cleaned = re.sub(r'\([^)]*\)', '', r).strip()
            if cleaned:
                for word in cleaned.split():
                    if len(word) >= 2:
                        out.add(word.lower())
        return sorted(out, key=len)

    cleaned = {k: clean(v) for k, v in result.items()}
    if lang:
        return cleaned.get(lang, [])
    return cleaned

def _flat_translations(term):
    """Return a flat list of all translations across languages, lowercased.
    translate_term returns a dict {lang: [terms...]}; this flattens it."""
    out = []
    seen = set()
    for lang_terms in translate_term(term).values():
        for t in lang_terms:
            tl = t.lower()
            if tl not in seen and len(tl) >= 2:
                seen.add(tl)
                out.append(tl)
    return out


def expand_query(query):
    """Expand a query with translations. Returns expanded term list."""
    if not query:
        return []
    terms = query.lower().split()
    expanded = set(terms)
    for term in terms:
        for t in _flat_translations(term)[:3]:
            expanded.add(t)
    return list(expanded)


# -- Semantic Query Expansion (co-occurrence in categories) --------
_cooccur_cache = None
_cooccur_cache_ts = 0
_COOCCUR_TTL = 600  # 10 minutes

def _build_cooccurrence_map():
    """For each keyword, find related keywords by co-occurrence in categories.
    Returns {kw: [(related_kw, weight), ...]} sorted by weight desc.
    Filters out very short keywords (< 4 chars) and stop-word fragments."""
    _SKIP = {'and', 'the', 'for', 'with', 'this', 'that', 'are', 'not', 'but',
             'from', 'have', 'was', 'were', 'will', 'all', 'any', 'can', 'has',
             'one', 'two', 'use', 'new', 'now', 'see', 'how', 'who', 'why',
             'pro', 'app', 'web', 'net', 'org', 'com', 'www'}
    data = load_sites()
    cats = data.get('categories', {})
    kw_to_cats = {}
    cat_kws = {}
    for slug, cat in cats.items():
        kws = [k.lower() for k in cat.get('keywords', [])
               if len(k) >= 4 and k.lower() not in _SKIP]
        cat_kws[slug] = set(kws)
        for kw in kws:
            kw_to_cats.setdefault(kw, set()).add(slug)
    cooccur = {}
    for kw, slugs in kw_to_cats.items():
        counts = {}
        for slug in slugs:
            for other in cat_kws[slug]:
                if other != kw:
                    counts[other] = counts.get(other, 0) + 1
        # Require minimum cooccurrence weight of 2 (must appear in at least 2 shared categories)
        ranked = [(k, v) for k, v in counts.items() if v >= 2]
        ranked.sort(key=lambda x: -x[1])
        if ranked:
            cooccur[kw] = ranked[:8]
    return cooccur


def get_related_terms(term, n=4, category=None):
    """Return up to n related keywords for a search term.
    Strategy: deterministic co-occurrence first (free, fast, cached). If a category
    is given, prefer related terms that appear in that category's keyword list.
    Falls back to an AI call (Groq) when the deterministic map yields nothing --
    AI calls are cached on disk so each (term, category) pair is only expanded once."""
    global _cooccur_cache, _cooccur_cache_ts
    now = time.time()
    if _cooccur_cache is None or now - _cooccur_cache_ts > _COOCCUR_TTL:
        try:
            _cooccur_cache = _build_cooccurrence_map()
            _cooccur_cache_ts = now
        except Exception:
            _cooccur_cache = {}
    term = term.lower()

    # Look up category keyword set for category-aware re-ranking
    cat_kws_set = set()
    if category:
        try:
            cats = load_sites().get('categories', {})
            if category in cats:
                cat_kws_set = set(k.lower() for k in cats[category].get('keywords', []))
        except Exception:
            pass

    # Deterministic candidates: direct hit only (no substring fallback -- too imprecise)
    candidates = []
    if term in _cooccur_cache and len(term) >= 4:
        candidates = list(_cooccur_cache[term])

    # Re-rank candidates: prefer those that appear in the active category
    if cat_kws_set and candidates:
        candidates.sort(key=lambda x: (0 if x[0] in cat_kws_set else 1, -x[1]))

    deterministic = [kw for kw, _ in candidates[:n]]

    # If we have enough good (category-aligned) candidates, return them
    if cat_kws_set:
        in_cat = [r for r in deterministic if r in cat_kws_set]
        if len(in_cat) >= n:
            return in_cat[:n]
    elif len(deterministic) >= n:
        return deterministic

    # AI fallback (cached on disk per term+category)
    ai_terms = _ai_expand_term(term, category=category, n=n)

    # Merge: AI first (category-aware semantics), then unique deterministic
    merged = []
    for t in ai_terms + deterministic:
        if t and t not in merged:
            merged.append(t)
    return merged[:n] if merged else deterministic[:n]


# -- AI Query Expansion (cached on disk) ----------------------
_ai_expand_cache = None
_AI_EXPAND_CACHE_FILE = Path(__file__).parent / 'query_expansion_cache.json'

def _load_ai_expand_cache():
    global _ai_expand_cache
    if _ai_expand_cache is not None:
        return _ai_expand_cache
    if _AI_EXPAND_CACHE_FILE.exists():
        try:
            with open(_AI_EXPAND_CACHE_FILE, encoding='utf-8') as f:
                _ai_expand_cache = json.load(f)
            return _ai_expand_cache
        except Exception:
            pass
    _ai_expand_cache = {}
    return _ai_expand_cache

def _save_ai_expand_cache():
    if _ai_expand_cache is None:
        return
    try:
        with open(_AI_EXPAND_CACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump(_ai_expand_cache, f)
    except Exception:
        pass

def _ai_expand_term(term, category=None, n=4):
    """Ask Groq for n single-word related search terms, optionally aware of a category.
    Result is cached on disk by (term, category)."""
    cache = _load_ai_expand_cache()
    cache_key = f"{term}|{category or ''}"
    if cache_key in cache:
        return cache[cache_key][:n]
    try:
        if category:
            cat_data = load_sites().get('categories', {}).get(category, {})
            cat_kws = cat_data.get('keywords', [])[:15]
            cat_desc = cat_data.get('description', '')
            example_word = cat_kws[0] if cat_kws else 'X'
            prompt = (
                f"A user searches for '{term}' inside the '{category}' category "
                f"(category description: {cat_desc}; some category keywords: {', '.join(cat_kws)}).\n"
                f"Suggest exactly {n} single-word search terms that BRIDGE the user's term '{term}' "
                f"WITH the category. Each suggested term must be related to BOTH '{term}' AND "
                f"the category -- not just one or the other. Avoid generic category words like "
                f"'{example_word}' that do not specifically connect to '{term}'.\n"
                f"Example: search='solar', category='real-estate' → "
                f"['photovoltaic', 'rooftop', 'offgrid', 'panels'] (NOT 'homes' or 'apartments').\n"
                f"Reply with ONLY a JSON array of {n} lowercase single words, no explanation."
            )
        else:
            prompt = (
                f"Suggest exactly {n} single-word related search terms for '{term}' "
                f"that would help find more relevant business websites. "
                f"Reply with ONLY a JSON array of {n} lowercase words, no explanation."
            )
        req_data = json.dumps({
            'model': GROQ_MODEL,
            'messages': [{'role': 'user', 'content': prompt}],
            'temperature': 0.3,
            'max_tokens': 120,
        }).encode('utf-8', errors='replace')
        api_req = urllib.request.Request(GROQ_API, data=req_data, headers={
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {GROQ_KEY}',
            'User-Agent': 'condo/1.0',
        })
        resp = urllib.request.urlopen(api_req, timeout=10)
        result = json.loads(resp.read())
        content = result['choices'][0]['message']['content'].strip()
        # Strip markdown code fences
        if content.startswith('```'):
            content = content.split('\n', 1)[1] if '\n' in content else content[3:]
        if content.endswith('```'):
            content = content[:-3]
        content = content.strip()
        if content.lower().startswith('json'):
            content = content[4:].strip()
        terms = json.loads(content)
        terms = [t.lower().strip() for t in terms
                 if isinstance(t, str) and 2 <= len(t.strip()) <= 30 and ' ' not in t.strip()][:n]
        cache[cache_key] = terms
        _save_ai_expand_cache()
        return terms
    except Exception as e:
        print(f'[AI EXPAND] Failed for "{term}" / "{category}": {e}', flush=True)
        cache[cache_key] = []  # cache empty so we don't retry forever
        _save_ai_expand_cache()
        return []

# -- AI Staging Pipeline ----------------------------------------

GROQ_API = 'https://api.groq.com/openai/v1/chat/completions'
GROQ_KEY = os.environ.get('GROQ_KEY', '')
GROQ_MODEL = 'llama-3.3-70b-versatile'
STAGING_FILE = Path(__file__).parent / 'staging.json'

def translate_category_ai(cat_slug, keywords):
    """Use Groq to translate a category slug and its keywords into JA, ZH, FR, IT, DE."""
    try:
        kw_list = ', '.join(keywords[:30]) if keywords else cat_slug
        prompt = (
            f"Translate this web directory category and its keywords into Japanese, Chinese, French, Italian, German, Korean, and Spanish.\n"
            f"Category slug: {cat_slug}\n"
            f"Keywords: {kw_list}\n\n"
            f"Return ONLY valid JSON in this exact format:\n"
            f'{{"slug_ja": "...", "slug_zh": "...", "slug_fr": "...", "slug_it": "...", "slug_de": "...", "slug_ko": "...", "slug_es": "...", '
            f'"keywords_ja": {{"keyword1": "日本語", ...}}, '
            f'"keywords_zh": {{"keyword1": "中文", ...}}, '
            f'"keywords_fr": {{"keyword1": "francais", ...}}, '
            f'"keywords_it": {{"keyword1": "italiano", ...}}, '
            f'"keywords_de": {{"keyword1": "deutsch", ...}}, '
            f'"keywords_ko": {{"keyword1": "한국어", ...}}, '
            f'"keywords_es": {{"keyword1": "español", ...}}}}'
        )
        req_data = json.dumps({
            'model': GROQ_MODEL,
            'messages': [{'role': 'user', 'content': prompt}],
            'temperature': 0.3,
            'max_tokens': 2000,
        }).encode('utf-8', errors='replace')
        api_req = urllib.request.Request(GROQ_API, data=req_data, headers={
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {GROQ_KEY}',
            'User-Agent': 'condo/1.0',
        })
        resp = urllib.request.urlopen(api_req, timeout=30)
        result = json.loads(resp.read())
        content = result['choices'][0]['message']['content'].strip()
        # Extract JSON from response
        if '```' in content:
            content = content.split('```')[1]
            if content.startswith('json'):
                content = content[4:]
        return json.loads(content)
    except Exception as e:
        print(f'[I18N] Translation failed for {cat_slug}: {e}', flush=True)
        return {}

def apply_category_translations(category_dict, translations):
    """Apply AI translations to a category dict."""
    for lang in ('ja', 'zh', 'fr', 'it', 'de', 'ko', 'es'):
        slug_key = f'slug_{lang}'
        kw_key = f'keywords_{lang}'
        if translations.get(slug_key):
            category_dict[slug_key] = translations[slug_key]
        if translations.get(kw_key):
            category_dict.setdefault(kw_key, {}).update(translations[kw_key])

def load_staging():
    if STAGING_FILE.exists():
        with open(STAGING_FILE, encoding='utf-8') as f:
            return json.load(f)
    return []

def save_staging(data):
    with open(STAGING_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)

def yacy_solr_text(hostname, max_pages=20):
    """Extract text content from YaCy's Solr index for a hostname."""
    try:
        url = f'{YACY_URL}/solr/select?q=host_s:{urllib.parse.quote(hostname)}&fl=sku,title,text_t,description_txt,keywords,h1_txt,h2_txt,wordcount_i&rows={max_pages}&wt=json'
        resp = urllib.request.urlopen(url, timeout=15)
        data = json.loads(resp.read())
        docs = data.get('response', {}).get('docs', [])
        return docs
    except Exception as e:
        print(f'Solr query failed for {hostname}: {e}')
        return []

def ai_analyze_site(hostname, title, text_content, existing_categories):
    """Use AI to extract keywords, suggest categories, and translate."""
    cat_list = ', '.join(existing_categories) if existing_categories else 'none yet'

    prompt = f"""Analyze this website and extract structured data for a web directory.

Hostname: {hostname}
Title: {title}

Page content (truncated):
{text_content[:8000]}

Existing categories in the directory: {cat_list}

Respond in STRICT JSON format only, no markdown, no explanation:
{{
  "keywords_en": ["keyword1", "keyword2", ...],
  "keywords_ja": {{"keyword1": "日本語訳", "keyword2": "日本語訳"}},
  "keywords_zh": {{"keyword1": "中文翻译", "keyword2": "中文翻译"}},
  "suggested_categories": ["category1", "category2"],
  "title": "Short descriptive title for the site",
  "description": "One sentence description"
}}

Rules:
- Extract up to 30 most relevant keywords (single words only, one word each, lowercase, no phrases)
- Keywords should describe what the site does, its content, technology, and purpose
- Suggest 1-3 categories from the existing list that best fit. If none fit, suggest new slug names.
- Translate ALL keywords to both Japanese and Chinese
- Keep keywords specific and useful for search ranking"""

    try:
        req_data = json.dumps({
            'model': GROQ_MODEL,
            'messages': [{'role': 'user', 'content': prompt}],
            'temperature': 0.3,
            'max_tokens': 2000,
        }).encode('utf-8', errors='replace')
        req = urllib.request.Request(GROQ_API, data=req_data, headers={
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {GROQ_KEY}',
            'User-Agent': 'condo/1.0',
        })
        resp = urllib.request.urlopen(req, timeout=30)
        result = json.loads(resp.read())
        content = result['choices'][0]['message']['content'].strip()
        # Strip markdown code fences if present
        if content.startswith('```'):
            content = content.split('\n', 1)[1] if '\n' in content else content[3:]
        if content.endswith('```'):
            content = content[:-3]
        if content.startswith('json'):
            content = content[4:]
        return json.loads(content.strip())
    except Exception as e:
        print(f'AI analysis failed for {hostname}: {e}')
        return None

def stage_site(url):
    """Crawl a URL, wait for indexing, extract content, analyze with AI, stage for review."""
    parsed = urlparse(url)
    hostname = parsed.hostname or parsed.netloc or url

    # Step 1: Submit crawl
    yacy_crawl(url, depth=1)

    # Step 2: Wait briefly then try Solr extraction
    # (caller should poll or wait -- this tries immediately with what's available)
    docs = yacy_solr_text(hostname)

    # Combine all text content
    all_text = []
    page_title = hostname
    for doc in docs:
        if doc.get('title'):
            t = doc['title'] if isinstance(doc['title'], str) else doc['title'][0]
            if page_title == hostname:
                page_title = t
        if doc.get('text_t'):
            all_text.append(doc['text_t'][:3000])
        if doc.get('description_txt'):
            desc = doc['description_txt'] if isinstance(doc['description_txt'], str) else ' '.join(doc['description_txt'])
            all_text.append(desc)
        if doc.get('h1_txt'):
            all_text.append(' '.join(doc['h1_txt'] if isinstance(doc['h1_txt'], list) else [doc['h1_txt']]))

    combined_text = '\n'.join(all_text)

    if not combined_text:
        # Nothing indexed yet -- stage with minimal info, can re-analyze later
        entry = {
            'url': url,
            'hostname': hostname,
            'title': page_title,
            'status': 'pending_crawl',
            'keywords_en': [],
            'keywords_ja': {},
            'keywords_zh': {},
            'suggested_categories': [],
            'description': '',
            'added': datetime.now(timezone.utc).isoformat(),
        }
        staging = load_staging()
        # Don't duplicate
        staging = [s for s in staging if s['hostname'] != hostname]
        staging.append(entry)
        save_staging(staging)
        return entry

    # Step 3: AI analysis
    existing_cats = list(load_sites().get('categories', {}).keys())
    analysis = ai_analyze_site(hostname, page_title, combined_text, existing_cats)

    if analysis:
        entry = {
            'url': url,
            'hostname': hostname,
            'title': analysis.get('title', page_title),
            'status': 'analyzed',
            'keywords_en': analysis.get('keywords_en', []),
            'keywords_ja': analysis.get('keywords_ja', {}),
            'keywords_zh': analysis.get('keywords_zh', {}),
            'suggested_categories': analysis.get('suggested_categories', []),
            'description': analysis.get('description', ''),
            'added': datetime.now(timezone.utc).isoformat(),
        }
    else:
        entry = {
            'url': url,
            'hostname': hostname,
            'title': page_title,
            'status': 'analysis_failed',
            'keywords_en': [],
            'keywords_ja': {},
            'keywords_zh': {},
            'suggested_categories': [],
            'description': '',
            'added': datetime.now(timezone.utc).isoformat(),
        }

    staging = load_staging()
    staging = [s for s in staging if s['hostname'] != hostname]
    staging.append(entry)
    save_staging(staging)
    return entry

def approve_staged_site(hostname):
    """Move a staged site into the main sites.json database."""
    staging = load_staging()
    entry = next((s for s in staging if s['hostname'] == hostname), None)
    if not entry:
        return False, 'Not found in staging'

    data = load_sites()
    sites = data.get('sites', [])
    categories = data.get('categories', {})

    # Check if site already exists
    existing_idx = next((i for i, s in enumerate(sites) if urlparse(s['url']).hostname == hostname), None)

    site = {
        'url': entry['url'],
        'title': entry.get('title', hostname),
        'keywords': entry.get('keywords_en', []),
        'keywords_ja': entry.get('keywords_ja', {}),
        'keywords_zh': entry.get('keywords_zh', {}),
        'categories': entry.get('suggested_categories', []),
        'priority': 5,
    }

    if existing_idx is not None:
        sites[existing_idx] = site
    else:
        sites.append(site)

    # Auto-create suggested categories that don't exist
    for cat_slug in entry.get('suggested_categories', []):
        if cat_slug not in categories:
            categories[cat_slug] = {
                'description': f'Auto-created from staging: {cat_slug}',
                'keywords': [],
            }
            # Auto-translate via AI
            trans = translate_category_ai(cat_slug, [])
            apply_category_translations(categories[cat_slug], trans)

    data['sites'] = sites
    data['categories'] = categories
    save_sites(data)

    # Remove from staging
    staging = [s for s in staging if s['hostname'] != hostname]
    save_staging(staging)

    return True, 'Approved'

def reanalyze_staged_site(hostname):
    """Re-run AI analysis on a staged site (e.g. after crawl completes)."""
    staging = load_staging()
    entry = next((s for s in staging if s['hostname'] == hostname), None)
    if not entry:
        return None

    docs = yacy_solr_text(hostname)
    all_text = []
    page_title = entry.get('title', hostname)
    for doc in docs:
        if doc.get('title'):
            t = doc['title'] if isinstance(doc['title'], str) else doc['title'][0]
            if page_title == hostname:
                page_title = t
        if doc.get('text_t'):
            all_text.append(doc['text_t'][:3000])
        if doc.get('description_txt'):
            desc = doc['description_txt'] if isinstance(doc['description_txt'], str) else ' '.join(doc['description_txt'])
            all_text.append(desc)

    combined_text = '\n'.join(all_text)
    if not combined_text:
        return entry  # still nothing indexed

    existing_cats = list(load_sites().get('categories', {}).keys())
    analysis = ai_analyze_site(hostname, page_title, combined_text, existing_cats)

    if analysis:
        entry['title'] = analysis.get('title', page_title)
        entry['keywords_en'] = analysis.get('keywords_en', [])
        entry['keywords_ja'] = analysis.get('keywords_ja', {})
        entry['keywords_zh'] = analysis.get('keywords_zh', {})
        entry['suggested_categories'] = analysis.get('suggested_categories', [])
        entry['description'] = analysis.get('description', '')
        entry['status'] = 'analyzed'

    staging = [s for s in staging if s['hostname'] != hostname]
    staging.append(entry)
    save_staging(staging)
    return entry

# -- Data --------------------------------------------------------

def load_sites():
    if SITES_FILE.exists():
        try:
            with open(SITES_FILE, encoding='utf-8') as f:
                return json.load(f)
        except (json.JSONDecodeError, UnicodeDecodeError):
            pass
    return {"categories": {}, "sites": []}

def save_sites(data):
    with open(SITES_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=True)

# -- Watchdog --------------------------------------------------

def _watchdog_load_history():
    """Load watchdog event history from JSON file."""
    if WATCHDOG_FILE.exists():
        try:
            with open(WATCHDOG_FILE, encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {'events': []}

def _watchdog_save_history(data):
    """Save watchdog event history, keeping last 500 events."""
    events = data.get('events', [])
    if len(events) > 500:
        events = sorted(events, key=lambda e: e.get('timestamp', 0), reverse=True)[:500]
        data['events'] = events
    with open(WATCHDOG_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)

def _watchdog_check(url, hostname, prev_hash=''):
    """Perform a live health check on a URL.
    Returns {status, response_ms, content_hash, events, changes}."""
    now = int(time.time())
    events = []
    changes = []
    status = 'up'
    response_ms = 0
    content_hash = prev_hash

    # Fetch the URL
    try:
        start = time.time()
        req = urllib.request.Request(url, headers={
            'User-Agent': '.condo Watchdog/1.0',
            'Accept': 'text/html,application/xhtml+xml,*/*',
        })
        resp = urllib.request.urlopen(req, timeout=10)
        response_ms = int((time.time() - start) * 1000)
        body = resp.read(512 * 1024)  # read up to 512KB
        new_hash = hashlib.sha256(body).hexdigest()[:16]
        status_code = resp.getcode()

        if status_code >= 400:
            status = 'down'
            events.append({
                'timestamp': now,
                'hostname': hostname,
                'type': 'down',
                'description': f'Site returned HTTP {status_code}',
                'changes': [{'type': 'status_code', 'after': status_code}],
            })
        else:
            # Check content hash change
            if prev_hash and new_hash != prev_hash:
                status = 'changed'
                changes.append({'type': 'content_hash', 'before': prev_hash, 'after': new_hash})
                events.append({
                    'timestamp': now,
                    'hostname': hostname,
                    'type': 'changed',
                    'description': f'Content changed (response {response_ms}ms)',
                    'changes': changes[:],
                })
            else:
                events.append({
                    'timestamp': now,
                    'hostname': hostname,
                    'type': 'up',
                    'description': f'Site healthy ({response_ms}ms, HTTP {status_code})',
                    'changes': [],
                })

        content_hash = new_hash

    except Exception as e:
        try:
            response_ms = int((time.time() - start) * 1000)
        except NameError:
            response_ms = 0
        status = 'down'
        err_msg = str(e)[:100]
        events.append({
            'timestamp': now,
            'hostname': hostname,
            'type': 'down',
            'description': f'Site unreachable: {err_msg}',
            'changes': [{'type': 'error', 'after': err_msg}],
        })

    # Compare with directory data for score/rating changes
    try:
        directory = compute_directory()
        dir_entry = None
        for d in directory:
            if d['hostname'] == hostname:
                dir_entry = d
                break
        if dir_entry:
            # Store score/rating info in changes for the frontend
            rating = dir_entry.get('rating', 0)
            pages = dir_entry.get('pages', 0)
            cats = dir_entry.get('categories', [])
            cat_scores = dir_entry.get('cat_scores', {})
            # Add directory metadata to first event
            if events:
                events[0]['dir_rating'] = rating
                events[0]['dir_pages'] = pages
                events[0]['dir_categories'] = cats
    except Exception:
        pass

    # Save events to history file
    try:
        history = _watchdog_load_history()
        history['events'].extend(events)
        _watchdog_save_history(history)
    except Exception as e:
        print(f'[WATCHDOG] Error saving history: {e}', flush=True)

    return {
        'status': status,
        'response_ms': response_ms,
        'content_hash': content_hash,
        'changes': changes,
        'events': events,
    }

# -- YaCy Integration -------------------------------------------

def yacy_crawl(url, depth=1, order_peers=False):
    """Submit a URL to YaCy for crawling.
    If order_peers=True, asks remote peers to crawl and share index back
    instead of crawling locally (saves bandwidth, gets cached peer data)."""
    try:
        params = urllib.parse.urlencode({
            'crawlingURL': url,
            'crawlingDepth': depth,
            'crawlingQ': 'true',
            'indexText': 'on',
            'indexMedia': 'on',
            'crawlOrder': 'on' if order_peers else 'off',
        })
        req = urllib.request.Request(
            f'{YACY_URL}/Crawler_p.html?{params}',
            method='GET'
        )
        urllib.request.urlopen(req, timeout=10)
        return True
    except Exception as e:
        print(f'YaCy crawl failed for {url}: {e}')
        return False

def yacy_search(query, count=20, resource='local'):
    """Search YaCy and return results."""
    try:
        params = urllib.parse.urlencode({
            'query': query,
            'maximumRecords': count,
            'resource': resource,
        })
        req = urllib.request.Request(f'{YACY_URL}/yacysearch.json?{params}')
        resp = urllib.request.urlopen(req, timeout=30)
        data = json.loads(resp.read())
        return data.get('channels', [{}])[0].get('items', [])
    except:
        return []


def yacy_p2p_discover(keywords, max_results=500):
    """Search YaCy local Solr index for sites matching keywords.
    Uses the local index (populated via P2P DHT) instead of live remote queries.
    Filters out low-quality/spam sites.
    Returns list of {url, title, description, host} deduplicated by hostname."""

    # Junk domain patterns to exclude
    _junk_tlds = {'.blogspot.com', '.blogspot.de', '.blogspot.jp', '.wordpress.com',
                  '.tumblr.com', '.livejournal.com', '.fandom.com', '.oocities.org',
                  '.geocities.com', '.angelfire.com', '.tripod.com', '.weebly.com',
                  '.wixsite.com', '.jimdofree.com', '.softonic.cn', '.forem.com'}
    _junk_hosts = {'boards.4chan.org', 'www.oocities.org', 'piratebay.space',
                   'freegogpcgames.com', 'softonic.cn', 'www.freedosgames.de',
                   'rule34.xxx', 'f95zone.to', 'www.abandonwaredos.com',
                   'web.archive.org', 'wikipedia.ddns.net', 'static.spacecrafted.com',
                   'www.wireclub.com', 'www.se7ensins.com', 'www.vgcheat.com',
                   'www.emuparadise.me', 'vimm.net', 'romspure.cc', 'www.romsgames.net',
                   'www.romspedia.com', 'dlpsgame.com', 'nswgame.com', 'www.old-games.com',
                   'gaming.omg.lol', 'fmhy.net', 'steamwebhosting.com',
                   'www.energystar.gov', 'www.wikidata.org'}
    _junk_words = {'download free', 'crack', 'keygen', 'torrent', 'warez',
                   'casino', 'gambling', 'porn', 'xxx', 'escort', 'hentai',
                   'nude', 'nsfw', 'rule 34', 'pirate', 'rom download', 'roms',
                   'cheat', 'hack', 'mod menu', 'free download'}
    # Junk URL patterns (ROM sites, piracy, etc.)
    _junk_url_words = {'rom', 'roms', 'cheat', 'hack', 'emulator', 'emuparadise',
                       'pirate', 'warez', 'crack', 'keygen'}

    # Search title field for relevance -- sites must have keywords in their title
    title_parts = []
    for kw in keywords[:15]:
        title_parts.append(f'title:{kw}')
    # Require at least one keyword in title, boost sites matching multiple
    solr_query = ' OR '.join(title_parts)

    # Fetch 10x the target to give the relevance filter enough candidates
    fetch_count = max(max_results * 10, 500)
    try:
        url = (f'{YACY_URL}/solr/select?q={urllib.parse.quote(solr_query)}'
               f'&rows={fetch_count}&wt=json&fl=sku,title,host_s,description_txt,size_i,wordcount_i')
        resp = urllib.request.urlopen(url, timeout=15)
        data = json.loads(resp.read())
        docs = data.get('response', {}).get('docs', [])
    except Exception as e:
        print(f'[DISCOVER] Local Solr search failed: {e}', flush=True)
        docs = []

    # Count docs per host (sites with more pages = higher quality)
    host_doc_count = {}
    for doc in docs:
        h = doc.get('host_s', '')
        if h:
            host_doc_count[h] = host_doc_count.get(h, 0) + 1

    # Deduplicate and filter
    seen_hosts = set()
    sites = []
    for doc in docs:
        sku = doc.get('sku', '')
        if not sku:
            continue
        host = doc.get('host_s', '') or urlparse(sku).hostname
        if not host or host in seen_hosts:
            continue

        # Filter: skip junk hosts
        if host in _junk_hosts:
            continue
        # Filter: skip junk TLDs
        if any(host.endswith(tld) for tld in _junk_tlds):
            continue
        # Filter: skip IP addresses
        if host.replace('.', '').isdigit():
            continue
        # Filter: skip very short hostnames (likely spam)
        if len(host) < 5:
            continue

        title = doc.get('title', host)
        if isinstance(title, list):
            title = title[0] if title else host
        desc = doc.get('description_txt', '')
        if isinstance(desc, list):
            desc = desc[0] if desc else ''
        title_lower = str(title).lower()

        # Filter: skip junk content in title
        if any(j in title_lower for j in _junk_words):
            continue
        # Filter: skip junk in URL
        url_lower = sku.lower()
        if any(j in url_lower for j in _junk_url_words):
            continue
        # Filter: skip empty/minimal titles
        if not title or title == host or len(str(title).strip()) < 3:
            continue
        # Filter: skip generic Wikipedia articles (keep only major Wikipedia entries)
        if 'wikipedia.org' in host and host_doc_count.get(host, 0) < 3:
            continue
        # Filter: skip sites where host appears only once (likely spam/random mention)
        if host_doc_count.get(host, 0) < 2 and host not in {'www.xbox.com', 'www.playstation.com', 'www.nintendo.com', 'store.steampowered.com', 'www.epicgames.com', 'www.twitch.tv', 'www.ign.com'}:
            continue

        seen_hosts.add(host)
        sites.append({
            'url': sku,
            'title': title,
            'description': str(desc)[:200],
            'host': host,
            'doc_count': host_doc_count.get(host, 1),
        })
        if len(sites) >= max_results:
            break

    # Sort by doc_count (sites with more indexed pages first = higher quality)
    sites.sort(key=lambda s: -s.get('doc_count', 0))
    return sites


def yacy_import_urls(urls, depth=1, use_peers=True):
    """Import URLs into local index.
    If use_peers=True, asks P2P peers to share their cached index
    instead of re-crawling (faster, less bandwidth)."""
    results = []
    for url in urls:
        ok = yacy_crawl(url, depth=depth, order_peers=use_peers)
        results.append({'url': url, 'submitted': ok})
    return results


def yacy_peer_sync(query, count=100):
    """Pull index data from P2P peers by searching globally.
    YaCy automatically caches remote results in the local index
    when resource=global, so a global search IS an index sync."""
    try:
        results = yacy_search(query, count=count, resource='global')
        return len(results)
    except:
        return 0

# -- Custom Ranking ---------------------------------------------

def keyword_frequency(data):
    """Count how often each keyword appears across all sites in each category."""
    freq = {}  # {category: {keyword: count}}
    for site in data.get('sites', []):
        for cat in site.get('categories', []):
            if cat not in freq:
                freq[cat] = {}
            for kw in site.get('keywords', []):
                kw_lower = kw.lower()
                freq[cat][kw_lower] = freq[cat].get(kw_lower, 0) + 1
    return freq

def quadratic_keyword_score(keyword, category, freq_table):
    """Cross-site quadratic penalty: diminishing returns for keywords shared across sites.
    score = 1 / sqrt(frequency_in_category)
    A keyword used by 1 site scores 1.0, by 4 sites scores 0.5, by 9 scores 0.33.
    This prevents a keyword from being spammed across multiple sites in a category."""
    count = freq_table.get(category, {}).get(keyword.lower(), 0)
    if count <= 0:
        return 1.0
    return 1.0 / math.sqrt(count)

def quadratic_site_penalty(matching_count):
    """Per-site quadratic penalty: diminishing returns for too many matching keywords.
    A site with 1 matching keyword gets full credit (1.0 per keyword).
    A site with 4 matching keywords gets 0.5 credit per keyword.
    A site with 9 matching keywords gets 0.33 credit per keyword.
    This prevents a single site from spamming a category with many keywords."""
    if matching_count <= 1:
        return 1.0
    return 1.0 / math.sqrt(matching_count)

def rank_results(query, yacy_results):
    """Re-rank results using category/keyword system with quadratic diminishing returns."""
    data = load_sites()
    categories = data.get('categories', {})
    sites = data.get('sites', [])
    query_lower = query.lower().split()
    freq = keyword_frequency(data)

    site_map = {}
    for site in sites:
        site_map[site['url'].rstrip('/')] = site

    scored = []
    for result in yacy_results:
        url = result.get('link', '')
        title = result.get('title', '')
        description = result.get('description', '')
        score = 0

        matched_site = None
        for site_url, site in site_map.items():
            if url.startswith(site_url):
                matched_site = site
                break

        if matched_site:
            score += matched_site.get('priority', 5) * 10

            site_keywords = [k.lower() for k in matched_site.get('keywords', [])]
            for q in query_lower:
                if q in site_keywords:
                    # Quadratic diminishing returns per category
                    for cat in matched_site.get('categories', []):
                        score += 20 * quadratic_keyword_score(q, cat, freq)

            for cat_slug in matched_site.get('categories', []):
                cat = categories.get(cat_slug, {})
                cat_keywords = [k.lower() for k in cat.get('keywords', [])]
                for q in query_lower:
                    if q in cat_keywords:
                        score += 15 * quadratic_keyword_score(q, cat_slug, freq)

            result['_categories'] = matched_site.get('categories', [])
            result['_site_title'] = matched_site.get('title', '')
        else:
            text = f"{title} {description}".lower()
            for q in query_lower:
                if q in text:
                    score += 5
            result['_categories'] = []
            result['_site_title'] = ''

        result['_score'] = round(score, 1)
        scored.append(result)

    seen_urls = {r.get('link', '').rstrip('/') for r in scored}
    for site in sites:
        site_url = site['url'].rstrip('/')
        if site_url in seen_urls:
            continue

        site_keywords = [k.lower() for k in site.get('keywords', [])]
        cat_keywords = []
        for cat_slug in site.get('categories', []):
            cat = categories.get(cat_slug, {})
            cat_keywords.extend([k.lower() for k in cat.get('keywords', [])])

        all_keywords = site_keywords + cat_keywords + [site.get('title', '').lower()]
        match_score = 0
        for q in query_lower:
            if any(q in kw for kw in all_keywords):
                for cat in site.get('categories', ['']):
                    match_score += 20 * quadratic_keyword_score(q, cat, freq)

        if match_score > 0:
            scored.append({
                'link': site['url'],
                'title': site['title'],
                'description': f"Categories: {', '.join(site.get('categories', []))}",
                '_score': round(match_score + site.get('priority', 5) * 10, 1),
                '_categories': site.get('categories', []),
                '_site_title': site.get('title', ''),
            })

    scored.sort(key=lambda x: x['_score'], reverse=True)
    return scored

# -- Domain Directory -------------------------------------------

def compute_directory(query=None, filter_category=None):
    """Group sites by hostname (subdomains separate, paths collapse).
    Compute per-category quadratic scores, normalize to 1-10."""
    data = load_sites()
    # Extract primary category for query expansion context
    _primary_cat = None
    if filter_category:
        _cats = [c.strip() for c in filter_category.split(',') if c.strip()]
        if _cats:
            _primary_cat = _cats[0]

    # Auto-detect: if the query matches a category name, treat it as the primary category
    # so that related-term expansion uses that category's keywords (e.g. "submarine cables"
    # → expands with 'fiber', 'optic', 'telecom' from the category, not 'naval', 'marine').
    _query_matched_cats = set()  # categories whose name matches the query -- used for boosting
    if query and not _primary_cat:
        q_lower = query.lower().strip()
        q_norm = q_lower.replace(' ', '-').replace('_', '-')
        for slug, cat in data.get('categories', {}).items():
            slug_norm = slug.lower().replace(' ', '-').replace('_', '-')
            if q_norm == slug_norm or q_lower == slug.lower():
                _primary_cat = slug
                _query_matched_cats.add(slug)
                break
            # Substring: query contains slug or slug contains query
            if (q_norm in slug_norm or slug_norm in q_norm) and len(slug_norm) >= 4:
                if not _primary_cat:
                    _primary_cat = slug
                _query_matched_cats.add(slug)
    categories = data.get('categories', {})
    sites = [s for s in data.get('sites', []) if not s.get('_dormant')]
    freq = keyword_frequency(data)

    # Group by hostname
    domain_groups = {}
    for site in sites:
        parsed = urlparse(site['url'])
        host = parsed.hostname or parsed.netloc or site['url']
        if host not in domain_groups:
            domain_groups[host] = []
        domain_groups[host].append(site)

    directory = []
    for host, pages in domain_groups.items():
        all_kw = set()
        all_cats = set()
        for p in pages:
            all_kw.update(k.lower() for k in p.get('keywords', []))
            all_cats.update(p.get('categories', []))

        # Per-category raw score (will be normalized to relative 1-10 after all sites computed)
        cat_raw_scores = {}
        for cat_slug, cat_data in categories.items():
            cat_kw = set(k.lower() for k in cat_data.get('keywords', []))
            if not cat_kw:
                continue

            page_scores = []
            for p in pages:
                pkw = set(k.lower() for k in p.get('keywords', []))
                matching = [kw for kw in pkw if kw in cat_kw]
                match_count = len(matching)
                score = 0.0
                site_pen = quadratic_site_penalty(match_count)
                for kw in matching:
                    score += quadratic_keyword_score(kw, cat_slug, freq) * site_pen
                if cat_slug in p.get('categories', []):
                    score += len(cat_kw) * 0.3
                page_scores.append(score)

            if page_scores:
                cat_raw_scores[cat_slug] = sum(page_scores) / len(page_scores)

        cat_scores = {}  # placeholder, filled after relative normalization
        rating = 0.0

        # Collect stored translations (JA and ZH)
        _kw_trans = {lang: {} for lang in ('ja', 'zh', 'fr', 'it', 'de', 'ko', 'es')}
        for p in pages:
            for lang in _kw_trans:
                _kw_trans[lang].update(p.get(f'keywords_{lang}', {}))
        _cat_trans = {lang: {} for lang in ('ja', 'zh', 'fr', 'it', 'de', 'ko', 'es')}
        for cat_slug in all_cats:
            cat_data = categories.get(cat_slug, {})
            for lang in _cat_trans:
                if f'slug_{lang}' in cat_data:
                    _cat_trans[lang][cat_slug] = cat_data[f'slug_{lang}']
                _kw_trans[lang].update(cat_data.get(f'keywords_{lang}', {}))

        pages.sort(key=lambda x: x.get('priority', 5), reverse=True)
        # Pull through ticker info if any page has it
        _ticker = None
        _ticker_exch = None
        for p in pages:
            if p.get('ticker'):
                _ticker = p['ticker']
                _ticker_exch = p.get('ticker_exchange')
                break
        entry = {
            'hostname': host,
            'title': pages[0].get('title', host),
            'url': pages[0].get('url', f'https://{host}'),
            'pages': len(pages),
            'keywords': sorted(all_kw),
            'categories': sorted(all_cats),
            'cat_scores': {},
            'cat_raw_scores': cat_raw_scores,
            'rating': 0.0,
        }
        if _ticker:
            entry['ticker'] = _ticker
        if _ticker_exch:
            entry['ticker_exchange'] = _ticker_exch
        for lang in ('ja', 'zh', 'fr', 'it', 'de', 'ko', 'es'):
            entry[f'keywords_{lang}'] = _kw_trans[lang]
            entry[f'categories_{lang}'] = _cat_trans[lang]

        if query:
            q_terms = query.lower().split()
            # Expand each term with translations + semantic related terms (invisible broadening)
            expanded_terms = {}  # {original_term: [term, translation1, related1, ...]}
            related_terms_set = set()  # related-only terms (lower weight when matching)
            for term in q_terms:
                variants = {term}
                for t in _flat_translations(term):
                    variants.add(t)
                # Add 4 semantically related terms (deterministic + AI fallback, category-aware)
                for r in get_related_terms(term, n=4, category=_primary_cat):
                    variants.add(r)
                    related_terms_set.add(r)
                expanded_terms[term] = variants

            def _variant_matches(v, kw):
                """Substring match only for variants >= 4 chars; exact match for shorter."""
                if len(v) >= 4:
                    return v in kw
                return v == kw

            q_score = 0.0
            matched_terms = 0
            jp_translations_cache = {t: set(_flat_translations(t)) for t in expanded_terms}
            for term, variants in expanded_terms.items():
                term_matched = False
                # Direct/translation matches score full; related-only matches score half
                for kw in all_kw:
                    if any(_variant_matches(v, kw) for v in variants):
                        term_matched = True
                        # is_related_only: neither the original term nor any of its
                        # translations substring-match this keyword
                        direct_match = _variant_matches(term, kw) or any(
                            _variant_matches(t, kw) for t in jp_translations_cache.get(term, ())
                        )
                        weight = 1.0 if direct_match else 0.5
                        for cat in all_cats:
                            q_score += quadratic_keyword_score(kw, cat, freq) * weight
                        if not all_cats:
                            q_score += weight
                for v in variants:
                    if len(v) >= 4 and v in host.lower():
                        term_matched = True
                        q_score += 2.0
                        break
                for v in variants:
                    if len(v) >= 4 and v in pages[0].get('title', '').lower():
                        term_matched = True
                        q_score += 1.5
                        break
                if term_matched:
                    matched_terms += 1
            # Category-name boost: if the query matched a category and this site is in
            # that category, count it as a full match for ALL query terms (the category
            # tag IS evidence the site is relevant to the query as a whole).
            if _query_matched_cats and (all_cats & _query_matched_cats):
                matched_terms = len(q_terms)
                q_score += 5.0  # significant boost
            entry['query_score'] = round(q_score, 1)
            entry['_matched_all'] = (matched_terms == len(q_terms))

        directory.append(entry)

    # Relative normalization: per category, best site = 10, rest scaled proportionally
    # Collect max raw score per category across all sites
    cat_maxes = {}
    for d in directory:
        for cat_slug, raw in d.get('cat_raw_scores', {}).items():
            if raw > cat_maxes.get(cat_slug, 0):
                cat_maxes[cat_slug] = raw

    # Normalize each site's scores relative to the category max
    all_cat_slugs = list(categories.keys()) if 'categories' in locals() else list(cat_maxes.keys())
    for d in directory:
        cat_scores = {}
        raw_scores = d.get('cat_raw_scores', {})
        for cat_slug in all_cat_slugs:
            raw = raw_scores.get(cat_slug, 0)
            cat_max = cat_maxes.get(cat_slug, 0)
            if cat_max > 0 and raw > 0:
                normalized = round(raw / cat_max * 10, 1)
            else:
                normalized = 0.0
            cat_scores[cat_slug] = normalized
        d['cat_scores'] = cat_scores
        d.pop('cat_raw_scores', None)

        active = [v for v in cat_scores.values() if v > 0]
        d['rating'] = round(sum(active) / len(active), 1) if active else 0.0
        d['rating'] = min(10.0, d['rating'])

    # Filter by categories if requested (comma-separated, AND logic -- must match ALL)
    if filter_category:
        filter_cats = set(c.strip() for c in filter_category.split(',') if c.strip())
        if filter_cats:
            directory = [d for d in directory if filter_cats.issubset(set(d['categories']))]

    # Filter by query (AND logic -- must match ALL terms)
    if query:
        directory = [d for d in directory if d.get('_matched_all', False)]
        for d in directory:
            d.pop('_matched_all', None)
        directory.sort(key=lambda x: (x.get('query_score', 0), x['rating']), reverse=True)
    else:
        directory.sort(key=lambda x: x['rating'], reverse=True)

    return directory

# -- Category Search --------------------------------------------

def search_by_category(category_slug):
    """Return all sites in a category."""
    data = load_sites()
    results = []
    for site in data.get('sites', []):
        if category_slug in site.get('categories', []):
            results.append(site)
    results.sort(key=lambda x: x.get('priority', 0), reverse=True)
    return results

# -- Documentation ---------------------------------------------

DOCS_DIR = Path(__file__).parent / 'docs'

DOCS_LAYOUT = '''<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title} -- .condo</title>
<style>
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:'Noto Sans',Arial,sans-serif;background:#fafafa;color:#1e1e1e;font-size:14px;display:flex;min-height:100vh}}
.docs-sidebar{{width:240px;background:#f0eef5;padding:16px 0;flex-shrink:0;position:fixed;height:100vh;overflow-y:auto;border-right:1px solid rgba(109,40,217,0.1)}}
.docs-sidebar .brand{{padding:14px 20px;font-weight:700;font-size:16px;color:#5b21b6;letter-spacing:-0.01em}}
.docs-sidebar .brand small{{display:block;font-size:10px;color:#5c5c5c;letter-spacing:0.05em;text-transform:uppercase;margin-top:3px;font-weight:700}}
.docs-sidebar a{{display:block;padding:7px 20px;color:#5c5c5c;text-decoration:none;font-size:13px;border-left:3px solid transparent;border-radius:0 4px 4px 0;transition:background .15s}}
.docs-sidebar a:hover{{background:rgba(91,33,182,0.06);color:#5b21b6}}
.docs-sidebar a.active{{border-left-color:#5b21b6;color:#5b21b6;background:rgba(91,33,182,0.08);font-weight:600}}
.docs-main{{margin-left:240px;flex:1;padding:32px 48px;max-width:800px;line-height:1.75}}
.docs-main h1{{font-size:26px;color:#1e1e1e;font-weight:700;letter-spacing:-0.01em;border-bottom:2px solid #6d28d9;padding-bottom:10px;margin-bottom:20px}}
.docs-main h2{{font-size:19px;color:#5b21b6;font-weight:700;margin:24px 0 10px;letter-spacing:-0.01em}}
.docs-main h3{{font-size:15px;color:#1e1e1e;font-weight:700;margin:18px 0 6px}}
.docs-main p{{margin:10px 0}}
.docs-main ul,.docs-main ol{{margin:10px 0 10px 24px}}
.docs-main li{{margin:4px 0}}
.docs-main code{{background:rgba(109,40,217,0.06);padding:0.15em 0.35em;border-radius:3px;font-size:0.9em;font-family:'Noto Sans Mono',Consolas,monospace;color:#6d28d9}}
.docs-main pre{{background:#181820;color:#d0d0d0;padding:16px;border-radius:6px;overflow-x:auto;margin:14px 0;font-size:13px;line-height:1.6;border:1px solid rgba(109,40,217,0.12)}}
.docs-main pre code{{background:none;color:inherit;padding:0;font-size:inherit}}
.docs-main strong{{color:#1e1e1e;font-weight:700}}
.docs-main a{{color:#6d28d9;text-decoration:none}}
.docs-main a:hover{{text-decoration:underline}}
.docs-main blockquote{{border-left:4px solid #7c3aed;margin:14px 0;padding:10px 16px;background:#f5f3ff;border-radius:0 8px 8px 0;box-shadow:0 1px 4px rgba(91,33,182,0.08);font-size:13px}}
.docs-main blockquote p{{margin:4px 0}}
.docs-main blockquote strong{{color:#5b21b6}}
.docs-main table{{border:1px solid rgba(109,40,217,0.15);border-radius:8px;overflow:hidden;border-collapse:collapse;width:100%;margin:14px 0;font-size:13px}}
.docs-main th{{background:rgba(91,33,182,0.06);font-weight:600;padding:8px 12px;text-align:left;color:#5b21b6;font-size:12px}}
.docs-main td{{padding:8px 12px;border-top:1px solid rgba(109,40,217,0.08)}}
.docs-main tr:hover td{{background:#f5f3ff}}
.docs-footer{{margin-top:36px;padding-top:14px;border-top:1px solid rgba(109,40,217,0.12);font-size:12px;color:#5c5c5c}}
.docs-footer a{{color:#6d28d9}}
</style>
</head>
<body>
<div class="docs-sidebar">
  <div class="brand">.condo<small>Documentation</small></div>
  {nav}
</div>
<div class="docs-main">
  {content}
  <div class="docs-footer">
    <a href="http://localhost:8787">Admin Panel</a> &middot;
    <a href="http://localhost:8090">.condo</a>
  </div>
</div>
</body>
</html>'''

def render_docs_page(page_name):
    """Render a documentation page from markdown."""
    # Find all docs
    doc_files = sorted(DOCS_DIR.glob('*.md'))
    nav_items = []
    for f in doc_files:
        slug = f.stem
        text = slug.replace('-', ' ').replace('_', ' ').title()
        # Read frontmatter title
        raw = f.read_text()
        m = re.match(r'^---\s*\n(.*?)\n---', raw, re.DOTALL)
        if m:
            for line in m.group(1).split('\n'):
                if line.startswith('title:'):
                    text = line.split(':', 1)[1].strip().strip('"\'')
                    break
        active = ' class="active"' if slug == page_name else ''
        href = '/docs' if slug == 'index' else f'/docs/{slug}'
        nav_items.append(f'<a href="{href}"{active}>{text}</a>')
    nav_html = '\n  '.join(nav_items)

    # Render requested page
    md_file = DOCS_DIR / f'{page_name}.md'
    if not md_file.exists():
        return None

    raw = md_file.read_text()
    # Strip frontmatter
    content = re.sub(r'^---\s*\n.*?\n---\s*\n', '', raw, count=1, flags=re.DOTALL)
    title = page_name.replace('-', ' ').title()
    m = re.match(r'^---\s*\n(.*?)\n---', raw, re.DOTALL)
    if m:
        for line in m.group(1).split('\n'):
            if line.startswith('title:'):
                title = line.split(':', 1)[1].strip().strip('"\'')

    html_content = markdown.markdown(content, extensions=['fenced_code', 'tables'])
    return DOCS_LAYOUT.format(title=title, nav=nav_html, content=html_content)


# -- X-Ray Site Analyzer ---------------------------------------

class _XRayHTMLParser(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ''
        self.meta_description = ''
        self.meta_canonical = ''
        self.og_tags = {}
        self.scripts = []
        self.link_rels = []
        self.in_title = False
        self._title_parts = []
        self.generator = ''

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'title':
            self.in_title = True
        elif tag == 'meta':
            name = (a.get('name') or '').lower()
            prop = (a.get('property') or '').lower()
            content = a.get('content', '')
            if name == 'description': self.meta_description = content
            elif name == 'generator': self.generator = content
            elif prop == 'og:title': self.og_tags['og:title'] = content
            elif prop == 'og:description': self.og_tags['og:description'] = content
            elif prop == 'og:image': self.og_tags['og:image'] = content
            elif prop == 'og:type': self.og_tags['og:type'] = content
            elif prop == 'og:url': self.og_tags['og:url'] = content
            elif name == 'twitter:card': self.og_tags['twitter:card'] = content
        elif tag == 'link':
            rel = (a.get('rel') or '').lower()
            href = a.get('href', '')
            self.link_rels.append({'rel': rel, 'href': href})
            if rel == 'canonical': self.meta_canonical = href
        elif tag == 'script':
            src = a.get('src', '')
            if src: self.scripts.append(src)

    def handle_endtag(self, tag):
        if tag == 'title':
            self.in_title = False
            self.title = ''.join(self._title_parts).strip()

    def handle_data(self, data):
        if self.in_title:
            self._title_parts.append(data)


def _detect_tech(headers, html_content, scripts):
    techs = []
    server = headers.get('Server', headers.get('server', ''))
    if server:
        techs.append({'name': server.split('/')[0], 'category': 'server', 'detail': server})
    xpb = headers.get('X-Powered-By', headers.get('x-powered-by', ''))
    if xpb:
        techs.append({'name': xpb.split('/')[0], 'category': 'runtime', 'detail': xpb})
    for hk in ('X-Generator', 'x-generator'):
        g = headers.get(hk, '')
        if g: techs.append({'name': g.split('/')[0].split(' ')[0], 'category': 'framework', 'detail': g})
    hl = html_content.lower()
    ss = ' '.join(scripts).lower()
    js_sigs = [
        ('React', ['react.', 'react-dom', '__NEXT_DATA__', '_next/', 'data-reactroot']),
        ('Next.js', ['_next/static', '__next', '__NEXT_DATA__']),
        ('Vue.js', ['vue.', 'vue@', '__vue__', 'v-app', 'data-v-']),
        ('Nuxt', ['_nuxt/', '__nuxt']),
        ('Angular', ['angular.', 'ng-version', 'ng-app']),
        ('Svelte', ['svelte', '__svelte']),
        ('jQuery', ['jquery.min', 'jquery-']),
        ('Alpine.js', ['alpine.', 'x-data=']),
        ('htmx', ['htmx.org', 'hx-get', 'hx-post']),
        ('Astro', ['astro-island', 'astro-slot']),
        ('Gatsby', ['gatsby-', '__gatsby']),
        ('Remix', ['__remix']),
    ]
    djs = set()
    for name, sigs in js_sigs:
        for sig in sigs:
            if sig in hl or sig in ss: djs.add(name); break
    for name in djs:
        techs.append({'name': name, 'category': 'javascript', 'detail': ''})
    css_sigs = [
        ('Bootstrap', ['bootstrap.min', 'bootstrap@', 'class="row', 'class="col-']),
        ('Tailwind CSS', ['tailwindcss', 'tailwind.', 'class="flex ', 'class="grid ']),
        ('Bulma', ['bulma.', 'class="columns']),
        ('Material UI', ['mui-', '@mui/']),
    ]
    for name, sigs in css_sigs:
        mc = sum(1 for sig in sigs if sig in hl or sig in ss)
        if mc >= 2: techs.append({'name': name, 'category': 'css', 'detail': ''})
    an_sigs = [
        ('Google Analytics', ['google-analytics.com', 'googletagmanager.com', 'gtag(']),
        ('Plausible', ['plausible.io']),
        ('Matomo', ['matomo.', 'piwik.']),
        ('Fathom', ['usefathom.com']),
        ('Hotjar', ['hotjar.com']),
        ('Cloudflare Analytics', ['cloudflareinsights.com']),
        ('Umami', ['umami.', 'data-website-id']),
    ]
    for name, sigs in an_sigs:
        for sig in sigs:
            if sig in hl or sig in ss: techs.append({'name': name, 'category': 'analytics', 'detail': ''}); break
    cm_sigs = [
        ('WordPress', ['wp-content/', 'wp-includes/']),
        ('Drupal', ['drupal.', '/sites/default/']),
        ('Ghost', ['ghost.org', 'ghost-']),
        ('Squarespace', ['squarespace.com', 'static.squarespace']),
        ('Wix', ['wix.com', 'parastorage.com']),
        ('Shopify', ['shopify.com', 'cdn.shopify']),
        ('Webflow', ['webflow.com']),
    ]
    for name, sigs in cm_sigs:
        for sig in sigs:
            if sig in hl or sig in ss: techs.append({'name': name, 'category': 'cms', 'detail': ''}); break
    seen = set()
    unique = []
    for t in techs:
        k = t['name'].lower()
        if k not in seen: seen.add(k); unique.append(t)
    return unique


def _check_url_exists(base_url, path, timeout=5):
    try:
        p = urlparse(base_url)
        url = f"{p.scheme}://{p.netloc}{path}"
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        r = urllib.request.Request(url, method='HEAD', headers={'User-Agent': 'condo-xray/1.0'})
        resp = urllib.request.urlopen(r, timeout=timeout, context=ctx)
        return resp.status == 200
    except:
        return False


def _get_ssl_info(hostname, port=443):
    try:
        import socket
        ctx = ssl.create_default_context()
        with ctx.wrap_socket(socket.socket(), server_hostname=hostname) as s:
            s.settimeout(5)
            s.connect((hostname, port))
            cert = s.getpeercert()
        issuer_parts = dict(x[0] for x in cert.get('issuer', []))
        subject_parts = dict(x[0] for x in cert.get('subject', []))
        not_after = cert.get('notAfter', '')
        not_before = cert.get('notBefore', '')
        days_until_expiry = -1
        expiry_date = ''
        if not_after:
            try:
                from email.utils import parsedate_to_datetime
                exp = parsedate_to_datetime(not_after)
                expiry_date = exp.strftime('%Y-%m-%d')
                days_until_expiry = (exp - datetime.now(timezone.utc)).days
            except:
                expiry_date = not_after
        return {
            'valid': True,
            'issuer': issuer_parts.get('organizationName', issuer_parts.get('commonName', 'Unknown')),
            'subject': subject_parts.get('commonName', ''),
            'expiry_date': expiry_date,
            'days_until_expiry': days_until_expiry,
            'not_before': not_before,
            'san': [x[1] for x in cert.get('subjectAltName', [])],
        }
    except Exception as e:
        return {'valid': False, 'error': str(e)}


def _calc_grade(checks):
    total_weight = sum(w for _, w in checks)
    if total_weight == 0: return 'F', 0
    earned = sum(w for passed, w in checks if passed)
    pct = (earned / total_weight) * 100
    if pct >= 90: return 'A', pct
    if pct >= 80: return 'B', pct
    if pct >= 65: return 'C', pct
    if pct >= 50: return 'D', pct
    return 'F', pct


def xray_analyze(target_url):
    parsed = urlparse(target_url)
    hostname = parsed.hostname or ''
    scheme = parsed.scheme or 'https'
    result = {
        'url': target_url, 'hostname': hostname,
        'analyzed_at': datetime.now(timezone.utc).isoformat(),
    }
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(target_url, headers={
        'User-Agent': 'Mozilla/5.0 (compatible; condo-xray/1.0)',
        'Accept': 'text/html,application/xhtml+xml,*/*',
        'Accept-Language': 'en-US,en;q=0.9',
    })
    start = time.time()
    try:
        resp = urllib.request.urlopen(req, timeout=10, context=ctx)
        elapsed = round((time.time() - start) * 1000)
        status_code = resp.status
        resp_headers = {k: v for k, v in resp.getheaders()}
        raw_body = resp.read(2 * 1024 * 1024)
        html_content = raw_body.decode('utf-8', errors='replace')
        page_size = len(raw_body)
    except Exception as e:
        result['error'] = f'Failed to fetch: {e}'
        result['overall_grade'] = 'F'
        result['sections'] = {}
        return result
    xp = _XRayHTMLParser()
    try: xp.feed(html_content)
    except: pass
    result['status_code'] = status_code
    result['response_time_ms'] = elapsed
    result['page_size'] = page_size
    result['title'] = xp.title
    perf_checks = [
        (elapsed < 500, 3), (elapsed < 1000, 2), (elapsed < 2000, 2),
        (page_size < 500_000, 2), (page_size < 2_000_000, 1),
    ]
    pg, pp = _calc_grade(perf_checks)
    result['performance'] = {'response_time_ms': elapsed, 'page_size': page_size,
        'page_size_kb': round(page_size / 1024, 1), 'grade': pg, 'score': round(pp)}
    ssl_info = _get_ssl_info(hostname) if scheme == 'https' else {'valid': False, 'error': 'Not HTTPS'}
    sec_hdrs = {}
    for h in ('X-Frame-Options', 'Content-Security-Policy', 'X-Content-Type-Options',
              'Strict-Transport-Security', 'X-XSS-Protection', 'Referrer-Policy', 'Permissions-Policy'):
        sec_hdrs[h] = resp_headers.get(h, resp_headers.get(h.lower(), ''))
    is_https = scheme == 'https'
    ssl_valid = ssl_info.get('valid', False)
    ssl_ok = ssl_info.get('days_until_expiry', 0) > 30
    sc = [
        (is_https, 3), (ssl_valid, 3), (ssl_ok, 2),
        (bool(sec_hdrs['Strict-Transport-Security']), 2),
        (bool(sec_hdrs['Content-Security-Policy']), 2),
        (bool(sec_hdrs['X-Frame-Options']), 1),
        (bool(sec_hdrs['X-Content-Type-Options']), 1),
    ]
    sg, sp = _calc_grade(sc)
    result['security'] = {
        'ssl': ssl_info, 'https': is_https, 'headers': sec_hdrs,
        'headers_present': [k for k, v in sec_hdrs.items() if v],
        'headers_missing': [k for k, v in sec_hdrs.items() if not v],
        'grade': sg, 'score': round(sp),
    }
    ht = bool(xp.title); hd = bool(xp.meta_description); hc = bool(xp.meta_canonical)
    ho = len(xp.og_tags) >= 2
    hr = _check_url_exists(target_url, '/robots.txt')
    hs = _check_url_exists(target_url, '/sitemap.xml')
    seo_c = [(ht, 3), (hd, 3), (hc, 2), (ho, 2), (hr, 1), (hs, 1)]
    seg, sep = _calc_grade(seo_c)
    result['seo'] = {
        'title': xp.title, 'meta_description': xp.meta_description[:200] if xp.meta_description else '',
        'canonical': xp.meta_canonical, 'og_tags': xp.og_tags,
        'has_robots_txt': hr, 'has_sitemap_xml': hs,
        'grade': seg, 'score': round(sep),
    }
    techs = _detect_tech(resp_headers, html_content, xp.scripts)
    if xp.generator:
        techs.insert(0, {'name': xp.generator.split('/')[0].split(' ')[0], 'category': 'generator', 'detail': xp.generator})
    result['tech'] = techs
    dir_data = compute_directory()
    dir_match = None
    for entry in dir_data:
        if entry.get('hostname', '').lower() == hostname.lower():
            dir_match = entry; break
    result['directory'] = {'in_directory': dir_match is not None, 'entry': dir_match}
    if dir_match:
        related = []
        mcs = set(dir_match.get('categories', []))
        for entry in dir_data:
            if entry['hostname'] == hostname: continue
            ec = set(entry.get('categories', []))
            ov = mcs & ec
            if ov:
                related.append({'hostname': entry['hostname'], 'title': entry.get('title', ''),
                    'categories': list(ov), 'rating': entry.get('rating', 0)})
        related.sort(key=lambda x: x.get('rating', 0), reverse=True)
        result['directory']['related'] = related[:8]
    sec_grades = [pp, sp, sep]
    overall_pct = sum(sec_grades) / len(sec_grades)
    if overall_pct >= 90: result['overall_grade'] = 'A'
    elif overall_pct >= 80: result['overall_grade'] = 'B'
    elif overall_pct >= 65: result['overall_grade'] = 'C'
    elif overall_pct >= 50: result['overall_grade'] = 'D'
    else: result['overall_grade'] = 'F'
    result['overall_score'] = round(overall_pct)
    return result


# -- HTTP Server ------------------------------------------------

class Handler(SimpleHTTPRequestHandler):
    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            import traceback
            print(f'Request error: {e}')
            print(traceback.format_exc())

    # Feature gate map: URL prefix -> required feature
    _FEATURE_GATES = {
        '/api/finance/': 'finance',
        '/api/news/': 'finance',
        '/api/comparisons': 'comparisons',
        '/api/discover': 'discovery',
        '/api/discovery': 'discovery',
        '/api/staging': 'discovery',
        '/api/user/categories': 'categories',
    }

    def _gate_feature(self, path):
        """Check feature gates for a path. Returns True if allowed, sends 403 if not."""
        for prefix, feature in self._FEATURE_GATES.items():
            if path.startswith(prefix):
                user = self._get_session_user()
                if user and not self._check_feature(user, feature):
                    self._json({'error': f'Feature "{feature}" not enabled for your account'}, 403)
                    return False
        return True

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)

        # Feature gate check
        if not self._gate_feature(parsed.path):
            return

        if parsed.path == '/favicon.ico' or parsed.path == '/favicon.svg':
            svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="6" fill="#171717"/><text x="16" y="22" font-family="monospace" font-size="16" font-weight="800" fill="white" text-anchor="middle">.c</text></svg>'
            self.send_response(200)
            self.send_header('Content-Type', 'image/svg+xml')
            self.send_header('Content-Length', len(svg))
            self.end_headers()
            self.wfile.write(svg)
            return
        if parsed.path == '/whitepaper':
            wp = Path(__file__).parent / 'whitepaper.pdf'
            if wp.exists():
                body = wp.read_bytes()
                self.send_response(200)
                self.send_header('Content-Type', 'application/pdf')
                self.send_header('Content-Length', len(body))
                self.send_header('Content-Disposition', 'inline; filename="condo-whitepaper.pdf"')
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()
            return
        if parsed.path == '/':
            # Serve landing page
            landing = Path(__file__).parent / 'landing.html'
            if landing.exists():
                body = landing.read_bytes()
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', len(body))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(302)
            self.send_header('Location', 'http://localhost:8090/yacysearch.html')
            self.end_headers()
            return
        elif parsed.path == '/admin':
            user = self._get_session_user()
            if not user or user['role'] != 'admin':
                self.send_response(302)
                self.send_header('Location', '/admin/login')
                self.end_headers()
                return
            self._serve_html()
        elif parsed.path == '/admin/login':
            self._serve_login_page(is_admin=True)
        elif parsed.path == '/login':
            self._serve_login_page(is_admin=False)
        elif parsed.path == '/register':
            self._serve_register_page()
        elif parsed.path == '/profile':
            user = self._get_session_user()
            if not user:
                self.send_response(302)
                self.send_header('Location', '/login')
                self.end_headers()
                return
            html = PROFILE_PAGE.encode('utf-8', errors='replace')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', len(html))
            self.end_headers()
            self.wfile.write(html)
        elif parsed.path == '/api/auth/me':
            user = self._get_session_user()
            if user:
                self._json(user)
            else:
                self._json({'error': 'not authenticated'}, 401)
        elif parsed.path == '/api/users':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403)
                return
            self._json(user_mgmt.list_users())
        elif parsed.path == '/api/comparisons':
            user = self._get_session_user()
            if not user:
                self._json({'error': 'auth required'}, 401)
                return
            self._json(user_mgmt.list_comparisons(user['id']))
        elif parsed.path == '/api/comparisons/history':
            user = self._get_session_user()
            if not user:
                self._json({'error': 'auth required'}, 401)
                return
            cid = int(params.get('id', ['0'])[0])
            self._json(user_mgmt.get_history(cid, user['id']))
        elif parsed.path == '/api/user/categories':
            user = self._get_session_user()
            if not user:
                self._json({'error': 'auth required'}, 401)
                return
            self._json(user_mgmt.list_user_categories(user['id']))
        elif parsed.path == '/api/notifications':
            user = self._get_session_user()
            if not user:
                self._json({'error': 'auth required'}, 401)
                return
            self._json(user_mgmt.list_notifications(user['id']))
        elif parsed.path == '/api/notifications/count':
            user = self._get_session_user()
            if not user:
                self._json({'error': 'auth required'}, 401)
                return
            self._json({'unread': user_mgmt.count_unread(user['id'])})
        elif parsed.path == '/docs' or parsed.path.startswith('/docs/'):
            self._serve_sphinx_docs(parsed.path)
        elif parsed.path.startswith('/_static/') or parsed.path.startswith('/_sources/'):
            # Sphinx assets referenced from docs pages
            self._serve_sphinx_docs('/docs' + parsed.path)
        elif parsed.path == '/api/search':
            query = params.get('q', [''])[0]
            category = params.get('category', [''])[0]
            if category:
                results = search_by_category(category)
                self._json({'results': results, 'query': '', 'category': category})
            elif query:
                yacy_results = yacy_search(query)
                ranked = rank_results(query, yacy_results)
                self._json({'results': ranked, 'query': query, 'category': ''})
            else:
                self._json({'results': [], 'query': '', 'category': ''})
        elif parsed.path == '/api/sites':
            data = load_sites()
            self._json(data)
        elif parsed.path == '/api/categories':
            data = load_sites()
            self._json(data.get('categories', {}))
        elif parsed.path == '/api/categories/realestate-db':
            from discovery import _load_realestate_db
            db = _load_realestate_db()
            cats = db.get('categories', {})
            # Annotate each with a count of sites using it
            counts = {}
            for s in db.get('sites', []):
                for c in s.get('categories', []):
                    counts[c] = counts.get(c, 0) + 1
            out = {}
            for slug, cat in cats.items():
                out[slug] = {
                    'description': cat.get('description', ''),
                    'keywords': cat.get('keywords', []),
                    'count': counts.get(slug, 0),
                }
            self._json(out)
        elif parsed.path == '/api/locales':
            locale_file = Path(__file__).parent / 'locales.json'
            if locale_file.exists():
                with open(locale_file, encoding='utf-8') as f:
                    self._json(json.load(f))
            else:
                self._json({})
        elif parsed.path == '/api/translate':
            term = params.get('q', [''])[0]
            all_trans = translate_term(term) if term else {}
            self._json({'term': term, 'translations': all_trans})
        elif parsed.path == '/api/directory':
            query = params.get('q', [''])[0] or None
            filter_cat = params.get('category', [''])[0] or None
            pin_raw = params.get('pin', [''])[0] or ''
            pinned_hosts = [h.strip() for h in pin_raw.split(',') if h.strip()]
            directory = compute_directory(query, filter_category=filter_cat)

            if pinned_hosts:
                # Build map of pinned entries
                pin_map = {}
                for d in directory:
                    if d['hostname'] in pinned_hosts:
                        d['pinned'] = True
                        pin_map[d['hostname']] = d

                # For each non-pinned domain, compute similarity to each pin
                for d in directory:
                    if d.get('pinned'):
                        continue
                    d_kw = set(d['keywords'])
                    d_cats = set(d['categories'])
                    per_pin = {}
                    for ph, pe in pin_map.items():
                        p_kw = set(pe['keywords'])
                        p_cats = set(pe['categories'])
                        kw_inter = len(p_kw & d_kw)
                        kw_union = len(p_kw | d_kw)
                        kw_sim = kw_inter / kw_union if kw_union > 0 else 0
                        cat_inter = len(p_cats & d_cats)
                        cat_union = len(p_cats | d_cats)
                        cat_sim = cat_inter / cat_union if cat_union > 0 else 0
                        per_pin[ph] = round((kw_sim * 0.7 + cat_sim * 0.3) * 100)
                    d['match_per_pin'] = per_pin
                    d['match_pct'] = round(sum(per_pin.values()) / len(per_pin)) if per_pin else 0

                # Mark top 3 best matches (by average match)
                others = [d for d in directory if not d.get('pinned')]
                others.sort(key=lambda x: x.get('match_pct', 0), reverse=True)
                for i, d in enumerate(others[:3]):
                    d['best_match'] = i + 1

            self._json({'directory': directory})
        elif parsed.path == '/api/crawl-status':
            # Get YaCy peer stats and active crawl info
            try:
                seed_data = json.loads(urllib.request.urlopen(f'{YACY_URL}/yacy/seedlist.json', timeout=5).read())
                peer = seed_data.get('peers', [{}])[0]
                index_count = int(peer.get('rI', 0))
                url_count = int(peer.get('rU', 0))
                uptime = int(peer.get('Uptime', 0))
            except:
                index_count = 0; url_count = 0; uptime = 0

            # Get our registered sites and their crawl status
            data = load_sites()
            sites = data.get('sites', [])
            site_hosts = []
            for s in sites:
                parsed_url = urlparse(s['url'])
                host = parsed_url.hostname or ''
                site_hosts.append({
                    'hostname': host,
                    'url': s['url'],
                    'title': s.get('title', host),
                    'categories': s.get('categories', []),
                    'keywords': s.get('keywords', []),
                })

            self._json({
                'index_count': index_count,
                'url_count': url_count,
                'uptime_minutes': uptime,
                'sites': site_hosts,
                'yacy_url': YACY_URL,
            })
        elif parsed.path == '/api/discover/status':
            data = load_sites()
            sites = data.get('sites', [])
            cat_filter = params.get('category', [''])[0]
            total = len(sites)
            dormant = [s for s in sites if s.get('_dormant')]
            active = [s for s in sites if not s.get('_dormant')]
            with_kw = [s for s in sites if s.get('keywords')]
            without_kw = [s for s in sites if not s.get('keywords')]
            result = {
                'total': total,
                'dormant': len(dormant),
                'active': len(active),
                'with_keywords': len(with_kw),
                'without_keywords': len(without_kw),
            }
            if cat_filter:
                in_cat = [s for s in sites if cat_filter in s.get('categories', [])]
                in_cat_dormant = [s for s in in_cat if s.get('_dormant')]
                in_cat_with_kw = [s for s in in_cat if s.get('keywords')]
                result['category'] = cat_filter
                result['in_category'] = len(in_cat)
                result['in_category_dormant'] = len(in_cat_dormant)
                result['in_category_with_keywords'] = len(in_cat_with_kw)
            self._json(result)
        elif parsed.path == '/api/staging':
            staging = load_staging()
            self._json(staging)
        elif parsed.path == '/api/crawl-all':
            data = load_sites()
            results = []
            for site in data.get('sites', []):
                ok = yacy_crawl(site['url'])
                results.append({'url': site['url'], 'submitted': ok})
            self._json({'results': results})
        elif parsed.path == '/api/finance/search':
            q = params.get('q', [''])[0]
            if not q:
                self._json({'error': 'q required'}, 400); return
            self._json(finance.search_ticker(q))
        elif parsed.path == '/api/finance/quote':
            sym = params.get('symbol', [''])[0]
            if not sym:
                self._json({'error': 'symbol required'}, 400); return
            q = finance.get_quote(sym)
            self._json(q if q else {'error': 'not found'})
        elif parsed.path == '/api/finance/chart':
            sym = params.get('symbol', [''])[0]
            period = params.get('period', ['6mo'])[0]
            interval = params.get('interval', ['1d'])[0]
            if not sym:
                self._json({'error': 'symbol required'}, 400); return
            self._json(finance.get_chart(sym, period, interval))
        elif parsed.path == '/api/finance/compare':
            syms = params.get('symbols', [''])[0].split(',')
            syms = [s.strip().upper() for s in syms if s.strip()]
            if not syms:
                self._json({'error': 'symbols required'}, 400); return
            self._json(finance.compare_tickers(syms))
        elif parsed.path == '/api/finance/match-sites':
            # Match directory sites to stock tickers
            user = self._get_session_user()
            if not user:
                self._json({'error': 'auth required'}, 401); return
            hosts = params.get('hosts', [''])[0].split(',')
            hosts = [h.strip() for h in hosts if h.strip()]
            if not hosts:
                # Use user's pinned sites or interests
                profile = user_mgmt.get_profile(user['id'])
                data = load_sites()
                interest_set = set(profile.get('interests', []))
                for site in data.get('sites', []):
                    if site.get('_dormant'):
                        continue
                    site_cats = set(site.get('categories', []))
                    if site_cats & interest_set:
                        parsed_url = urlparse(site['url'])
                        h = parsed_url.hostname or ''
                        if h:
                            hosts.append(h)
                hosts = hosts[:20]  # limit
            matches = []
            for host in hosts:
                # Extract company name from hostname
                name = host.replace('www.', '').split('.')[0]
                # Skip generic domains
                if name in ('com', 'org', 'net', 'io', 'dev', 'localhost'):
                    continue
                results = finance.search_ticker(name, max_results=1)
                if results and results[0].get('type') == 'EQUITY':
                    quote = finance.get_quote(results[0]['symbol'])
                    if quote:
                        quote['matched_host'] = host
                        matches.append(quote)
            self._json(matches)
        elif parsed.path == '/api/finance/related':
            # Find directory sites related to a ticker + similar tickers
            sym = params.get('symbol', [''])[0].upper()
            if not sym:
                self._json({'error': 'symbol required'}, 400); return
            # Get quote for name/sector info
            quote = finance.get_quote(sym)
            name = (quote.get('name', '') if quote else sym).lower()
            # Search directory for matching sites
            data = load_sites()
            related_sites = []
            name_words = set(name.replace(',', '').replace('.', '').split())
            name_words.discard('inc'); name_words.discard('ltd'); name_words.discard('corp')
            name_words.add(sym.lower())
            for site in data.get('sites', []):
                if site.get('_dormant'):
                    continue
                site_kws = set(k.lower() for k in site.get('keywords', []))
                host = (urlparse(site['url']).hostname or '').lower()
                host_parts = set(host.replace('.', ' ').split())
                overlap = (name_words & site_kws) | (name_words & host_parts)
                if overlap:
                    related_sites.append({
                        'hostname': urlparse(site['url']).hostname or '',
                        'title': site.get('title', ''),
                        'url': site['url'],
                        'categories': site.get('categories', []),
                        'matched': list(overlap),
                    })
            # Find similar tickers by searching company name keywords (parallel)
            similar = []
            if name_words:
                search_q = [sq for sq in (name_words - {sym.lower()}) if len(sq) >= 3][:2]
                candidate_syms = set()
                for sq in search_q:
                    results = finance.search_ticker(sq, max_results=3)
                    for r in results:
                        if r['symbol'] != sym and r.get('type') == 'EQUITY':
                            candidate_syms.add(r['symbol'])
                # Fetch quotes in parallel
                from concurrent.futures import ThreadPoolExecutor
                with ThreadPoolExecutor(max_workers=4) as ex:
                    futures = {s: ex.submit(finance.get_quote, s) for s in list(candidate_syms)[:6]}
                    for s, f in futures.items():
                        q = f.result()
                        if q:
                            similar.append(q)
                            if len(similar) >= 4:
                                break
            self._json({'sites': related_sites[:10], 'similar': similar[:4]})
        elif parsed.path == '/api/finance/providers':
            # Return which finance providers are configured
            self._json(finance.providers_status())
        elif parsed.path == '/api/finance/unified-search':
            # Search across all configured providers
            q = params.get('q', [''])[0]
            if not q:
                self._json({'error': 'q required'}, 400); return
            provs = params.get('providers', [''])[0]
            prov_list = [p.strip() for p in provs.split(',') if p.strip()] if provs else None
            mr = int(params.get('max_results', ['10'])[0])
            self._json(finance.unified_search(q, max_results=mr, providers=prov_list))
        elif parsed.path == '/api/finance/profile':
            # Comprehensive company profile from all providers
            q = params.get('q', [''])[0]
            if not q:
                self._json({'error': 'q required'}, 400); return
            prov = params.get('provider', [''])[0] or None
            self._json(finance.company_profile(q, provider=prov))
        elif parsed.path == '/api/finance/jquants/search':
            q = params.get('q', [''])[0]
            if not q:
                self._json({'error': 'q required'}, 400); return
            self._json(finance.jquants_search(q))
        elif parsed.path == '/api/finance/jquants/quote':
            code = params.get('code', [''])[0]
            if not code:
                self._json({'error': 'code required'}, 400); return
            q = finance.jquants_quote(code)
            self._json(q if q else {'error': 'not found'})
        elif parsed.path == '/api/finance/jquants/financials':
            code = params.get('code', [''])[0]
            if not code:
                self._json({'error': 'code required'}, 400); return
            self._json(finance.jquants_financials(code))
        elif parsed.path == '/api/finance/gbiz/search':
            q = params.get('q', [''])[0]
            if not q:
                self._json({'error': 'q required'}, 400); return
            self._json(finance.gbiz_search(q))
        elif parsed.path == '/api/finance/gbiz/company':
            cn = params.get('corporate_number', [''])[0]
            if not cn:
                self._json({'error': 'corporate_number required'}, 400); return
            r = finance.gbiz_by_corporate_number(cn)
            self._json(r if r else {'error': 'not found'})
        elif parsed.path == '/api/finance/corpnum/search':
            q = params.get('q', [''])[0]
            if not q:
                self._json({'error': 'q required'}, 400); return
            self._json(finance.corpnum_search(q))
        elif parsed.path == '/api/finance/corpnum/lookup':
            n = params.get('number', [''])[0]
            if not n:
                self._json({'error': 'number required'}, 400); return
            r = finance.corpnum_lookup(n)
            self._json(r if r else {'error': 'not found'})
        elif parsed.path == '/api/finance/edinet/filings':
            date = params.get('date', [''])[0] or None
            doc_type = params.get('doc_type', ['120'])[0]
            self._json(finance.edinet_search_filings(date, doc_type))
        elif parsed.path == '/api/finance/edinet/company':
            code = params.get('edinet_code', [''])[0]
            if not code:
                self._json({'error': 'edinet_code required'}, 400); return
            self._json(finance.edinet_company_filings(code))
        # -- Trading API (GET) ----------------------------
        elif parsed.path == '/api/trading/status':
            if trading is None:
                self._json({'error': 'Trading module not available'}, 500); return
            self._json(trading.trading_status())
        elif parsed.path == '/api/trading/account':
            if trading is None:
                self._json({'error': 'Trading module not available'}, 500); return
            broker = trading.get_broker()
            if not broker or not broker.is_configured():
                self._json({'error': 'No broker configured'}, 400); return
            try:
                self._json(broker.get_account())
            except Exception as e:
                self._json({'error': str(e)}, 500)
        elif parsed.path == '/api/trading/positions':
            if trading is None:
                self._json({'error': 'Trading module not available'}, 500); return
            broker = trading.get_broker()
            if not broker or not broker.is_configured():
                self._json({'error': 'No broker configured'}, 400); return
            sym = params.get('symbol', [''])[0]
            try:
                if sym:
                    pos = broker.get_position(sym.upper())
                    self._json(pos if pos else {'error': 'No position for ' + sym.upper()})
                else:
                    self._json(broker.get_positions())
            except Exception as e:
                self._json({'error': str(e)}, 500)
        elif parsed.path == '/api/trading/orders':
            if trading is None:
                self._json({'error': 'Trading module not available'}, 500); return
            broker = trading.get_broker()
            if not broker or not broker.is_configured():
                self._json({'error': 'No broker configured'}, 400); return
            status_filter = params.get('status', ['all'])[0]
            limit = int(params.get('limit', ['20'])[0])
            try:
                self._json(broker.get_orders(status=status_filter, limit=limit))
            except Exception as e:
                self._json({'error': str(e)}, 500)
        elif parsed.path == '/results':
            html = RESULTS_PAGE.encode('utf-8', errors='replace')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', len(html))
            self.end_headers()
            self.wfile.write(html)
        elif parsed.path == '/terminal':
            html = TERMINAL_PAGE.encode('utf-8', errors='replace')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', len(html))
            self.end_headers()
            self.wfile.write(html)
        elif parsed.path == '/heatmap':
            html = HEATMAP_PAGE.encode('utf-8', errors='replace')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', len(html))
            self.end_headers()
            self.wfile.write(html)
        elif parsed.path == '/compare':
            html = COMPARE_PAGE.encode('utf-8', errors='replace')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', len(html))
            self.end_headers()
            self.wfile.write(html)
        elif parsed.path == '/watchdog':
            html = WATCHDOG_PAGE.encode('utf-8', errors='replace')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', len(html))
            self.end_headers()
            self.wfile.write(html)
        elif parsed.path == '/api/watchdog/check':
            check_url = params.get('url', [''])[0]
            hostname = params.get('hostname', [''])[0]
            prev_hash = params.get('hash', [''])[0]
            if not check_url:
                self._json({'error': 'url required'}, 400)
                return
            result = _watchdog_check(check_url, hostname, prev_hash)
            self._json(result)
        elif parsed.path == '/api/watchdog/history':
            if WATCHDOG_FILE.exists():
                try:
                    with open(WATCHDOG_FILE, encoding='utf-8') as f:
                        self._json(json.load(f))
                except Exception:
                    self._json({'events': []})
            else:
                self._json({'events': []})
        elif parsed.path == '/api/watchdog/trends':
            # P2P interest trends -- how many documents per host per month from Solr
            hosts_param = params.get('hosts', [''])[0]
            hosts = [h.strip() for h in hosts_param.split(',') if h.strip()][:10]
            try:
                trends = {}
                # Get overall monthly trend
                solr_url = f'{YACY_URL}/solr/select?q=*:*&rows=0&wt=json&facet=true&facet.range=load_date_dt&facet.range.start=2025-01-01T00:00:00Z&facet.range.end=2026-12-01T00:00:00Z&facet.range.gap=%2B1MONTH'
                resp = urllib.request.urlopen(solr_url, timeout=10)
                data = json.loads(resp.read())
                ranges = data['facet_counts']['facet_ranges']['load_date_dt']['counts']
                overall = []
                for i in range(0, len(ranges), 2):
                    overall.append({'month': ranges[i][:7], 'count': ranges[i+1]})
                trends['_overall'] = overall
                # Per-host trends
                for host in hosts:
                    try:
                        host_url = f'{YACY_URL}/solr/select?q=host_s:{urllib.parse.quote(host)}&rows=0&wt=json&facet=true&facet.range=load_date_dt&facet.range.start=2025-01-01T00:00:00Z&facet.range.end=2026-12-01T00:00:00Z&facet.range.gap=%2B1MONTH'
                        hr = urllib.request.urlopen(host_url, timeout=10)
                        hd = json.loads(hr.read())
                        hr_ranges = hd['facet_counts']['facet_ranges']['load_date_dt']['counts']
                        host_data = []
                        for i in range(0, len(hr_ranges), 2):
                            host_data.append({'month': hr_ranges[i][:7], 'count': hr_ranges[i+1]})
                        trends[host] = host_data
                    except Exception:
                        trends[host] = []
                self._json(trends)
            except Exception as e:
                self._json({'error': str(e), '_overall': []})
        elif parsed.path == '/news':
            html = NEWS_PAGE.encode('utf-8', errors='replace')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', len(html))
            self.end_headers()
            self.wfile.write(html)
        elif parsed.path == '/dispatch':
            html = DISPATCH_PAGE.encode('utf-8', errors='replace')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', len(html))
            self.end_headers()
            self.wfile.write(html)
        elif parsed.path == '/orbit':
            html = ORBIT_PAGE.encode('utf-8', errors='replace')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', len(html))
            self.end_headers()
            self.wfile.write(html)
        elif parsed.path == '/xray':
            html = XRAY_PAGE.encode('utf-8', errors='replace')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', len(html))
            self.end_headers()
            self.wfile.write(html)
        elif parsed.path == '/dossier':
            html = DOSSIER_PAGE.encode('utf-8', errors='replace')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', len(html))
            self.end_headers()
            self.wfile.write(html)
        elif parsed.path == '/mesh':
            html = MESH_PAGE.encode('utf-8', errors='replace')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', len(html))
            self.end_headers()
            self.wfile.write(html)
        elif parsed.path == '/search':
            html = SEARCH_PAGE.encode('utf-8', errors='replace')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', len(html))
            self.end_headers()
            self.wfile.write(html)
        elif parsed.path == '/topology':
            html = TOPOLOGY_PAGE.encode('utf-8', errors='replace')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', len(html))
            self.end_headers()
            self.wfile.write(html)
        elif parsed.path == '/api/news/briefing':
            syms_raw = params.get('symbols', [''])[0]
            symbols = [s.strip().upper() for s in syms_raw.split(',') if s.strip()]
            if not symbols:
                self._json({'error': 'symbols required (comma-separated)'}, 400); return
            symbols = symbols[:20]  # limit
            cache_key = ','.join(sorted(symbols))
            now = time.time()
            if cache_key in _briefing_cache:
                ts, cached = _briefing_cache[cache_key]
                if now - ts < BRIEFING_TTL:
                    self._json(cached); return
            # Fetch quotes for all symbols in parallel
            from concurrent.futures import ThreadPoolExecutor
            quotes_map = {}
            with ThreadPoolExecutor(max_workers=8) as ex:
                futures = {s: ex.submit(finance.get_quote, s) for s in symbols}
                for s, f in futures.items():
                    q = f.result()
                    if q and not q.get('error'):
                        quotes_map[s] = q
            # Fetch matched directory sites for each symbol
            data = load_sites()
            sites_map = {}
            for sym in symbols:
                quote = quotes_map.get(sym)
                if not quote:
                    continue
                name = quote.get('name', sym).lower()
                name_words = set(name.replace(',', '').replace('.', '').split())
                name_words.discard('inc'); name_words.discard('ltd'); name_words.discard('corp')
                name_words.add(sym.lower())
                matched = []
                for site in data.get('sites', []):
                    if site.get('_dormant'):
                        continue
                    site_kws = set(k.lower() for k in site.get('keywords', []))
                    host = (urlparse(site['url']).hostname or '').lower()
                    host_parts = set(host.replace('.', ' ').split())
                    overlap = (name_words & site_kws) | (name_words & host_parts)
                    if overlap:
                        matched.append({
                            'hostname': urlparse(site['url']).hostname or '',
                            'title': site.get('title', ''),
                            'url': site['url'],
                            'categories': site.get('categories', []),
                        })
                sites_map[sym] = matched[:5]
            # Build data summary for AI
            summary_lines = []
            companies = []
            for sym in symbols:
                q = quotes_map.get(sym)
                if not q:
                    companies.append({'symbol': sym, 'summary': 'Data unavailable', 'price': 0, 'change': 0, 'changePct': 0, 'sites': []})
                    continue
                summary_lines.append(f"{q.get('name','?')} ({sym}): price {q.get('price',0)} {q.get('currency','USD')}, change {q.get('change',0):+.2f} ({q.get('changePct',0):+.2f}%), 52w range {q.get('low52','?')}-{q.get('high52','?')}, vol {q.get('volume','?')}")
                companies.append({
                    'symbol': sym,
                    'name': q.get('name', sym),
                    'price': q.get('price', 0),
                    'change': q.get('change', 0),
                    'changePct': q.get('changePct', 0),
                    'currency': q.get('currency', 'USD'),
                    'high52': q.get('high52', 0),
                    'low52': q.get('low52', 0),
                    'exchange': q.get('exchange', ''),
                    'volume': q.get('volume', 0),
                    'sites': sites_map.get(sym, []),
                    'summary': '',  # filled by AI
                })
            # Call Groq AI for briefing
            briefing_text = ''
            if summary_lines:
                prompt = (
                    "You are a senior financial analyst writing a daily market briefing. "
                    "Summarize the current market situation for these companies in a concise, professional tone. "
                    "Structure your response with these sections (use markdown headers):\n"
                    "## Portfolio Overview\nBrief summary of overall portfolio health.\n"
                    "## Notable Movers\nHighlight significant price movements.\n"
                    "## Sector Trends\nIdentify patterns across sectors.\n"
                    "## Risks to Watch\nKey risks or concerns.\n\n"
                    "Data:\n" + '\n'.join(summary_lines) + "\n\n"
                    "Keep it concise (200-400 words). Use bullet points. Be specific with numbers."
                )
                try:
                    req_data = json.dumps({
                        'model': GROQ_MODEL,
                        'messages': [{'role': 'user', 'content': prompt}],
                        'temperature': 0.4,
                        'max_tokens': 1500,
                    }).encode('utf-8', errors='replace')
                    api_req = urllib.request.Request(GROQ_API, data=req_data, headers={
                        'Content-Type': 'application/json',
                        'Authorization': f'Bearer {GROQ_KEY}',
                        'User-Agent': 'condo/1.0',
                    })
                    resp = urllib.request.urlopen(api_req, timeout=45)
                    result = json.loads(resp.read())
                    briefing_text = result['choices'][0]['message']['content'].strip()
                except Exception as e:
                    print(f'[NEWS] Briefing AI failed: {e}', flush=True)
                    briefing_text = 'Briefing generation temporarily unavailable. Please try again shortly.'
                # Generate per-company summaries
                if len(summary_lines) > 1:
                    per_prompt = (
                        "For each company below, write a 2-3 sentence summary of its current market position. "
                        "Return ONLY valid JSON: {\"summaries\": {\"SYMBOL\": \"summary text\", ...}}\n\n"
                        "Companies:\n" + '\n'.join(summary_lines)
                    )
                    try:
                        req_data2 = json.dumps({
                            'model': GROQ_MODEL,
                            'messages': [{'role': 'user', 'content': per_prompt}],
                            'temperature': 0.3,
                            'max_tokens': 1500,
                        }).encode('utf-8', errors='replace')
                        api_req2 = urllib.request.Request(GROQ_API, data=req_data2, headers={
                            'Content-Type': 'application/json',
                            'Authorization': f'Bearer {GROQ_KEY}',
                            'User-Agent': 'condo/1.0',
                        })
                        resp2 = urllib.request.urlopen(api_req2, timeout=45)
                        result2 = json.loads(resp2.read())
                        content2 = result2['choices'][0]['message']['content'].strip()
                        if '```' in content2:
                            content2 = content2.split('```')[1]
                            if content2.startswith('json'):
                                content2 = content2[4:]
                        summaries = json.loads(content2).get('summaries', {})
                        for c in companies:
                            if c['symbol'] in summaries:
                                c['summary'] = summaries[c['symbol']]
                    except Exception as e:
                        print(f'[NEWS] Per-company summaries failed: {e}', flush=True)
            response = {'briefing': briefing_text, 'companies': companies, 'generated': datetime.now(timezone.utc).isoformat()}
            _briefing_cache[cache_key] = (now, response)
            self._json(response)
        elif parsed.path == '/api/profile':
            user = self._get_session_user()
            if not user:
                self._json({'error': 'auth required'}, 401); return
            profile = user_mgmt.get_profile(user['id'])
            profile['username'] = user['username']
            profile['role'] = user['role']
            # Get top 5 recommendations per interest category
            data = load_sites()
            recs = {}
            for cat_slug in profile.get('interests', []):
                cat = data.get('categories', {}).get(cat_slug, {})
                cat_kws = set(cat.get('keywords', []))
                scored = []
                for site in data.get('sites', []):
                    if site.get('_dormant'):
                        continue
                    site_cats = set(site.get('categories', []))
                    site_kws = set(site.get('keywords', []))
                    if cat_slug in site_cats or len(cat_kws & site_kws) > 0:
                        match = len(cat_kws & site_kws) if cat_kws else 0
                        parsed_url = urlparse(site['url'])
                        scored.append({
                            'hostname': parsed_url.hostname or '',
                            'title': site.get('title', ''),
                            'url': site['url'],
                            'match': match,
                            'categories': site.get('categories', []),
                        })
                scored.sort(key=lambda x: x['match'], reverse=True)
                recs[cat_slug] = scored[:5]
            profile['recommendations'] = recs
            self._json(profile)
        elif parsed.path == '/api/invites':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            include_expired = params.get('all', [''])[0] == '1'
            self._json(user_mgmt.list_invite_codes(include_expired))
        elif parsed.path == '/api/features':
            user = self._get_session_user()
            if not user:
                self._json({'error': 'auth required'}, 401); return
            self._json({
                'features': user_mgmt.get_user_features(user['id']),
                'all_features': user_mgmt.FEATURES,
            })
        elif parsed.path == '/api/features/user':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            uid = int(params.get('user_id', ['0'])[0])
            if not uid:
                self._json({'error': 'user_id required'}, 400); return
            self._json({
                'user_id': uid,
                'features': user_mgmt.get_user_features(uid),
                'all_features': user_mgmt.FEATURES,
            })
        elif parsed.path == '/api/invites/validate':
            code = params.get('code', [''])[0]
            if not code:
                self._json({'error': 'code required'}, 400); return
            invite = user_mgmt.validate_invite_code(code)
            if invite:
                self._json({'valid': True, 'features': invite['features']})
            else:
                self._json({'error': 'Invalid or expired code'}, 400)
        elif parsed.path == '/api/auth/provider':
            self._json({'provider': user_mgmt.get_auth_provider()})
        elif parsed.path == '/api/email/config':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            self._json(user_mgmt.get_email_config())
        elif parsed.path == '/api/discovery/status':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            solr_hosts = discovery.discover_solr_hosts()
            known = discovery.get_known_hosts()
            queue = discovery.load_queue()
            self._json({
                'solr_hosts': len(solr_hosts),
                'known_sites': discovery.get_site_count(),
                'site_cap': discovery.SITE_CAP,
                'new_in_solr': len(set(solr_hosts.keys()) - known),
                'queue_pending': len(queue),
                'queue': queue[:20],
            })
        elif parsed.path == '/api/export':
            import csv, io
            data = load_sites()
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(['url', 'title', 'categories', 'keywords', 'priority'])
            for site in data.get('sites', []):
                writer.writerow([
                    site.get('url', ''),
                    site.get('title', ''),
                    ';'.join(site.get('categories', [])),
                    ';'.join(site.get('keywords', [])),
                    site.get('priority', 5),
                ])
            body = buf.getvalue().encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/csv; charset=utf-8')
            self.send_header('Content-Disposition', 'attachment; filename="sites.csv"')
            self.send_header('Content-Length', len(body))
            self.end_headers()
            self.wfile.write(body)
        elif parsed.path == '/api/topology':
            now = time.time()
            cache_key = 'topology'
            bust = params.get('bust', [''])[0]
            if not bust and cache_key in _topology_cache:
                ts, cached = _topology_cache[cache_key]
                if now - ts < TOPOLOGY_TTL:
                    self._json(cached); return
            # Query YaCy Solr for host facets
            try:
                facet_url = (f'{YACY_URL}/solr/select?q=*:*&rows=0&wt=json'
                             f'&facet=true&facet.field=host_s&facet.limit=500&facet.mincount=1')
                resp = urllib.request.urlopen(facet_url, timeout=15)
                facet_data = json.loads(resp.read())
                host_facets = facet_data.get('facet_counts', {}).get('facet_fields', {}).get('host_s', [])
                # Parse facet pairs: [host, count, host, count, ...]
                hosts = []
                for i in range(0, len(host_facets) - 1, 2):
                    h = host_facets[i]
                    c = int(host_facets[i + 1])
                    if h and len(h) >= 4 and c >= 1:
                        hosts.append((h, c))
                # Sort by doc count descending, take top 200
                hosts.sort(key=lambda x: -x[1])
                hosts = hosts[:200]
                # Extract keywords from host names and TLDs (no extra Solr queries)
                host_keywords = {}
                for h, c in hosts:
                    # Derive keywords from hostname parts
                    parts = h.replace('www.', '').replace('.com', '').replace('.org', '').replace('.net', '').replace('.edu', '').replace('.gov', '')
                    kws = [w.lower() for w in parts.replace('.', ' ').replace('-', ' ').split() if len(w) >= 2]
                    host_keywords[h] = kws[:15]
                # Build nodes
                nodes = []
                for idx, (h, c) in enumerate(hosts):
                    tld = h.rsplit('.', 1)[-1] if '.' in h else 'other'
                    nodes.append({
                        'id': idx,
                        'host': h,
                        'docs': c,
                        'tld': tld,
                        'keywords': host_keywords.get(h, []),
                    })
                # Build edges based on keyword co-occurrence (threshold: 3+ shared keywords)
                edges = []
                for i in range(len(nodes)):
                    kw_i = set(nodes[i]['keywords'])
                    if not kw_i:
                        continue
                    for j in range(i + 1, len(nodes)):
                        kw_j = set(nodes[j]['keywords'])
                        if not kw_j:
                            continue
                        shared = kw_i & kw_j
                        if len(shared) >= 3:
                            edges.append({
                                'source': i,
                                'target': j,
                                'weight': len(shared),
                            })
                total_docs = sum(n['docs'] for n in nodes)
                result = {
                    'nodes': nodes,
                    'edges': edges,
                    'total_docs': total_docs,
                }
                _topology_cache[cache_key] = (now, result)
                self._json(result)
            except Exception as e:
                self._json({'error': str(e)}, 500)
        else:
            # Try serving as a docs page (Sphinx links use relative paths like /scoring.html)
            build_dir = DOCS_DIR / '_build' / 'html'
            rel = parsed.path.strip('/')
            if not rel.endswith('.html'):
                rel = rel + '.html'
            candidate = build_dir / rel
            if candidate.exists() and candidate.is_file():
                # Redirect to /docs/ path for consistency
                self.send_response(302)
                doc_path = '/docs/' + parsed.path.strip('/').replace('.html', '')
                self.send_header('Location', doc_path)
                self.end_headers()
            else:
                self.send_error(404)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(length).decode()

        # Feature gate check
        if not self._gate_feature(parsed.path):
            return

        if parsed.path == '/api/auth/login':
            try:
                req = json.loads(body)
                user = user_mgmt.verify_password(req.get('username',''), req.get('password',''))
                if user:
                    remember = req.get('remember', False)
                    token = user_mgmt.create_session(user['id'], long_lived=remember)
                    max_age = 2592000 if remember else 604800
                    self._json({'ok': True, 'user': user},
                        extra_headers={'Set-Cookie': f'session={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}'})
                else:
                    self._json({'error': 'Invalid username or password'}, 401)
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/auth/send-code':
            # Step 1: validate fields + send verification code
            try:
                req = json.loads(body)
                username = req.get('username', '').strip()
                password = req.get('password', '')
                email_addr = req.get('email', '').strip()
                interests = req.get('interests', [])
                email_freq = req.get('email_freq', 'weekly')
                if not username:
                    self._json({'error': 'Username required'}, 400); return
                if len(password) < 8:
                    self._json({'error': 'Password must be at least 8 characters'}, 400); return
                if not email_addr:
                    self._json({'error': 'Email required for verification'}, 400); return
                # Check username not taken
                existing = user_mgmt.verify_password(username, '')
                if existing is not None:
                    self._json({'error': 'Username already taken'}, 400); return
                users_list = user_mgmt.list_users()
                if any(u['username'] == username for u in users_list):
                    self._json({'error': 'Username already taken'}, 400); return
                # Generate 6-digit code
                import random
                code = str(random.randint(100000, 999999))
                _pending_verifications[email_addr] = {
                    'code': code,
                    'username': username,
                    'password': password,
                    'interests': interests,
                    'email_freq': email_freq,
                    'expires': time.time() + 600,  # 10 min
                }
                # Send verification email
                html = mailer.verification_email(username, code)
                threading.Thread(target=mailer.send_email,
                    args=(email_addr, '.condo - Verify your email', html), daemon=True).start()
                self._json({'ok': True, 'message': 'Verification code sent'})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/auth/register':
            # Step 2: verify code + create account
            try:
                req = json.loads(body)
                email_addr = req.get('email', '').strip()
                code = req.get('code', '').strip()
                if not email_addr or not code:
                    self._json({'error': 'Email and code required'}, 400); return
                pending = _pending_verifications.get(email_addr)
                if not pending:
                    self._json({'error': 'No pending verification. Request a new code.'}, 400); return
                if time.time() > pending['expires']:
                    del _pending_verifications[email_addr]
                    self._json({'error': 'Code expired. Request a new one.'}, 400); return
                if pending['code'] != code:
                    self._json({'error': 'Invalid code'}, 400); return
                # Code valid -- create account
                username = pending['username']
                user = user_mgmt.create_user(username, pending['password'], role='user')
                token = user_mgmt.create_session(user['id'])
                user_mgmt.save_profile(user['id'], email_addr, pending['interests'], pending['email_freq'])
                del _pending_verifications[email_addr]
                self._json({'ok': True, 'user': user},
                    extra_headers={'Set-Cookie': f'session={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=604800'})
            except Exception as e:
                if 'UNIQUE' in str(e):
                    self._json({'error': 'Username already taken'}, 400)
                else:
                    self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/auth/logout':
            user = self._get_session_user()
            if user:
                cookie = self.headers.get('Cookie', '')
                for part in cookie.split(';'):
                    part = part.strip()
                    if part.startswith('session='):
                        user_mgmt.delete_session(part[8:])
            self._json({'ok': True},
                extra_headers={'Set-Cookie': 'session=; Path=/; HttpOnly; Max-Age=0'})
        elif parsed.path == '/api/users/add':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                u = user_mgmt.create_user(req['username'], req['password'], req.get('role', 'user'))
                self._json({'ok': True, 'user': u})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/users/update':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                user_mgmt.update_user(req['id'], req.get('username'), req.get('role'))
                self._json({'ok': True})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/users/password':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                user_mgmt.change_password(req['id'], req['password'])
                self._json({'ok': True})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/users/delete':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                user_mgmt.delete_user(req['id'])
                self._json({'ok': True})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        # -- Invite Codes (admin) --------------------------
        elif parsed.path == '/api/invites/create':
            admin = self._require_admin()
            if not admin:
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                features = req.get('features', [])
                max_uses = req.get('max_uses', 1)
                expires_days = req.get('expires_days', 30)
                invite = user_mgmt.generate_invite_code(admin['id'], features, max_uses, expires_days)
                self._json({'ok': True, 'invite': invite})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/invites/delete':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                user_mgmt.delete_invite_code(req['id'])
                self._json({'ok': True})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/invites/redeem':
            user = self._get_session_user()
            if not user:
                self._json({'error': 'auth required'}, 401); return
            try:
                req = json.loads(body)
                ok = user_mgmt.redeem_invite_code(req['code'], user['id'])
                if ok:
                    self._json({'ok': True, 'features': user_mgmt.get_user_features(user['id'])})
                else:
                    self._json({'error': 'Invalid or expired code'}, 400)
            except Exception as e:
                self._json({'error': str(e)}, 400)
        # -- Feature Management (admin) --------------------
        elif parsed.path == '/api/features/set':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                user_mgmt.set_user_features(req['user_id'], req['features'])
                self._json({'ok': True})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/comparisons/save':
            user = self._get_session_user()
            if not user:
                self._json({'error': 'auth required'}, 401); return
            try:
                req = json.loads(body)
                interval = req.get('interval_days', 49)
                cid = user_mgmt.save_comparison(user['id'], req['name'], req['pinned_hosts'],
                                                interval_days=interval)
                # Take initial snapshot
                directory = compute_directory()
                user_mgmt.add_snapshot(cid, json.dumps(directory))
                self._json({'ok': True, 'id': cid})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/comparisons/snapshot':
            user = self._get_session_user()
            if not user:
                self._json({'error': 'auth required'}, 401); return
            try:
                req = json.loads(body)
                comp = user_mgmt.get_comparison(req['id'], user['id'])
                if not comp:
                    self._json({'error': 'not found'}, 404); return
                directory = compute_directory()
                user_mgmt.add_snapshot(req['id'], json.dumps(directory))
                self._json({'ok': True})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/comparisons/interval':
            user = self._get_session_user()
            if not user:
                self._json({'error': 'auth required'}, 401); return
            try:
                req = json.loads(body)
                user_mgmt.update_comparison_interval(req['id'], user['id'], req['interval_days'])
                self._json({'ok': True})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/comparisons/delete':
            user = self._get_session_user()
            if not user:
                self._json({'error': 'auth required'}, 401); return
            try:
                req = json.loads(body)
                user_mgmt.delete_comparison(req['id'], user['id'])
                self._json({'ok': True})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/user/categories/save':
            user = self._get_session_user()
            if not user:
                self._json({'error': 'auth required'}, 401); return
            try:
                req = json.loads(body)
                name = req.get('name', '').strip()
                keywords = req.get('keywords', [])
                if not name:
                    self._json({'error': 'Name required'}, 400); return
                cid = user_mgmt.save_user_category(user['id'], name, keywords)
                self._json({'ok': True, 'id': cid})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/user/categories/update':
            user = self._get_session_user()
            if not user:
                self._json({'error': 'auth required'}, 401); return
            try:
                req = json.loads(body)
                user_mgmt.update_user_category(req['id'], user['id'], req.get('name', ''), req.get('keywords', []))
                self._json({'ok': True})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/user/categories/delete':
            user = self._get_session_user()
            if not user:
                self._json({'error': 'auth required'}, 401); return
            try:
                req = json.loads(body)
                user_mgmt.delete_user_category(req['id'], user['id'])
                self._json({'ok': True})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/notifications/read':
            user = self._get_session_user()
            if not user:
                self._json({'error': 'auth required'}, 401); return
            try:
                req = json.loads(body)
                if req.get('all'):
                    user_mgmt.mark_all_read(user['id'])
                else:
                    user_mgmt.mark_read(req['id'], user['id'])
                self._json({'ok': True})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/sites':
            try:
                new_data = json.loads(body)
                # Validate structure
                if 'categories' not in new_data or 'sites' not in new_data:
                    self._json({'error': 'Must have categories and sites keys'}, 400)
                    return
                save_sites(new_data)
                self._json({'ok': True})
            except json.JSONDecodeError as e:
                self._json({'error': f'Invalid JSON: {e}'}, 400)
        elif parsed.path == '/api/sites/add':
            try:
                site = json.loads(body)
                # Auto-translate keywords to JA and ZH
                kw_ja, kw_zh = {}, {}
                for kw in site.get('keywords', []):
                    kt = translate_term(kw)
                    if kt.get('ja'): kw_ja[kw] = kt['ja'][0]
                    if kt.get('zh'): kw_zh[kw] = kt['zh'][0]
                site['keywords_ja'] = kw_ja
                site['keywords_zh'] = kw_zh
                # Auto-assign categories based on keyword overlap
                data = load_sites()
                site_kw = set(k.lower() for k in site.get('keywords', []))
                auto_cats = []
                for cat_slug, cat_data in data.get('categories', {}).items():
                    cat_kw = set(k.lower() for k in cat_data.get('keywords', []))
                    if site_kw & cat_kw:  # any overlap
                        auto_cats.append(cat_slug)
                site['categories'] = auto_cats
                data['sites'].append(site)
                save_sites(data)
                yacy_crawl(site['url'])
                self._json({'ok': True, 'auto_categories': auto_cats})
            except json.JSONDecodeError as e:
                self._json({'error': f'Invalid JSON: {e}'}, 400)
        elif parsed.path == '/api/sites/update':
            try:
                req = json.loads(body)
                idx = req.get('index')
                site = req.get('site')
                data = load_sites()
                if idx is not None and 0 <= idx < len(data['sites']):
                    data['sites'][idx] = site
                    save_sites(data)
                    self._json({'ok': True})
                else:
                    self._json({'error': 'Invalid index'}, 400)
            except json.JSONDecodeError as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/sites/delete':
            try:
                req = json.loads(body)
                idx = req.get('index')
                data = load_sites()
                if idx is not None and 0 <= idx < len(data['sites']):
                    data['sites'].pop(idx)
                    save_sites(data)
                    self._json({'ok': True})
                else:
                    self._json({'error': 'Invalid index'}, 400)
            except json.JSONDecodeError as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/categories/add':
            try:
                req = json.loads(body)
                slug = req.get('slug', '').strip().lower().replace(' ', '-')
                if not slug:
                    self._json({'error': 'Slug required'}, 400)
                    return
                # Auto-translate slug, description, and keywords to JA and ZH
                trans = translate_term(slug)
                slug_ja = trans.get('ja', [None])[0] or slug
                slug_zh = trans.get('zh', [None])[0] or slug
                desc = req.get('description', '')
                if desc:
                    dt = translate_term(desc)
                    desc_ja = dt.get('ja', [desc])[0] or desc
                    desc_zh = dt.get('zh', [desc])[0] or desc
                else:
                    desc_ja = desc_zh = desc
                keywords = req.get('keywords', [])
                keywords_ja, keywords_zh = {}, {}
                for kw in keywords:
                    kt = translate_term(kw)
                    if kt.get('ja'): keywords_ja[kw] = kt['ja'][0]
                    if kt.get('zh'): keywords_zh[kw] = kt['zh'][0]
                data = load_sites()
                new_cat = {
                    'description': desc,
                    'description_ja': desc_ja, 'description_zh': desc_zh,
                    'slug_ja': slug_ja, 'slug_zh': slug_zh,
                    'keywords': keywords,
                    'keywords_ja': keywords_ja, 'keywords_zh': keywords_zh
                }
                # Fill gaps with AI if dictionary had no translations
                missing_ja = [kw for kw in keywords if kw not in keywords_ja]
                missing_zh = [kw for kw in keywords if kw not in keywords_zh]
                if missing_ja or missing_zh or slug_ja == slug or slug_zh == slug:
                    ai_trans = translate_category_ai(slug, keywords)
                    if slug_ja == slug and ai_trans.get('slug_ja'):
                        new_cat['slug_ja'] = ai_trans['slug_ja']
                    if slug_zh == slug and ai_trans.get('slug_zh'):
                        new_cat['slug_zh'] = ai_trans['slug_zh']
                    for kw in missing_ja:
                        if ai_trans.get('keywords_ja', {}).get(kw):
                            new_cat['keywords_ja'][kw] = ai_trans['keywords_ja'][kw]
                    for kw in missing_zh:
                        if ai_trans.get('keywords_zh', {}).get(kw):
                            new_cat['keywords_zh'][kw] = ai_trans['keywords_zh'][kw]
                data['categories'][slug] = new_cat
                save_sites(data)
                self._json({'ok': True})
            except json.JSONDecodeError as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/categories/delete':
            try:
                req = json.loads(body)
                slug = req.get('slug')
                data = load_sites()
                if slug in data.get('categories', {}):
                    del data['categories'][slug]
                    # Also remove from all sites' category lists
                    for site in data.get('sites', []):
                        if slug in (site.get('categories') or []):
                            site['categories'] = [c for c in site['categories'] if c != slug]
                    save_sites(data)
                    self._json({'ok': True})
                else:
                    self._json({'error': 'Category not found'}, 400)
            except json.JSONDecodeError as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/import':
            import csv, io, re as _re
            try:
                req = json.loads(body)
                csv_text = req.get('csv', '')
                mode = req.get('mode', 'add')

                # Parse CSV: accept any format - just extract domain names
                domains = []
                lines = [l.strip() for l in csv_text.splitlines() if l.strip()]
                for line in lines:
                    # Strip quotes
                    line = line.strip('"\'')
                    # Remove http(s)://
                    line = _re.sub(r'^https?://', '', line).rstrip('/')
                    # Skip headers and non-domains
                    if '.' not in line or line.lower() in ('url','domain','hostname','site','website'):
                        continue
                    # Take only the hostname part
                    line = line.split('/')[0].strip()
                    if line:
                        domains.append(line)

                if not domains:
                    self._json({'error': 'No domains found in CSV'}, 400)
                    return

                # Helper: scrape keywords from URL
                STOP = frozenset('about after also back been before being between both come could down each even from good have here into just know last left like make many more most much must need next only open other over page same some such take than that their them then there these they this time under very want well were what when where which while with your'.split())

                def _scrape(url):
                    try:
                        import urllib.request as _ur
                        r = _ur.Request(url, headers={'User-Agent':'Mozilla/5.0','Accept-Language':'en'})
                        html_bytes = _ur.urlopen(r, timeout=8).read(500000)  # max 500KB
                        html = html_bytes.decode('utf-8','ignore')
                        import re as _r2
                        # Extract real title
                        tm = _r2.search(r'<title[^>]*>(.*?)</title>', html, _r2.IGNORECASE|_r2.DOTALL)
                        title = ''
                        if tm:
                            title = _r2.sub(r'<[^>]+>','',tm.group(1)).strip()
                            title = _r2.sub(r'\s+',' ',title)
                            title = _r2.split(r'[|\-\u2014\u2013]', title)[0].strip()[:80]
                        html = _r2.sub(r'<script[^>]*>.*?</script>','',html,flags=_r2.DOTALL|_r2.IGNORECASE)
                        html = _r2.sub(r'<style[^>]*>.*?</style>','',html,flags=_r2.DOTALL|_r2.IGNORECASE)
                        text = _r2.sub(r'<[^>]+>',' ',html).lower()
                        words = _r2.findall(r'[a-z]{4,}', text)
                        words = [w for w in words if w not in STOP]
                        from collections import Counter
                        return [w for w,_ in Counter(words).most_common(20)], title
                    except Exception:
                        return [], ''

                # Helper: categorize via Ollama (with timeout via threading)
                def _cat(hostname, keywords):
                    result = ['real-estate']
                    def _do():
                        try:
                            kw = ', '.join(keywords[:10])
                            client = discovery._get_openai_client()
                            resp = client.chat.completions.create(
                                model=discovery.OPENAI_MODEL,
                                messages=[
                                    {'role':'system','content':'You are a JSON API. Output only a JSON array of category slugs like ["real-estate"].'},
                                    {'role':'user','content':'Categorize: ' + hostname + ' keywords: ' + kw + ' Return JSON array of 1-3 slugs.'},
                                ],
                                temperature=0.1, max_tokens=60,
                            )
                            import json as _j, re as _r3
                            content = resp.choices[0].message.content.strip()
                            content = _r3.sub(r'^```(?:json)?\s*|\s*```$','',content).strip()
                            cats = _j.loads(content)
                            if isinstance(cats, list):
                                result.clear()
                                result.extend([c for c in cats if isinstance(c,str)])
                        except Exception:
                            pass
                    t2 = threading.Thread(target=_do, daemon=True)
                    t2.start()
                    t2.join(timeout=15)  # max 15s per categorization
                    return result if result else ['real-estate']

                # State shared with background thread
                state = {'done': 0, 'total': len(domains), 'added': 0, 'running': True}

                data = load_sites()
                if mode == 'replace':
                    data['sites'] = []
                    save_sites(data)

                existing = {s.get('hostname') or _re.sub(r'^https?://','',s.get('url','')).split('/')[0]
                           for s in data['sites']}

                # Shared results list + lock for thread-safe writes
                import threading as _th
                results_lock = _th.Lock()
                results_list = []

                def _process_domain(domain):
                    """Process one domain: scrape + categorize. Returns site dict or None."""
                    try:
                        if domain in existing:
                            return None
                        url = 'https://' + domain
                        kw, title = _scrape(url)
                        if not kw:
                            return None  # skip inaccessible
                        if not title or len(title) <= 3:
                            title = domain.split('.')[0].replace('-',' ').replace('_',' ').title()
                        cats = _cat(domain, kw)
                        return {
                            'hostname': domain,
                            'url': url,
                            'title': title,
                            'keywords': kw,
                            'categories': cats,
                            'score': 0,
                            'discovered_at': datetime.now(timezone.utc).isoformat(),
                        }
                    except Exception as e2:
                        print(f'[IMPORT] Error on {domain}: {e2}', flush=True)
                        return None

                def _run():
                    try:
                        from concurrent.futures import ThreadPoolExecutor, as_completed
                        d = load_sites()
                        batch_count = 0
                        WORKERS = 8  # 8 sites en parallele

                        # Filter out already existing domains
                        todo = [dom for dom in domains if dom not in existing]
                        print(f'[IMPORT] Starting: {len(todo)} domains to process with {WORKERS} workers', flush=True)

                        with ThreadPoolExecutor(max_workers=WORKERS) as executor:
                            futures = {executor.submit(_process_domain, dom): dom for dom in todo}
                            for future in as_completed(futures):
                                domain = futures[future]
                                try:
                                    site = future.result()
                                    if site:
                                        with results_lock:
                                            d['sites'].append(site)
                                            existing.add(domain)
                                            state['added'] += 1
                                            batch_count += 1
                                            # Save every 20 sites
                                            if batch_count % 20 == 0:
                                                save_sites(d)
                                                print(f'[IMPORT] Progress: {state["added"]} added / {len(todo)} total', flush=True)
                                except Exception as e3:
                                    print(f'[IMPORT] Future error on {domain}: {e3}', flush=True)
                                state['done'] += 1

                        # Final save
                        save_sites(d)
                        print(f'[IMPORT] Done: {state["added"]} sites added out of {len(todo)} attempted', flush=True)
                    except Exception as e_main:
                        print(f'[IMPORT] Fatal error: {e_main}', flush=True)
                    finally:
                        state['running'] = False

                t = threading.Thread(target=_run, daemon=True)
                t.start()

                self._json({'ok': True, 'total': len(domains), 'mode': mode,
                           'message': f'Processing {len(domains)} domains in background. Check progress at /api/import/status'})
            except Exception as e:
                self._json({'error': str(e)}, 400)

        elif parsed.path == '/api/import/status':
            # Return current import progress (stored in module-level var)
            self._json({'running': False, 'message': 'No import running'})
        elif parsed.path == '/api/crawl':
            try:
                req = json.loads(body)
                ok = yacy_crawl(req['url'], req.get('depth', 1))
                self._json({'submitted': ok})
            except:
                self._json({'error': 'Invalid request'}, 400)
        elif parsed.path == '/api/staging/add':
            user = self._get_session_user()
            if not user or user['role'] != 'admin':
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                url = req['url']
                # Run staging in a background thread
                result = {'status': 'submitted', 'url': url}
                def do_stage():
                    stage_site(url)
                t = threading.Thread(target=do_stage, daemon=True)
                t.start()
                self._json(result)
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/staging/approve':
            user = self._get_session_user()
            if not user or user['role'] != 'admin':
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                ok, msg = approve_staged_site(req['hostname'])
                self._json({'ok': ok, 'message': msg})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/staging/reject':
            user = self._get_session_user()
            if not user or user['role'] != 'admin':
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                staging = load_staging()
                staging = [s for s in staging if s['hostname'] != req['hostname']]
                save_staging(staging)
                self._json({'ok': True})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/staging/reanalyze':
            user = self._get_session_user()
            if not user or user['role'] != 'admin':
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                def do_reanalyze():
                    reanalyze_staged_site(req['hostname'])
                t = threading.Thread(target=do_reanalyze, daemon=True)
                t.start()
                self._json({'ok': True, 'status': 'reanalyzing'})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/crawl-stop':
            # Terminate all active crawls via YaCy
            try:
                urllib.request.urlopen(f'{YACY_URL}/Crawler_p.html?crawlingMode=url&mustnotmatch=.*&intention=stop', timeout=5)
                # Also try the API approach
                urllib.request.urlopen(f'{YACY_URL}/Steering.html?terminate=crawls', timeout=5)
            except:
                pass
            self._json({'ok': True})
        elif parsed.path == '/api/profile':
            user = self._get_session_user()
            if not user:
                self._json({'error': 'auth required'}, 401); return
            try:
                req = json.loads(body)
                email_addr = req.get('email', '')
                interests = req.get('interests', [])
                email_freq = req.get('email_freq', 'weekly')
                # Check if this is a first-time profile save (new registration)
                old_profile = user_mgmt.get_profile(user['id'])
                user_mgmt.save_profile(user['id'], email_addr, interests, email_freq)
                if old_profile and not old_profile.get('interests'):
                    # First time setting interests -- send welcome email
                    threading.Thread(target=mailer.send_welcome,
                        args=(user['id'], user['username'], email_addr, interests), daemon=True).start()
                self._json({'ok': True})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/email/config':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                user_mgmt.save_email_config(req)
                self._json({'ok': True})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/email/test':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                html = mailer.welcome_email('TestUser', ['machine-learning', 'web-development', 'cybersecurity'])
                ok = mailer.send_email(req.get('to', ''), '.condo Test Email', html)
                self._json({'ok': ok})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/discover/search':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                keywords = req.get('keywords', [])
                max_results = int(req.get('max_results', 500))
                if not keywords:
                    self._json({'error': 'keywords required'}, 400); return
                sites = yacy_p2p_discover(keywords, max_results)
                self._json({'ok': True, 'sites': sites, 'count': len(sites)})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/discover/import':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                urls = req.get('urls', [])
                category = req.get('category', '')
                keywords = req.get('keywords', [])
                depth = int(req.get('depth', 1))
                if not urls:
                    self._json({'error': 'urls required'}, 400); return
                # Ask peers for their cached index (no re-crawl)
                use_peers = req.get('use_peers', True)
                results = yacy_import_urls(urls, depth=depth, use_peers=use_peers)
                # Add to sites.json with the specified category/keywords
                data = load_sites()
                sites_list = data.get('sites', [])
                categories = data.get('categories', {})
                added = 0
                for item in req.get('sites', []):
                    host = item.get('host', '')
                    if any(urlparse(s['url']).hostname == host for s in sites_list):
                        continue
                    sites_list.append({
                        'url': item.get('url', f'https://{host}'),
                        'title': item.get('title', host),
                        'keywords': keywords,
                        'keywords_ja': {},
                        'keywords_zh': {},
                        'categories': [category] if category else [],
                        'priority': 5,
                        '_discovered': True,
                    })
                    added += 1
                # Ensure category exists
                if category and category not in categories:
                    categories[category] = {
                        'description': f'Discovered via P2P search',
                        'keywords': keywords,
                    }
                data['sites'] = sites_list
                data['categories'] = categories
                save_sites(data)
                submitted = sum(1 for r in results if r['submitted'])
                self._json({'ok': True, 'added': added, 'crawls_submitted': submitted})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/discover/sync':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                keywords = req.get('keywords', [])
                if not keywords:
                    self._json({'error': 'keywords required'}, 400); return
                # Global search pulls peer index into local cache
                synced = yacy_peer_sync(' '.join(keywords), count=req.get('count', 200))
                self._json({'ok': True, 'synced': synced})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/discover/auto':
            # Full automated pipeline: create category → AI keywords → P2P search → import
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                category = req.get('category', '').strip()
                seed_keywords = req.get('keywords', [])
                max_sites = int(req.get('max_sites', 500))
                # Sources: list of strings, any combination of 'wikidata', 'yacy', 'realestate'
                sources = req.get('sources', [])
                if isinstance(sources, str):
                    sources = [sources]
                sources = [s.lower() for s in sources]
                if not category:
                    self._json({'error': 'category required'}, 400); return
                if not sources:
                    self._json({'error': 'select at least one data source'}, 400); return

                # Step 1: Ensure category exists
                data = load_sites()
                is_new_cat = category not in data.get('categories', {})
                if is_new_cat:
                    new_cat = {
                        'description': f'Auto-created: {category.replace("-"," ")}',
                        'keywords': seed_keywords,
                    }
                    data.setdefault('categories', {})[category] = new_cat
                    save_sites(data)

                # Step 2: AI keyword expansion
                ai_keywords = []
                try:
                    prompt = "Given a web directory category '" + category + "' with these seed keywords: " + ', '.join(seed_keywords) + ". Suggest 20 more single-word keywords (one word each, lowercase, no phrases). Return ONLY a JSON array of strings."
                    req_data_ai = json.dumps({
                        'model': GROQ_MODEL,
                        'messages': [{'role': 'user', 'content': prompt}],
                        'temperature': 0.5,
                        'max_tokens': 500,
                    }).encode('utf-8', errors='replace')
                    api_req = urllib.request.Request(GROQ_API, data=req_data_ai, headers={
                        'Content-Type': 'application/json',
                        'Authorization': f'Bearer {GROQ_KEY}',
                        'User-Agent': 'condo/1.0',
                    })
                    resp_ai = urllib.request.urlopen(api_req, timeout=20)
                    result_ai = json.loads(resp_ai.read())
                    content = result_ai['choices'][0]['message']['content'].strip()
                    if content.startswith('```'):
                        content = content.split('\n', 1)[1]
                    if content.endswith('```'):
                        content = content[:-3]
                    if content.startswith('json'):
                        content = content[4:]
                    ai_keywords = json.loads(content.strip())
                except Exception as e:
                    ai_keywords = []

                # Flatten any multi-word phrases into single words
                raw = seed_keywords + [k.lower() for k in ai_keywords]
                all_keywords = list(set(w for phrase in raw for w in phrase.split() if len(w) >= 2))

                # Update category with all keywords + translate
                data = load_sites()
                if category in data.get('categories', {}):
                    data['categories'][category]['keywords'] = all_keywords
                    # Translate category + keywords (retry once on failure)
                    trans = translate_category_ai(category, all_keywords)
                    if not trans:
                        __import__('time').sleep(3)
                        trans = translate_category_ai(category, all_keywords)
                    if trans:
                        apply_category_translations(data['categories'][category], trans)
                    save_sites(data)

                # Step 3: Search for sites from selected sources
                from discovery import discover_companies_wikidata, discover_companies_by_industry, discover_realestate_db
                found_sites = []
                source_counts = {}

                # Wikidata: verified companies via SPARQL + entity API
                if 'wikidata' in sources:
                    try:
                        wd_sites = discover_companies_wikidata(seed_keywords, max_results=min(max_sites, 50))
                        wd_industry = discover_companies_by_industry(category.replace('-', ' '), max_results=min(max_sites, 50))
                        wd_hosts = {s['host'] for s in wd_sites}
                        for s in wd_industry:
                            if s['host'] not in wd_hosts:
                                wd_sites.append(s)
                                wd_hosts.add(s['host'])
                        existing = {s['host'] for s in found_sites}
                        for s in wd_sites:
                            if s['host'] not in existing:
                                found_sites.append(s)
                        source_counts['wikidata'] = len(wd_sites)
                        print(f'[DISCOVER] Wikidata found {len(wd_sites)} verified companies', flush=True)
                    except Exception as e:
                        print(f'[DISCOVER] Wikidata search failed: {e}', flush=True)

                # Real-estate database: 5500 curated property/REIT/capital firms
                if 'realestate' in sources and len(found_sites) < max_sites:
                    try:
                        re_sites = discover_realestate_db(
                            keywords=all_keywords,
                            category_match=category,
                            max_results=max_sites - len(found_sites)
                        )
                        existing = {s['host'] for s in found_sites}
                        added_re = 0
                        for s in re_sites:
                            if s['host'] not in existing:
                                found_sites.append(s)
                                added_re += 1
                        source_counts['realestate'] = added_re
                        print(f'[DISCOVER] Real-estate DB matched {added_re} sites', flush=True)
                    except Exception as e:
                        print(f'[DISCOVER] Real-estate DB search failed: {e}', flush=True)

                # YaCy P2P: anything else (only if other sources didn't fill the quota)
                if 'yacy' in sources and len(found_sites) < max_sites:
                    yacy_sites = yacy_p2p_discover(all_keywords, max_results=max_sites - len(found_sites))
                    existing = {s['host'] for s in found_sites}
                    added_yacy = 0
                    for s in yacy_sites:
                        if s.get('host', '') not in existing:
                            found_sites.append(s)
                            added_yacy += 1
                    source_counts['yacy'] = added_yacy
                    print(f'[DISCOVER] YaCy P2P added {added_yacy} sites', flush=True)

                # Step 4: Import -- extract real keywords from Solr for each site
                from discovery import extract_keywords_tfidf
                sites_list = data.get('sites', [])
                known_hosts = {urlparse(s['url']).hostname for s in sites_list}
                added = 0
                cat_kw_set = set(k.lower() for k in all_keywords)
                for site in found_sites:
                    host = site.get('host', '')
                    if not host or host in known_hosts:
                        continue
                    # Extract actual keywords from Solr via TF-IDF
                    site_kws = extract_keywords_tfidf(host)
                    kw_list = [kw for kw, _ in site_kws] if site_kws else []
                    # Pre-curated DB sites bring their own keywords as fallback
                    if not kw_list and site.get('keywords'):
                        kw_list = list(site['keywords'])
                    site_kw_set = set(k.lower() for k in kw_list)

                    # Relevance check -- every source needs to prove a real connection to the category.
                    # Substring on a single common word ('telecom' in 'Telecom Animation Film') is too
                    # weak. Require either an explicit category tag, multi-keyword signal, or a
                    # multi-character word match.
                    src = site.get('_source', '')
                    overlap = site_kw_set & cat_kw_set
                    title_lower = site.get('title', '').lower()
                    desc_lower = (site.get('description') or '').lower()
                    cat_words = [k.lower() for k in cat_kw_set if len(k) >= 5]
                    title_word_hits = sum(1 for k in cat_words if k in title_lower)
                    desc_word_hits = sum(1 for k in cat_words if k in desc_lower)
                    # Curated sources may carry their own category tags -- accept those as primary signal
                    site_cats_norm = [c.lower().replace(' ', '-').replace('_', '-')
                                      for c in (site.get('categories') or [])]
                    cat_norm = category.lower().replace(' ', '-').replace('_', '-')
                    cat_tag_match = any(cat_norm == sc or cat_norm in sc or sc in cat_norm for sc in site_cats_norm)

                    # An explicit category tag is the only single-signal pass.
                    # Otherwise require multiple weak signals to avoid generic-word false positives
                    # (e.g. "Telecom Animation Film" matching "underwater cables" via 'telecom').
                    if src in ('wikidata', 'realestate'):
                        if cat_tag_match:
                            pass  # accept
                        else:
                            signals = (
                                (1 if len(overlap) >= 2 else 0)
                                + (1 if title_word_hits >= 2 else 0)
                                + (1 if title_word_hits >= 1 and desc_word_hits >= 1 else 0)
                                + (1 if title_word_hits >= 1 and len(overlap) >= 1 else 0)
                            )
                            if signals < 1:
                                continue
                    else:
                        # YaCy raw P2P: strict -- need 2+ overlap or 2+ title word hits
                        if len(overlap) < 2 and title_word_hits < 2:
                            continue

                    new_entry = {
                        'url': site.get('url', f'https://{host}'),
                        'title': site.get('title', host),
                        'keywords': kw_list,
                        'categories': [category] + [c for c in (site.get('categories') or []) if c != category],
                        'priority': 5,
                        '_discovered': True,
                        '_source': src or 'yacy',
                    }
                    if site.get('ticker'):
                        new_entry['ticker'] = site['ticker']
                    if site.get('ticker_exchange'):
                        new_entry['ticker_exchange'] = site['ticker_exchange']
                    sites_list.append(new_entry)
                    known_hosts.add(host)
                    added += 1

                data['sites'] = sites_list
                save_sites(data)

                urls_to_crawl = []  # Already in Solr, no need to crawl
                if False:
                    threading.Thread(target=bg_crawl, daemon=True).start()

                # Include existing translations for the UI
                cat_data = data.get('categories', {}).get(category, {})
                self._json({
                    'ok': True,
                    'category': category,
                    'seed_keywords': seed_keywords,
                    'ai_keywords': ai_keywords,
                    'all_keywords': all_keywords,
                    'sites_found': len(found_sites),
                    'sites_added': added,
                    'sources_used': sources,
                    'source_counts': source_counts,
                    'translations': {
                        'slug_ja': cat_data.get('slug_ja', ''),
                        'slug_zh': cat_data.get('slug_zh', ''),
                        'keywords_ja': cat_data.get('keywords_ja', {}),
                        'keywords_zh': cat_data.get('keywords_zh', {}),
                    }
                })
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/discover/translate':
            # Translate a category + keywords via AI, return for admin review
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                cat_slug = req.get('category', '')
                keywords = req.get('keywords', [])
                if not cat_slug:
                    self._json({'error': 'category required'}, 400); return
                trans = translate_category_ai(cat_slug, keywords)
                self._json({'ok': True, 'translations': trans})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/discover/save-translations':
            # Save reviewed translations to sites.json
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                cat_slug = req.get('category', '')
                trans = req.get('translations', {})
                if not cat_slug:
                    self._json({'error': 'category required'}, 400); return
                data = load_sites()
                if cat_slug in data.get('categories', {}):
                    apply_category_translations(data['categories'][cat_slug], trans)
                    save_sites(data)
                    self._json({'ok': True})
                else:
                    self._json({'error': 'category not found'}, 404)
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/discover/ai-keywords':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                category = req.get('category', '')
                seed_keywords = req.get('keywords', [])
                # Use Groq to suggest more keywords
                prompt = "Given a web directory category '" + category + "' with these seed keywords: " + ', '.join(seed_keywords) + ". Suggest 20 more single-word keywords (one word each, lowercase, no phrases) that would help find websites in this category. Return ONLY a JSON array of strings, no explanation."
                req_data = json.dumps({
                    'model': GROQ_MODEL,
                    'messages': [{'role': 'user', 'content': prompt}],
                    'temperature': 0.5,
                    'max_tokens': 500,
                }).encode('utf-8', errors='replace')
                api_req = urllib.request.Request(GROQ_API, data=req_data, headers={
                    'Content-Type': 'application/json',
                    'Authorization': f'Bearer {GROQ_KEY}',
                    'User-Agent': 'condo/1.0',
                })
                resp = urllib.request.urlopen(api_req, timeout=20)
                result = json.loads(resp.read())
                content = result['choices'][0]['message']['content'].strip()
                if content.startswith('```'):
                    content = content.split('\n', 1)[1]
                if content.endswith('```'):
                    content = content[:-3]
                if content.startswith('json'):
                    content = content[4:]
                suggested = json.loads(content.strip())
                self._json({'ok': True, 'keywords': suggested})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/discovery/seed':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            try:
                req = json.loads(body)
                url = req.get('url', '').strip()
                depth = int(req.get('depth', 3))
                if not url:
                    self._json({'error': 'url required'}, 400); return
                if depth < 1 or depth > 5:
                    self._json({'error': 'depth must be 1-5'}, 400); return
                ok = discovery.submit_seed(url, depth)
                self._json({'ok': ok})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/discovery/run':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            try:
                added = discovery.run_discovery_cycle()
                self._json({'ok': True, 'added': added})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/discovery/batch':
            if not self._require_admin():
                self._json({'error': 'admin required'}, 403); return
            try:
                applied = discovery.run_batch_cycle()
                self._json({'ok': True, 'applied': applied})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/xray/analyze':
            try:
                req = json.loads(body)
                target_url = req.get('url', '').strip()
                if not target_url:
                    self._json({'error': 'url required'}, 400); return
                if not target_url.startswith('http://') and not target_url.startswith('https://'):
                    target_url = 'https://' + target_url
                # Check cache
                now = time.time()
                if target_url in _xray_cache:
                    ts, cached = _xray_cache[target_url]
                    if now - ts < XRAY_TTL:
                        self._json(cached); return
                result = xray_analyze(target_url)
                _xray_cache[target_url] = (now, result)
                self._json(result)
            except Exception as e:
                self._json({'error': str(e)}, 500)
        elif parsed.path == '/api/dispatch/generate':
            try:
                req = json.loads(body)
                sources = req.get('sources', [])
                categories_filter = req.get('categories', [])
                symbols = req.get('symbols', [])
                style = req.get('style', 'standard')
                tone = req.get('tone', 'professional')
                custom_notes = req.get('custom_notes', '')

                # Build cache key
                cache_key = json.dumps({
                    's': sorted(sources), 'c': sorted(categories_filter),
                    'sy': sorted(symbols), 'st': style, 't': tone
                }, sort_keys=True)
                now = time.time()
                if cache_key in _dispatch_cache:
                    ts, cached = _dispatch_cache[cache_key]
                    if now - ts < DISPATCH_TTL:
                        self._json(cached); return

                # Gather data from existing APIs
                context_parts = []

                # 1. Directory data
                if 'directory' in sources or 'trends' in sources:
                    data_sites = load_sites()
                    all_cats = data_sites.get('categories', {})
                    directory = compute_directory(filter_category=','.join(categories_filter) if categories_filter else None)
                    if 'directory' in sources:
                        top_sites = directory[:20]
                        site_lines = []
                        for d in top_sites:
                            site_lines.append(f"- {d['hostname']} (rating {d['rating']}, categories: {', '.join(d['categories'][:3])})")
                        context_parts.append(f"DIRECTORY HIGHLIGHTS ({len(directory)} total sites):\n" + '\n'.join(site_lines))
                    if 'trends' in sources:
                        freq = keyword_frequency(data_sites)
                        trend_lines = []
                        for cat_slug in (categories_filter if categories_filter else list(all_cats.keys())[:10]):
                            cat_freq = freq.get(cat_slug, {})
                            if cat_freq:
                                top_kw = sorted(cat_freq.items(), key=lambda x: x[1], reverse=True)[:5]
                                kw_str = ', '.join(f"{k}({v})" for k, v in top_kw)
                                trend_lines.append(f"- {cat_slug}: top keywords: {kw_str}")
                        if trend_lines:
                            context_parts.append("CATEGORY TRENDS:\n" + '\n'.join(trend_lines))

                # 2. Finance data
                if 'market' in sources and symbols:
                    from concurrent.futures import ThreadPoolExecutor
                    quotes_map = {}
                    with ThreadPoolExecutor(max_workers=8) as ex:
                        futures = {s: ex.submit(finance.get_quote, s) for s in symbols[:20]}
                        for s, f in futures.items():
                            q = f.result()
                            if q and not q.get('error'):
                                quotes_map[s] = q
                    if quotes_map:
                        market_lines = []
                        for sym, q in quotes_map.items():
                            market_lines.append(
                                f"- {q.get('name','?')} ({sym}): {q.get('price',0)} {q.get('currency','USD')}, "
                                f"change {q.get('change',0):+.2f} ({q.get('changePct',0):+.2f}%), "
                                f"vol {q.get('volume','?')}"
                            )
                        context_parts.append("MARKET WATCH:\n" + '\n'.join(market_lines))

                # 3. Comparisons data
                if 'comparisons' in sources:
                    user = self._get_session_user()
                    if user:
                        comps = user_mgmt.list_comparisons(user['id'])
                        if comps:
                            comp_lines = []
                            for c in comps[:5]:
                                hosts = c.get('pinned_hosts', [])
                                comp_lines.append(f"- {c.get('name','')}: tracking {', '.join(hosts[:3])}")
                            context_parts.append("SAVED COMPARISONS:\n" + '\n'.join(comp_lines))

                # 4. Custom notes
                if custom_notes:
                    context_parts.append(f"CUSTOM NOTES:\n{custom_notes}")

                if not context_parts:
                    self._json({'error': 'No data sources selected or no data available'}, 400)
                    return

                # Style instructions
                style_map = {
                    'brief': 'Write a very concise digest with 3-5 bullet points maximum. Keep it under 200 words.',
                    'standard': 'Write a well-structured 1-page digest with clear sections. Around 400-600 words.',
                    'detailed': 'Write a comprehensive detailed report with analysis and recommendations. 600-1000 words.',
                }
                tone_map = {
                    'professional': 'Use a professional, analytical tone suitable for business stakeholders.',
                    'casual': 'Use a casual, friendly tone that is easy to read and engaging.',
                    'executive': 'Use an executive summary style: direct, data-driven, focused on actionable insights.',
                }

                today_str = datetime.now(timezone.utc).strftime('%B %d, %Y')
                prompt = (
                    f"You are a professional newsletter writer for .condo, a web directory platform that tracks "
                    f"businesses, websites, and market data.\n\n"
                    f"Write a newsletter digest titled '.condo Dispatch' dated {today_str}.\n\n"
                    f"{style_map.get(style, style_map['standard'])}\n"
                    f"{tone_map.get(tone, tone_map['professional'])}\n\n"
                    f"Format the output as clean HTML with inline styles for email compatibility. "
                    f"Use a centered layout with max-width 600px. Use these brand colors: "
                    f"primary #171717, accent #6d28d9, text #333, muted #888.\n"
                    f"Include a header with '.condo Dispatch' branding and the date.\n"
                    f"Add section dividers between content blocks.\n"
                    f"End with a brief footer: '.condo - The Internet\\'s Business Directory'.\n\n"
                    f"Here is the data to include in the digest:\n\n"
                    + '\n\n'.join(context_parts)
                )

                try:
                    req_data = json.dumps({
                        'model': GROQ_MODEL,
                        'messages': [
                            {'role': 'system', 'content': 'You are a professional newsletter writer for .condo, a web directory platform. Output well-structured HTML with inline styles.'},
                            {'role': 'user', 'content': prompt},
                        ],
                        'temperature': 0.5,
                        'max_tokens': 4000,
                    }).encode('utf-8', errors='replace')
                    api_req = urllib.request.Request(GROQ_API, data=req_data, headers={
                        'Content-Type': 'application/json',
                        'Authorization': f'Bearer {GROQ_KEY}',
                        'User-Agent': 'condo/1.0',
                    })
                    resp = urllib.request.urlopen(api_req, timeout=60)
                    result = json.loads(resp.read())
                    html_content = result['choices'][0]['message']['content'].strip()
                    # Strip markdown code fences if present
                    if html_content.startswith('```'):
                        html_content = html_content.split('\n', 1)[1] if '\n' in html_content else html_content[3:]
                    if html_content.endswith('```'):
                        html_content = html_content[:-3]
                    if html_content.startswith('html'):
                        html_content = html_content[4:]
                    html_content = html_content.strip()
                except Exception as e:
                    print(f'[DISPATCH] AI generation failed: {e}', flush=True)
                    self._json({'error': 'Digest generation failed. Please try again.'}, 500)
                    return

                # Generate plain text version by stripping tags
                import html as html_mod
                text_content = re.sub(r'<[^>]+>', '', html_content)
                text_content = html_mod.unescape(text_content)
                text_content = re.sub(r'\n{3,}', '\n\n', text_content).strip()

                response = {
                    'html': html_content,
                    'text': text_content,
                    'generated_at': datetime.now(timezone.utc).isoformat(),
                }
                _dispatch_cache[cache_key] = (now, response)
                self._json(response)
            except json.JSONDecodeError:
                self._json({'error': 'Invalid JSON'}, 400)
            except Exception as e:
                self._json({'error': str(e)}, 400)
        elif parsed.path == '/api/dossier/build':
            try:
                req = json.loads(body)
                query = req.get('query', '').strip()
                if not query:
                    self._json({'error': 'query required'}, 400); return
                cache_key_d = query.lower()
                now = time.time()
                if cache_key_d in _dossier_cache:
                    ts, cached = _dossier_cache[cache_key_d]
                    if now - ts < DOSSIER_TTL:
                        self._json(cached); return
                directory = compute_directory()
                site_data = None
                for d in directory:
                    if query.lower() in d['hostname'].lower() or query.lower() in (d.get('title','') or '').lower():
                        site_data = d; break
                if not site_data:
                    for d in directory:
                        if any(query.lower() in kw for kw in d.get('keywords', [])):
                            site_data = d; break
                finance_data = None; chart_data = None
                try:
                    fq = finance.get_quote(query.upper())
                    if fq and not fq.get('error'):
                        finance_data = fq
                    else:
                        fres = finance.search_ticker(query, max_results=3)
                        if fres:
                            for fr in fres:
                                if fr.get('type') == 'EQUITY':
                                    finance_data = finance.get_quote(fr['symbol']); break
                            if not finance_data and fres:
                                finance_data = finance.get_quote(fres[0]['symbol'])
                    if finance_data and not finance_data.get('error'):
                        chart_data = finance.get_chart(finance_data.get('symbol', query.upper()), '1mo', '1d')
                    else:
                        finance_data = None
                except Exception as fe:
                    print(f'[DOSSIER] Finance lookup failed: {fe}', flush=True)
                if not site_data and not finance_data:
                    self._json({'error': 'No matching site or ticker found', 'query': query}, 404); return
                competitors = []
                if site_data:
                    s_cats = set(site_data.get('categories', []))
                    s_kws = set(site_data.get('keywords', []))
                    for d in directory:
                        if d['hostname'] == site_data['hostname']: continue
                        d_cats = set(d.get('categories', []))
                        d_kws = set(d.get('keywords', []))
                        if not (s_cats & d_cats): continue
                        kw_u = len(s_kws | d_kws)
                        jacc = round(len(s_kws & d_kws) / kw_u * 100) if kw_u > 0 else 0
                        competitors.append({'hostname': d['hostname'], 'title': d.get('title',''), 'url': d.get('url',''),
                            'rating': d.get('rating',0), 'categories': d.get('categories',[]), 'keywords': d.get('keywords',[]),
                            'cat_scores': d.get('cat_scores',{}), 'similarity': jacc,
                            'shared_categories': sorted(s_cats & d_cats), 'shared_keywords': sorted(s_kws & d_kws),
                            'unique_keywords': sorted(d_kws - s_kws)})
                    competitors.sort(key=lambda x: x['similarity'], reverse=True)
                    competitors = competitors[:10]
                keyword_analysis = {}
                if site_data:
                    sdata = load_sites()
                    cats_db = sdata.get('categories', {})
                    for kw in site_data.get('keywords', []):
                        contrib = [cs for cs, cd in cats_db.items() if kw.lower() in [k.lower() for k in cd.get('keywords', [])]]
                        shared_n = sum(1 for c in competitors if kw in c.get('keywords', []))
                        keyword_analysis[kw] = {'categories': contrib, 'strength': len(contrib), 'shared_by': shared_n, 'unique': shared_n == 0}
                    for lang in ('ja', 'zh', 'fr', 'it', 'de'):
                        tr = site_data.get(f'keywords_{lang}', {})
                        for kw in site_data.get('keywords', []):
                            if kw in tr: keyword_analysis.setdefault(kw, {})[f'trans_{lang}'] = tr[kw]
                net_data = {'nodes': [], 'edges': []}
                if site_data:
                    nc = set(site_data.get('categories', []))
                    nk = set(site_data.get('keywords', []))
                    net_data['nodes'].append({'id': site_data['hostname'], 'title': site_data.get('title',''), 'rating': site_data.get('rating',0), 'primary': True})
                    cn = set()
                    for d in directory:
                        if d['hostname'] == site_data['hostname']: continue
                        dc = set(d.get('categories', [])); dk = set(d.get('keywords', []))
                        sc = nc & dc; sk = nk & dk
                        if sc or len(sk) >= 3:
                            cn.add(d['hostname'])
                            net_data['nodes'].append({'id': d['hostname'], 'title': d.get('title',''), 'rating': d.get('rating',0), 'primary': False})
                            net_data['edges'].append({'source': site_data['hostname'], 'target': d['hostname'], 'shared_categories': sorted(sc), 'shared_keywords': len(sk)})
                            if len(cn) >= 15: break
                ai_text = ''
                try:
                    parts = []
                    if site_data:
                        parts += [f"Website: {site_data.get('title','')} ({site_data['hostname']})", f"Rating: {site_data.get('rating',0)}/10",
                            f"Categories: {', '.join(site_data.get('categories', []))}", f"Keywords: {', '.join(site_data.get('keywords', [])[:20])}"]
                        if competitors: parts.append(f"Top competitors: {', '.join(c['hostname']+'('+str(c['similarity'])+'%)' for c in competitors[:5])}")
                    if finance_data:
                        parts += [f"Ticker: {finance_data.get('symbol','')} - {finance_data.get('name','')}",
                            f"Price: {finance_data.get('price',0)} {finance_data.get('currency','USD')}, Change: {finance_data.get('change',0):+.2f} ({finance_data.get('changePct',0):+.2f}%)",
                            f"Market Cap: {finance_data.get('marketCap','N/A')}, 52W: {finance_data.get('low52','?')}-{finance_data.get('high52','?')}"]
                    pr = ("You are a senior business analyst. Based on the following data, write a comprehensive SWOT-style analysis.\n"
                        "Structure with markdown headers: ## Strengths, ## Weaknesses, ## Opportunities, ## Threats, ## Market Positioning\n"
                        "Data:\n" + '\n'.join(parts) + "\n\nBe specific. 300-500 words. Use bullet points.")
                    rd = json.dumps({'model': GROQ_MODEL, 'messages': [{'role': 'user', 'content': pr}], 'temperature': 0.4, 'max_tokens': 2000}).encode('utf-8', errors='replace')
                    ar = urllib.request.Request(GROQ_API, data=rd, headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {GROQ_KEY}', 'User-Agent': 'condo/1.0'})
                    ai_text = json.loads(urllib.request.urlopen(ar, timeout=45).read())['choices'][0]['message']['content'].strip()
                except Exception as ae:
                    print(f'[DOSSIER] AI failed: {ae}', flush=True)
                    ai_text = 'AI analysis temporarily unavailable.'
                response = {'query': query, 'site': site_data, 'finance': finance_data, 'chart': chart_data,
                    'competitors': competitors, 'keywords': keyword_analysis, 'ai_analysis': ai_text,
                    'network': net_data, 'generated': datetime.now(timezone.utc).isoformat()}
                _dossier_cache[cache_key_d] = (now, response)
                self._json(response)
            except json.JSONDecodeError:
                self._json({'error': 'Invalid JSON'}, 400)
            except Exception as e:
                import traceback; traceback.print_exc()
                self._json({'error': str(e)}, 500)
        # -- Trading API (POST) ----------------------------
        elif parsed.path == '/api/trading/place-order':
            if trading is None:
                self._json({'error': 'Trading module not available'}, 500); return
            broker = trading.get_broker()
            if not broker or not broker.is_configured():
                self._json({'error': 'No broker configured'}, 400); return
            try:
                req = json.loads(body)
                symbol = req.get('symbol', '').upper()
                qty = req.get('qty', 0)
                side = req.get('side', '').lower()
                order_type = req.get('type', 'market').lower()
                limit_price = req.get('limit_price')
                if not symbol:
                    self._json({'error': 'symbol required'}, 400); return
                if not qty or int(qty) <= 0:
                    self._json({'error': 'qty must be positive'}, 400); return
                if side not in ('buy', 'sell'):
                    self._json({'error': 'side must be buy or sell'}, 400); return
                result = broker.place_order(symbol, int(qty), side, order_type=order_type, limit_price=limit_price)
                self._json(result)
            except json.JSONDecodeError:
                self._json({'error': 'Invalid JSON'}, 400)
            except Exception as e:
                self._json({'error': str(e)}, 500)
        elif parsed.path == '/api/trading/cancel-order':
            if trading is None:
                self._json({'error': 'Trading module not available'}, 500); return
            broker = trading.get_broker()
            if not broker or not broker.is_configured():
                self._json({'error': 'No broker configured'}, 400); return
            try:
                req = json.loads(body)
                order_id = req.get('order_id', '')
                if not order_id:
                    self._json({'error': 'order_id required'}, 400); return
                broker.cancel_order(order_id)
                self._json({'ok': True, 'cancelled': order_id})
            except json.JSONDecodeError:
                self._json({'error': 'Invalid JSON'}, 400)
            except Exception as e:
                self._json({'error': str(e)}, 500)
        elif parsed.path == '/api/trading/configure':
            try:
                req = json.loads(body)
                api_key = req.get('api_key', '').strip()
                secret_key = req.get('secret_key', '').strip()
                base_url = req.get('base_url', 'https://paper-api.alpaca.markets').strip()
                broker_name = req.get('broker', 'alpaca')
                if not api_key or not secret_key:
                    self._json({'error': 'API key and secret key are required'}, 400); return
                # Save to .env file
                env_path = Path(__file__).parent / '.env'
                env_lines = []
                if env_path.exists():
                    env_lines = env_path.read_text().splitlines()
                # Update or add keys
                key_map = {'ALPACA_API_KEY': api_key, 'ALPACA_SECRET_KEY': secret_key, 'ALPACA_BASE_URL': base_url}
                for k, v in key_map.items():
                    found = False
                    for i, line in enumerate(env_lines):
                        if line.startswith(k + '='):
                            env_lines[i] = f'{k}={v}'
                            found = True
                            break
                    if not found:
                        env_lines.append(f'{k}={v}')
                env_path.write_text('\n'.join(env_lines) + '\n')
                # Reload trading module
                if trading:
                    trading.ALPACA_KEY = api_key
                    trading.ALPACA_SECRET = secret_key
                    trading.ALPACA_BASE = base_url
                    b = trading.get_broker()
                    b.key = api_key
                    b.secret = secret_key
                    b.base = base_url
                    # Test connection
                    try:
                        acct = b.get_account()
                        self._json({'ok': True, 'account': {'equity': acct.get('equity'), 'buying_power': acct.get('buying_power')}})
                    except Exception as e:
                        self._json({'ok': False, 'error': f'Keys saved but connection failed: {e}'}, 400)
                else:
                    self._json({'ok': True, 'message': 'Keys saved. Restart server to activate.'})
            except json.JSONDecodeError:
                self._json({'error': 'Invalid JSON'}, 400)
            except Exception as e:
                self._json({'error': str(e)}, 500)
        elif parsed.path == '/api/watchdog/check-all':
            try:
                req = json.loads(body)
                sites_to_check = req.get('sites', [])
                results = []
                for site_info in sites_to_check:
                    url = site_info.get('url', '')
                    hostname = site_info.get('hostname', '')
                    prev_hash = site_info.get('hash', '')
                    if url and hostname:
                        r = _watchdog_check(url, hostname, prev_hash)
                        r['hostname'] = hostname
                        results.append(r)
                self._json({'ok': True, 'results': results})
            except Exception as e:
                self._json({'error': str(e)}, 400)
        else:
            self.send_error(404)

    def _json(self, data, code=200, extra_headers=None):
        body = json.dumps(data).encode('utf-8', errors='replace')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', len(body))
        origin = self.headers.get('Origin', '')
        # CORS: allow localhost, any RFC1918 LAN IP, plus any extra origins
        # listed in the CONDO_ALLOWED_ORIGINS env var (comma-separated).
        # Example: CONDO_ALLOWED_ORIGINS="https://example.com,https://app.example.com"
        _extra_origins = [o.strip() for o in os.environ.get('CONDO_ALLOWED_ORIGINS', '').split(',') if o.strip()]
        if origin and (
            origin.startswith('http://localhost:') or
            origin.startswith('http://127.0.0.1:') or
            re.match(r'^https?://192\.168\.\d+\.\d+(:\d+)?$', origin) or
            re.match(r'^https?://10\.\d+\.\d+\.\d+(:\d+)?$', origin) or
            re.match(r'^https?://172\.(1[6-9]|2\d|3[01])\.\d+\.\d+(:\d+)?$', origin) or
            origin in _extra_origins
        ):
            self.send_header('Access-Control-Allow-Origin', origin)
        else:
            self.send_header('Access-Control-Allow-Origin', 'http://localhost:8787')
        self.send_header('Access-Control-Allow-Credentials', 'true')
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _get_session_user(self):
        """Parse session cookie and return user dict or None."""
        cookie = self.headers.get('Cookie', '')
        token = None
        for part in cookie.split(';'):
            part = part.strip()
            if part.startswith('session='):
                token = part[8:]
                break
        if not token:
            return None
        return user_mgmt.get_session(token)

    def _require_admin(self):
        """Check admin auth. Returns user dict or sends 401/302 and returns None."""
        user = self._get_session_user()
        if not user or user['role'] != 'admin':
            return None
        return user

    def _check_feature(self, user, feature):
        """Check if a user has access to a feature. Returns True if allowed."""
        if not user:
            return False
        return user_mgmt.has_feature(user['id'], feature)

    def do_OPTIONS(self):
        self.send_response(204)
        origin = self.headers.get('Origin', 'http://localhost:8787')
        self.send_header('Access-Control-Allow-Origin', origin)
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.send_header('Access-Control-Allow-Credentials', 'true')
        self.end_headers()

    def _serve_html(self):
        html = HTML_PAGE.encode('utf-8', errors='replace')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', len(html))
        self.end_headers()
        self.wfile.write(html)

    def _serve_login_page(self, is_admin=False):
        if is_admin:
            html = ADMIN_LOGIN_PAGE.encode('utf-8', errors='replace')
        else:
            redirect_to = '/profile'
            banner = ''
            register_link = '<div style="text-align:center;margin-top:14px;font-size:13px;color:#7c7c7c;"><span id="login-no-account">Don\'t have an account?</span> <a href="/register" style="color:#171717;font-weight:600;" id="login-register-link">Register</a></div>'
            html = LOGIN_PAGE.replace('{{BANNER}}', banner).replace('{{REDIRECT}}', redirect_to).replace('{{REGISTER_LINK}}', register_link).encode('utf-8', errors='replace')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', len(html))
        self.end_headers()
        self.wfile.write(html)

    def _serve_register_page(self):
        html = REGISTER_PAGE.encode('utf-8', errors='replace')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', len(html))
        self.end_headers()
        self.wfile.write(html)

    def _serve_sphinx_docs(self, url_path):
        """Serve Sphinx-built HTML from docs/_build/html/{lang}/"""
        base_build = DOCS_DIR / '_build' / 'html'
        rel = url_path.replace('/docs', '', 1).strip('/')

        # /docs → redirect to /docs/en/
        if not rel:
            # Check cookie/localStorage preference via query param, default to en
            self.send_response(302)
            self.send_header('Location', '/docs/en/')
            self.end_headers()
            return

        # Determine if path starts with a language code
        parts = rel.split('/', 1)
        if parts[0] in ('en', 'ja', 'zh', 'fr', 'it', 'de', 'ko', 'es'):
            lang = parts[0]
            rest = parts[1] if len(parts) > 1 else ''
        else:
            # No language prefix -- serve from the flat build (backwards compat)
            lang = None
            rest = rel

        if lang:
            build_dir = base_build / lang
        else:
            build_dir = base_build

        if not rest:
            rest = 'index.html'
        elif '.' not in rest.split('/')[-1]:
            rest = rest + '.html'
        file_path = build_dir / rest
        if not file_path.exists() or not file_path.is_file():
            self.send_error(404)
            return
        # Determine content type
        ext = file_path.suffix.lower()
        ct = {'.html': 'text/html', '.css': 'text/css', '.js': 'application/javascript',
              '.png': 'image/png', '.svg': 'image/svg+xml', '.ico': 'image/x-icon',
              '.woff': 'font/woff', '.woff2': 'font/woff2', '.json': 'application/json',
              '.txt': 'text/plain', '.map': 'application/json'}.get(ext, 'application/octet-stream')
        body = file_path.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', ct)
        self.send_header('Content-Length', len(body))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        first = str(args[0]) if args else ''
        if '/docs/' in first:
            print(f'[DOCS] {first}', flush=True)

# -- HTML Page --------------------------------------------------

LOGIN_PAGE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>.condo</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:#f3f3f3;color:#525252;display:flex;flex-direction:column;align-items:center;min-height:100vh;padding-top:80px}
.login-box{width:400px;background:white;border-radius:10px;border:1px solid #ededed;overflow:hidden}
.login-header{padding:45px 40px 20px;text-align:center}
.login-header h1{font-family:'Noto Sans Mono',Consolas,monospace;font-size:32px;font-weight:800;letter-spacing:-0.04em;color:#171717}
.login-header small{font-size:13px;color:#7c7c7c;display:block;margin-top:6px}
.login-body{padding:10px 40px 45px}
.login-body label{display:block;font-size:13px;color:#525252;font-weight:500;margin-bottom:6px}
.login-body input{width:100%;padding:8px 12px;border:none;border-radius:8px;font-size:14px;margin-bottom:18px;background:#f3f3f3;color:#383838;transition:box-shadow .2s}
.login-body input:focus{outline:none;background:#eee;box-shadow:0 0 0 2px rgba(0,0,0,0.08)}
.login-btn{width:100%;padding:10px;background:#171717;color:white;border:none;border-radius:8px;cursor:pointer;font-size:14px;font-weight:500;transition:background .2s}
.login-btn:hover{background:#333}
.login-error{color:#ef4444;font-size:13px;font-weight:500;margin-top:12px;min-height:16px;text-align:center}
.login-footer{text-align:center;padding:14px;font-size:12px;color:#7c7c7c;border-top:1px solid #ededed}
</style>
</head>
<body>
<div class="login-box">
  {{BANNER}}
  <div class="login-header">
    <h1 id="login-logo">.condo</h1>
    <small id="login-tagline">The Internet Business Directory</small>
  </div>
  <div class="login-body">
    <form onsubmit="doLogin(event)">
      <label id="login-user-label">Username</label>
      <input type="text" id="login-user" autocomplete="username" autofocus>
      <label id="login-pass-label">Password</label>
      <input type="password" id="login-pass" autocomplete="current-password">
      <label style="display:flex;align-items:center;gap:6px;font-size:12px;color:#7c7c7c;margin-bottom:14px;cursor:pointer;">
        <input type="checkbox" id="login-remember" style="width:auto;margin:0;">
        <span id="login-remember-label">Remember me</span>
      </label>
      <button type="submit" class="login-btn" id="login-submit">Sign In</button>
      <div class="login-error" id="login-error"></div>
      {{REGISTER_LINK}}
    </form>
  </div>
  <div class="login-footer">
    <select id="login-lang-sel" onchange="setLoginLang(this.value)" style="background:#f3f3f3;border:none;border-radius:16px;color:#555;cursor:pointer;font-size:13px;padding:8px 12px;appearance:auto;font-weight:500;">
      <option value="en">EN</option>
      <option value="ja">JA</option>
      <option value="zh">ZH</option>
      <option value="fr">FR</option>
      <option value="it">IT</option>
      <option value="de">DE</option>
      <option value="ko">KO</option>
      <option value="es">ES</option>
    </select>
  </div>
</div>
<script>
function _gc(){var m=document.cookie.match(/(?:^|; )condo-lang=([^;]*)/);return m?m[1]:null;}
function _sc(l){document.cookie='condo-lang='+l+';path=/;max-age=31536000;SameSite=Lax';}
var _ck=_gc();var LANG=_ck||localStorage.getItem('condo-lang')||(navigator.language.startsWith('ja')?'ja':navigator.language.startsWith('zh')?'zh':navigator.language.startsWith('fr')?'fr':navigator.language.startsWith('it')?'it':navigator.language.startsWith('de')?'de':navigator.language.startsWith('ko')?'ko':navigator.language.startsWith('es')?'es':'en');if(_ck)localStorage.setItem('condo-lang',_ck);
var LOCALES=null;
fetch('/api/locales').then(function(r){return r.json();}).then(function(d){LOCALES=d;applyLoginLang();}).catch(function(){});
function lt(key){if(!LOCALES)return '';var l=LOCALES[LANG]||LOCALES['en']||{};var f=LOCALES['en']||{};return l[key]||f[key]||'';}
function applyLoginLang(){
  if(!LOCALES)return;
  document.getElementById('login-logo').textContent=lt('app_name');
  document.getElementById('login-tagline').textContent=lt('app_tagline');
  document.getElementById('login-user-label').textContent=lt('username');
  document.getElementById('login-pass-label').textContent=lt('password');
  document.getElementById('login-submit').textContent=lt('sign_in');
  var rm=document.getElementById('login-remember-label');if(rm)rm.textContent=lt('remember_me');
  var na=document.getElementById('login-no-account');if(na)na.textContent=lt('no_account');
  var rl=document.getElementById('login-register-link');if(rl)rl.textContent=lt('register');
  var ls=document.getElementById('login-lang-sel');if(ls)ls.value=LANG;
}
function setLoginLang(l){
  LANG=l;
  localStorage.setItem('condo-lang',LANG);
  _sc(LANG);
  applyLoginLang();
}

async function doLogin(e){
  e.preventDefault();
  var username=document.getElementById('login-user').value.trim();
  var password=document.getElementById('login-pass').value;
  var err=document.getElementById('login-error');
  err.textContent='';
  if(!username||!password){err.textContent=lt('login_err_req')||'Username and password required';return;}
  try{
    var remember=document.getElementById('login-remember').checked;
    var resp=await fetch('/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({username:username,password:password,remember:remember})});
    var data=await resp.json();
    if(data.ok){
      var params=new URLSearchParams(window.location.search);
      window.location.href=params.get('next')||'{{REDIRECT}}';
    } else {
      err.textContent=data.error||(lt('login_err_fail')||'Login failed');
    }
  }catch(e){err.textContent=lt('login_err_conn')||'Connection error';}
}
</script>
</body>
</html>'''

ADMIN_LOGIN_PAGE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>.condo - Admin</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:Inter,-apple-system,sans-serif;background:#0a0a0a;color:#eee;display:flex;align-items:center;justify-content:center;min-height:100vh}
.box{width:380px;padding:40px}
.logo{font-family:'Noto Sans Mono',Consolas,monospace;font-size:28px;font-weight:900;color:white;letter-spacing:-0.04em;text-align:center;margin-bottom:4px}
.badge{text-align:center;margin-bottom:32px}
.badge span{display:inline-block;padding:4px 12px;border-radius:6px;font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;background:#ef4444;color:white}
label{display:block;font-size:12px;color:#666;font-weight:600;margin-bottom:6px;text-transform:uppercase;letter-spacing:0.04em}
input{width:100%;padding:10px 14px;border:1.5px solid #222;border-radius:8px;font-size:14px;margin-bottom:16px;background:#111;color:white;outline:none}
input:focus{border-color:#ef4444}
input::placeholder{color:#444}
.btn{width:100%;padding:12px;background:#ef4444;color:white;border:none;border-radius:8px;cursor:pointer;font-size:14px;font-weight:700;transition:background .15s}
.btn:hover{background:#dc2626}
.error{color:#ef4444;font-size:13px;text-align:center;margin-top:8px;min-height:16px}
.footer{text-align:center;margin-top:20px;font-size:12px;color:#333}
.footer a{color:#555;text-decoration:none}
</style>
</head>
<body>
<div class="box">
  <div class="logo">.condo</div>
  <div class="badge"><span>Admin Portal</span></div>
  <form onsubmit="doAdminLogin(event)">
    <label>Username</label>
    <input type="text" id="admin-user" autocomplete="username" autofocus placeholder="admin username">
    <label>Password</label>
    <input type="password" id="admin-pass" autocomplete="current-password" placeholder="admin password">
    <button type="submit" class="btn">Access Admin Panel</button>
    <div class="error" id="admin-error"></div>
  </form>
  <div class="footer"><a href="/login">User login</a></div>
</div>
<script>
async function doAdminLogin(e){
  e.preventDefault();
  var u=document.getElementById('admin-user').value.trim();
  var p=document.getElementById('admin-pass').value;
  var err=document.getElementById('admin-error');
  err.textContent='';
  if(!u||!p){err.textContent='Username and password required';return;}
  try{
    var resp=await fetch('/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({username:u,password:p})});
    var data=await resp.json();
    if(data.ok){
      if(data.user.role!=='admin'){err.textContent='Admin access required';return;}
      window.location.href='/admin';
    }else{
      err.textContent=data.error||'Login failed';
    }
  }catch(e){err.textContent='Connection error';}
}
</script>
</body>
</html>'''

REGISTER_PAGE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>.condo - Create Account</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:Inter,-apple-system,sans-serif;background:#f3f3f3;color:#333;min-height:100vh;overflow-x:hidden}
.wizard{max-width:560px;margin:0 auto;padding:60px 24px;min-height:100vh;display:flex;flex-direction:column}
.logo{font-family:'Noto Sans Mono',Consolas,monospace;font-size:32px;font-weight:900;color:#171717;letter-spacing:-0.04em;text-align:center;margin-bottom:8px}
.step-dots{display:flex;justify-content:center;gap:8px;margin-bottom:36px}
.step-dot{width:8px;height:8px;border-radius:50%;background:#ddd;transition:background .3s}
.step-dot.active{background:#171717}
.step-dot.done{background:#aaa}
.step{display:none;animation:fadeIn .3s ease}
.step.active{display:block}
@keyframes fadeIn{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:translateY(0)}}
.step-title{font-size:24px;font-weight:700;color:#171717;margin-bottom:6px;letter-spacing:-0.02em}
.step-sub{font-size:14px;color:#888;margin-bottom:28px}
label{display:block;font-size:13px;color:#525252;font-weight:500;margin-bottom:6px}
input[type=text],input[type=password],input[type=email]{width:100%;padding:10px 14px;border:none;border-radius:8px;font-size:15px;margin-bottom:18px;background:white;color:#333;outline:none;transition:box-shadow .2s;border:1px solid #ededed}
input:focus{box-shadow:0 0 0 2px rgba(0,0,0,0.08);border-color:#ccc}
input::placeholder{color:#bbb}
.btn{width:100%;padding:12px;background:#171717;color:white;border:none;border-radius:10px;cursor:pointer;font-size:15px;font-weight:600;transition:transform .15s,background .15s}
.btn:hover{background:#333;transform:translateY(-1px)}
.btn:disabled{opacity:0.4;transform:none}
.btn-outline{background:white;color:#888;border:1.5px solid #ddd}
.btn-outline:hover{border-color:#999;color:#333}
.btn-row{display:flex;gap:10px;margin-top:8px}
.btn-row .btn{flex:1}
.error{color:#ef4444;font-size:13px;text-align:center;margin-top:8px;min-height:16px}
.pw-hint{font-size:11px;color:#aaa;margin-top:-14px;margin-bottom:16px}
.link{text-align:center;margin-top:20px;font-size:13px;color:#999}
.link a{color:#171717;text-decoration:none;font-weight:600}
.link a:hover{text-decoration:underline}

/* Category cards */
.cat-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(155px,1fr));gap:10px;margin-bottom:20px}
.cat-card{padding:16px 14px;border-radius:14px;cursor:pointer;transition:all .25s cubic-bezier(.34,1.56,.64,1);border:2px solid #ededed;background:white;text-align:center;user-select:none}
.cat-card:hover{border-color:#bbb;transform:scale(1.03)}
.cat-card.selected{transform:scale(1.05)}
.cat-card .cc-badge{font-family:'Noto Sans Mono',monospace;font-size:10px;font-weight:900;color:white;padding:3px 8px;border-radius:6px;display:inline-block;margin-bottom:8px}
.cat-card .cc-name{font-size:13px;font-weight:600;color:#555}
.cat-card.selected .cc-name{color:#171717}
.cat-count{font-size:12px;color:#999;text-align:center;margin-bottom:16px}

/* Frequency */
.freq-row{display:flex;gap:0;background:white;border-radius:10px;padding:3px;margin-bottom:24px;border:1px solid #ededed}
.freq-opt{flex:1;text-align:center;padding:10px;border-radius:8px;font-size:14px;font-weight:600;cursor:pointer;color:#999;transition:all .2s}
.freq-opt.active{background:#171717;color:white}
.freq-opt:hover:not(.active){color:#333}

/* Verification code */
.code-input{text-align:center;font-family:'Noto Sans Mono',monospace;font-size:36px;font-weight:900;letter-spacing:0.2em;padding:18px;background:white;border:2px solid #ededed;border-radius:12px;color:#171717;width:100%}
.code-input:focus{border-color:#171717}
.code-hint{text-align:center;font-size:12px;color:#aaa;margin-top:-10px;margin-bottom:18px}
</style>
</head>
<body>
<div class="wizard">
  <div class="logo">.condo</div>
  <div class="step-dots">
    <div class="step-dot active" id="dot-1"></div>
    <div class="step-dot" id="dot-2"></div>
    <div class="step-dot" id="dot-3"></div>
    <div class="step-dot" id="dot-4"></div>
  </div>

  <!-- Step 1: Account details -->
  <div class="step active" id="step-1">
    <div class="step-title" id="r-s1-title">Create your account</div>
    <div class="step-sub" id="r-s1-sub">Start by choosing a username and password</div>
    <label id="r-lbl-user">Username</label>
    <input type="text" id="reg-user" placeholder="your username" autocomplete="username" autofocus>
    <label id="r-lbl-email">Email</label>
    <input type="email" id="reg-email" placeholder="user@example.com">
    <label id="r-lbl-pass">Password</label>
    <input type="password" id="reg-pass" placeholder="at least 8 characters" autocomplete="new-password">
    <div class="pw-hint" id="r-pw-hint">Minimum 8 characters</div>
    <label id="r-lbl-pass2">Confirm Password</label>
    <input type="password" id="reg-pass2" autocomplete="new-password">
    <label id="r-lbl-invite">Invite Code <span style="font-weight:400;color:#bbb;" id="r-invite-opt">(optional)</span></label>
    <input type="text" id="reg-invite" placeholder="paste your invite code" autocomplete="off" style="font-family:'Noto Sans Mono',monospace;letter-spacing:1px;">
    <div class="error" id="step1-error"></div>
    <div class="error" id="step1-send-error"></div>
    <button class="btn" id="reg-submit-btn" onclick="doSendCode()">Continue</button>
    <div class="link"><span id="r-have-account">Already have an account?</span> <a href="/login" id="r-signin-link">Sign In</a></div>
  </div>

  <!-- Step 2: Verify code -->
  <div class="step" id="step-2">
    <div class="step-title" id="r-s2-title">Verify your email</div>
    <div class="step-sub" id="step2-sub">Enter the 6-digit code we sent</div>
    <input type="text" class="code-input" id="reg-code" placeholder="000000" maxlength="6">
    <div class="code-hint" id="r-code-hint">Check your email for the code</div>
    <div class="error" id="step2-error"></div>
    <button class="btn" id="r-verify-btn" onclick="doVerify()">Verify</button>
    <div class="link" style="margin-top:12px;"><span id="resend-link"></span></div>
  </div>

  <!-- Step 3: Choose interests -->
  <div class="step" id="step-3">
    <div class="step-title" id="r-s3-title">What interests you?</div>
    <div class="step-sub" id="r-s3-sub">Pick categories to get personalized recommendations</div>
    <input type="text" id="cat-search" placeholder="Search categories..." oninput="filterCats(this.value)" style="margin-bottom:14px;">
    <div class="cat-grid" id="reg-interests"></div>
    <div class="cat-count" id="reg-cat-count">0 selected</div>
    <button class="btn" id="r-s3-btn" onclick="goStep(4)">Continue</button>
  </div>

  <!-- Step 4: Email frequency -->
  <div class="step" id="step-4">
    <div class="step-title" id="r-s4-title">Stay updated</div>
    <div class="step-sub" id="r-s4-sub">How often should we send you new site recommendations?</div>
    <div class="freq-row" id="reg-freq"></div>
    <button class="btn" id="r-s4-btn" onclick="doFinish()">Finish Setup</button>
  </div>

  <!-- Step 5: All done -->
  <div class="step" id="step-5">
    <div class="step-title" id="r-s5-title">You're all set</div>
    <div class="step-sub" id="r-s5-sub">Your account is ready. Where would you like to go?</div>
    <a href="http://localhost:8090/yacysearch.html" class="btn" id="r-open-search" style="display:block;text-align:center;text-decoration:none;margin-bottom:10px;">Open Search</a>
    <a href="/terminal" class="btn" id="r-open-terminal" style="display:block;text-align:center;text-decoration:none;margin-bottom:10px;background:#0a0a0a;color:#ff8c00;">Open Terminal</a>
    <a href="/profile" class="btn btn-outline" id="r-view-profile" style="display:block;text-align:center;text-decoration:none;">View Profile</a>
  </div>
</div>
<script>
function _gc(){var m=document.cookie.match(/(?:^|; )condo-lang=([^;]*)/);return m?m[1]:null;}
function _sc(l){document.cookie='condo-lang='+l+';path=/;max-age=31536000;SameSite=Lax';}
var _ck=_gc();var LANG=_ck||localStorage.getItem('condo-lang')||(navigator.language.startsWith('ja')?'ja':navigator.language.startsWith('zh')?'zh':navigator.language.startsWith('fr')?'fr':navigator.language.startsWith('it')?'it':navigator.language.startsWith('de')?'de':navigator.language.startsWith('ko')?'ko':navigator.language.startsWith('es')?'es':'en');if(_ck)localStorage.setItem('condo-lang',_ck);
var _RL=null;
fetch('/api/locales').then(function(r){return r.json();}).then(function(d){_RL=d;_applyRegLang();}).catch(function(){});
function _rt(k){if(!_RL)return '';var l=_RL[LANG]||_RL['en']||{};var f=_RL['en']||{};return l[k]||f[k]||'';}
function _applyRegLang(){
  if(!_RL)return;
  var m={'r-s1-title':'reg_title','r-s1-sub':'reg_sub','r-lbl-user':'username','r-lbl-email':'reg_email',
    'r-lbl-pass':'password','r-pw-hint':'reg_pw_hint','r-lbl-pass2':'reg_confirm_pw','r-lbl-invite':'reg_invite',
    'r-invite-opt':'reg_invite_opt','reg-submit-btn':'reg_continue','r-have-account':'reg_have_account',
    'r-signin-link':'sign_in','r-s2-title':'reg_verify_title','r-code-hint':'reg_check_email',
    'r-verify-btn':'reg_verify_btn','r-s3-title':'reg_interests_title','r-s3-sub':'reg_interests_sub',
    'r-s3-btn':'reg_continue','r-s4-title':'reg_freq_title','r-s4-sub':'reg_freq_sub',
    'r-s4-btn':'reg_finish','r-s5-title':'reg_done_title','r-s5-sub':'reg_done_sub',
    'r-open-search':'reg_open_search','r-open-terminal':'reg_open_terminal','r-view-profile':'reg_view_profile'};
  for(var id in m){var el=document.getElementById(id);if(el){var v=_rt(m[id]);if(v)el.textContent=v;}}
  var cs=document.getElementById('cat-search');if(cs)cs.placeholder=_rt('reg_search_cats')||cs.placeholder;
}
var _regColors=[
  ['#ffe0e0','#dc2626'],['#dbeafe','#2563eb'],['#dcfce7','#16a34a'],
  ['#fef3c7','#d97706'],['#ede9fe','#7c3aed'],['#fce7f3','#db2777'],
  ['#ccfbf1','#0d9488'],['#fff7ed','#ea580c'],
];
var _selectedInterests=[];
var _selectedFreq='weekly';
var _currentStep=1;
var _regCats={};
function _regCatName(slug){
  if(!slug)return '';
  var cat=_regCats[slug];
  if(cat){
    var _s=cat['slug_'+LANG];if(_s)return _s;
  }
  return slug.replace(/_/g,' ').replace(/-/g,' ');
}

function goStep(n){
  _currentStep=n;
  document.querySelectorAll('.step').forEach(function(s){s.classList.remove('active');});
  document.getElementById('step-'+n).classList.add('active');
  for(var d=1;d<=4;d++){
    var dot=document.getElementById('dot-'+d);
    dot.className='step-dot'+(d===n?' active':d<n?' done':'');
  }
}

// Load categories
(async function(){
  try{
    var resp=await fetch('/api/categories');
    var cats=await resp.json();
    _regCats=cats;
    var el=document.getElementById('reg-interests');
    Object.keys(cats).forEach(function(slug,i){
      var col=_regColors[i%_regColors.length];
      var abbr=slug.replace(/-/g,'').replace(/_/g,'').substring(0,3);
      var card=document.createElement('div');
      card.className='cat-card';
      card.innerHTML='<div class="cc-badge" style="background:'+col[1]+';">.'+abbr+'</div><div class="cc-name">'+_regCatName(slug)+'</div>';
      card.onclick=function(){
        var idx=_selectedInterests.indexOf(slug);
        if(idx>=0){
          _selectedInterests.splice(idx,1);
          this.classList.remove('selected');
          this.style.background='white';this.style.borderColor='#ededed';
        }else{
          _selectedInterests.push(slug);
          this.classList.add('selected');
          this.style.background=col[0]+'22';this.style.borderColor=col[1];
        }
        document.getElementById('reg-cat-count').textContent=_selectedInterests.length+' '+(_rt('reg_selected')||'selected');
      };
      el.appendChild(card);
    });

    // Frequency pills
    var fel=document.getElementById('reg-freq');
    ['daily','weekly','monthly'].forEach(function(f){
      var opt=document.createElement('div');
      opt.className='freq-opt'+(f==='weekly'?' active':'');
      opt.textContent=f.charAt(0).toUpperCase()+f.slice(1);
      opt.onclick=function(){
        _selectedFreq=f;
        fel.querySelectorAll('.freq-opt').forEach(function(p){p.classList.remove('active');});
        this.classList.add('active');
      };
      fel.appendChild(opt);
    });
  }catch(e){}
})();

function filterCats(q){
  q=q.toLowerCase();
  document.querySelectorAll('.cat-card').forEach(function(c){
    var name=c.querySelector('.cc-name').textContent.toLowerCase();
    c.style.display=(!q||name.indexOf(q)>=0)?'':'none';
  });
}

var _resendTimer=null;
function startResendTimer(){
  var sec=30;
  var el=document.getElementById('resend-link');
  el.innerHTML='<span style="color:#bbb;">'+(_rt('reg_resend_in')||'Resend in')+' '+sec+'s</span>';
  clearInterval(_resendTimer);
  _resendTimer=setInterval(function(){
    sec--;
    if(sec<=0){
      clearInterval(_resendTimer);
      el.innerHTML='<a href="#" onclick="doSendCode();return false;" style="color:#171717;font-weight:600;text-decoration:none;">'+(_rt('reg_resend')||'Resend code')+'</a>';
    }else{
      el.innerHTML='<span style="color:#bbb;">'+(_rt('reg_resend_in')||'Resend in')+' '+sec+'s</span>';
    }
  },1000);
}

var _pendingInviteCode='';

async function doSendCode(){
  var u=document.getElementById('reg-user').value.trim();
  var em=document.getElementById('reg-email').value.trim();
  var p=document.getElementById('reg-pass').value;
  var p2=document.getElementById('reg-pass2').value;
  var invite=document.getElementById('reg-invite').value.trim();
  var err=document.getElementById('step1-error');
  var errSend=document.getElementById('step1-send-error');
  err.textContent='';errSend.textContent='';
  if(!u){err.textContent=_rt('reg_err_username')||'Username required';return;}
  if(!em){err.textContent=_rt('reg_err_email')||'Email required';return;}
  if(p.length<8){err.textContent=_rt('reg_err_pw_short')||'Password must be at least 8 characters';return;}
  if(p!==p2){err.textContent=_rt('reg_err_pw_match')||'Passwords do not match';return;}

  // Validate invite code if provided
  if(invite){
    try{
      var vr=await fetch('/api/invites/validate?code='+encodeURIComponent(invite));
      var vd=await vr.json();
      if(vd.error){err.textContent='Invalid or expired invite code';return;}
      _pendingInviteCode=invite;
    }catch(e){err.textContent='Could not validate invite code';return;}
  }else{
    _pendingInviteCode='';
  }

  var btn=document.getElementById('reg-submit-btn');
  btn.disabled=true;btn.textContent=_rt('reg_sending')||'Sending code...';
  try{
    var resp=await fetch('/api/auth/send-code',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',
      body:JSON.stringify({username:u,password:p,email:em,interests:[],email_freq:'weekly'})});
    var data=await resp.json();
    if(data.ok){
      goStep(2);
      document.getElementById('step2-sub').textContent='Enter the code we sent to '+em;
      document.getElementById('reg-code').focus();
      startResendTimer();
    }else{
      errSend.textContent=data.error||'Failed';
    }
  }catch(e){errSend.textContent='Connection error';}
  btn.disabled=false;btn.textContent=_rt('reg_continue')||'Continue';
}

async function doVerify(){
  var em=document.getElementById('reg-email').value.trim();
  var code=document.getElementById('reg-code').value.trim();
  var err=document.getElementById('step2-error');
  if(!code||code.length!==6){err.textContent=_rt('reg_err_code')||'Enter the 6-digit code';return;}
  try{
    var resp=await fetch('/api/auth/register',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',
      body:JSON.stringify({email:em,code:code})});
    var data=await resp.json();
    if(data.ok){
      // Redeem invite code if one was provided
      if(_pendingInviteCode){
        try{
          await fetch('/api/invites/redeem',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',
            body:JSON.stringify({code:_pendingInviteCode})});
        }catch(e){}
        _pendingInviteCode='';
      }
      goStep(3);
    }
    else{err.textContent=data.error||'Verification failed';}
  }catch(e){err.textContent='Connection error';}
}

async function doFinish(){
  try{
    await fetch('/api/profile',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',
      body:JSON.stringify({email:document.getElementById('reg-email').value.trim(),interests:_selectedInterests,email_freq:_selectedFreq})});
  }catch(e){}
  goStep(5);
}
</script>
</body>
</html>'''

RESULTS_PAGE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>.condo - Results</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:Inter,-apple-system,sans-serif;background:#fafafa;color:#333;min-height:100vh}
''' + navbar_css() + '''
.container{max-width:700px;margin:0 auto;padding:28px 20px;}
.count{font-size:12px;color:#999;margin-bottom:16px;}
.result{background:white;border-radius:10px;padding:16px 18px;margin-bottom:8px;display:flex;align-items:center;gap:14px;transition:transform .15s;cursor:pointer;border:1px solid #eee;}
.result:hover{transform:translateX(4px);border-color:#ddd;}
.r-badge{font-family:'Noto Sans Mono',monospace;font-size:10px;font-weight:900;color:white;padding:4px 10px;border-radius:8px;flex-shrink:0;}
.r-info{flex:1;min-width:0;}
.r-title{font-size:14px;font-weight:600;color:#171717;margin-bottom:2px;}
.r-host{font-size:12px;color:#999;}
.r-cats{display:flex;gap:4px;margin-top:4px;flex-wrap:wrap;}
.r-cat{font-size:10px;padding:2px 8px;border-radius:10px;background:#f3f3f3;color:#666;}
.r-kw{display:flex;gap:3px;flex-wrap:wrap;margin-top:4px;}
.r-kw span{font-size:9px;color:#aaa;}
</style>
</head>
<body>
''' + navbar_html('results', 'r-lang-sel', "document.cookie='condo-lang='+this.value+';path=/;max-age=31536000';localStorage.setItem('condo-lang',this.value)") + '''
<div class="container">
  <div class="count" id="r-count"></div>
  <div id="r-list"></div>
</div>
<script>
var _colors=[
  ['#ffe0e0','#dc2626'],['#dbeafe','#2563eb'],['#dcfce7','#16a34a'],
  ['#fef3c7','#d97706'],['#ede9fe','#7c3aed'],['#fce7f3','#db2777'],
  ['#ccfbf1','#0d9488'],['#fff7ed','#ea580c'],
];
var _srCats={};
function _catName(slug){
  if(!slug)return '';
  var cat=_srCats[slug];
  if(cat){
    var lang=document.cookie.match(/(?:^|; )condo-lang=([^;]*)/);
    var l=lang?lang[1]:'en';
    var _s=cat['slug_'+l];if(_s)return _s;
  }
  return slug.replace(/_/g,' ').replace(/-/g,' ');
}

(async function(){
  var params=new URLSearchParams(window.location.search);
  var hosts=(params.get('hosts')||'').split(',').filter(function(h){return h;});
  if(!hosts.length){document.getElementById('r-count').textContent='No sites specified';return;}

  var [resp,catResp]=await Promise.all([fetch('/api/directory'),fetch('/api/categories')]);
  try{_srCats=await catResp.json();}catch(e){}
  var all=await resp.json();
  var matches=all.filter(function(d){return hosts.indexOf(d.hostname)>=0;});

  document.getElementById('r-count').textContent=matches.length+' matching sites in .condo';
  var el=document.getElementById('r-list');

  matches.forEach(function(d,i){
    var col=_colors[i%_colors.length];
    var abbr=(d.hostname||'').replace(/\\./g,'').substring(0,3);
    var div=document.createElement('div');
    div.className='result';
    div.onclick=function(){window.open(d.url,'_blank');};

    var cats=d.categories.map(function(c){return '<span class="r-cat">'+_catName(c)+'</span>';}).join('');
    var kws=d.keywords.slice(0,8).map(function(k){return '<span>'+k+'</span>';}).join(' ');

    div.innerHTML='<span class="r-badge" style="background:'+col[1]+';">.'+abbr+'</span>'+
      '<div class="r-info"><div class="r-title">'+d.title+'</div>'+
      '<div class="r-host">'+d.hostname+'</div>'+
      (cats?'<div class="r-cats">'+cats+'</div>':'')+
      (kws?'<div class="r-kw">'+kws+'</div>':'')+
      '</div>'+
      '<div style="font-size:12px;font-weight:700;color:'+(d.rating>5?'#16a34a':'#999')+';">'+d.rating+'</div>';
    el.appendChild(div);
  });
})();
</script>
</body>
</html>'''

HEATMAP_PAGE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>.condo terrain</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Noto+Sans+Mono:wght@700;900&display=swap');
*{margin:0;padding:0;box-sizing:border-box}
html,body{width:100%;height:100%;overflow:hidden;font-family:Inter,sans-serif;background:#0a0e27;color:#e0e0e0;}
canvas#hm-canvas{display:block;position:absolute;top:0;left:0;width:100%;height:100%;cursor:grab;}
''' + navbar_css() + '''

.hm-sort-btn{background:rgba(255,255,255,0.08);border:1px solid rgba(255,255,255,0.12);color:#94a3b8;padding:5px 12px;border-radius:8px;font-size:10px;font-weight:600;cursor:pointer;transition:all .2s;}
.hm-sort-btn:hover{background:rgba(255,255,255,0.15);color:#e2e8f0;}
.hm-sort-btn.active{background:linear-gradient(135deg,#e040a0,#ff6b35);color:#fff;border-color:transparent;box-shadow:0 2px 8px rgba(224,64,160,0.3);}

#hm-tooltip{position:fixed;z-index:60;pointer-events:none;display:none;background:rgba(255,255,255,0.95);backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);border:1px solid rgba(0,0,0,0.08);border-radius:12px;padding:14px 18px;font-size:12px;color:#334155;max-width:260px;box-shadow:0 8px 32px rgba(0,0,0,0.12);}
#hm-tooltip .tt-cat{font-size:14px;font-weight:700;color:#0f172a;margin-bottom:6px;}
#hm-tooltip .tt-color{width:10px;height:10px;border-radius:50%;display:inline-block;margin-right:6px;vertical-align:middle;}
#hm-tooltip .tt-row{display:flex;justify-content:space-between;gap:16px;margin-top:3px;color:#64748b;font-size:11px;}
#hm-tooltip .tt-row b{color:#0f172a;font-weight:600;}
#hm-tooltip .tt-sites-list{margin-top:8px;padding-top:8px;border-top:1px solid rgba(0,0,0,0.06);font-size:10px;color:#64748b;line-height:1.6;}
#hm-tooltip .tt-sites-list b{color:#334155;font-weight:500;}

#hm-cat-panel{position:fixed;top:50%;right:20px;transform:translateY(-50%);z-index:70;display:none;width:320px;background:rgba(255,255,255,0.92);backdrop-filter:blur(16px);-webkit-backdrop-filter:blur(16px);border:1px solid rgba(0,0,0,0.06);border-radius:16px;padding:0;color:#334155;box-shadow:0 12px 48px rgba(0,0,0,0.15);overflow:hidden;}
#hm-cat-panel .cp-header{padding:18px 20px 12px;border-bottom:1px solid rgba(0,0,0,0.06);}
#hm-cat-panel .cp-close{position:absolute;top:12px;right:14px;background:none;border:none;color:#94a3b8;font-size:20px;cursor:pointer;padding:4px 8px;border-radius:6px;transition:all .15s;}
#hm-cat-panel .cp-close:hover{color:#e040a0;background:rgba(224,64,160,0.08);}
#hm-cat-panel .cp-title{font-size:16px;font-weight:700;color:#0f172a;margin-bottom:2px;padding-right:30px;display:flex;align-items:center;gap:8px;}
#hm-cat-panel .cp-title .cp-dot{width:12px;height:12px;border-radius:50%;flex-shrink:0;}
#hm-cat-panel .cp-stats{font-size:11px;color:#64748b;display:flex;gap:16px;margin-top:4px;}
#hm-cat-panel .cp-stats b{color:#0f172a;font-weight:600;}
#hm-cat-panel .cp-body{padding:12px 20px 18px;max-height:360px;overflow-y:auto;}
#hm-cat-panel .cp-site{display:flex;align-items:center;gap:10px;padding:8px 0;border-bottom:1px solid rgba(0,0,0,0.04);}
#hm-cat-panel .cp-site:last-child{border-bottom:none;}
#hm-cat-panel .cp-site-title{font-size:12px;font-weight:600;color:#0f172a;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
#hm-cat-panel .cp-site-rating{font-size:11px;font-weight:700;padding:2px 8px;border-radius:6px;flex-shrink:0;}
#hm-cat-panel .cp-site-links{display:flex;gap:4px;flex-shrink:0;}
#hm-cat-panel .cp-site-links a{font-size:9px;font-weight:600;color:#64748b;text-decoration:none;padding:3px 8px;border:1px solid rgba(0,0,0,0.08);border-radius:5px;transition:all .15s;}
#hm-cat-panel .cp-site-links a:hover{color:#e040a0;border-color:#e040a0;}

#hm-stats-panel{position:fixed;bottom:20px;left:20px;z-index:50;background:rgba(255,255,255,0.88);backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);border:1px solid rgba(0,0,0,0.06);border-radius:12px;padding:12px 18px;font-size:11px;color:#64748b;box-shadow:0 4px 16px rgba(0,0,0,0.08);}
#hm-stats-panel b{color:#0f172a;font-weight:600;}
#hm-stats-panel .stats-row{display:flex;gap:20px;align-items:center;}
#hm-stats-panel .stats-label{font-size:9px;text-transform:uppercase;letter-spacing:0.05em;color:#94a3b8;font-weight:600;}

#hm-legend{position:fixed;bottom:20px;left:50%;transform:translateX(-50%);z-index:50;display:flex;align-items:center;gap:10px;background:rgba(255,255,255,0.88);backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);padding:10px 20px;border-radius:12px;font-size:10px;color:#64748b;border:1px solid rgba(0,0,0,0.06);box-shadow:0 4px 16px rgba(0,0,0,0.08);}
#hm-legend .legend-swatches{display:flex;gap:12px;align-items:center;}
#hm-legend .legend-swatch{display:flex;align-items:center;gap:4px;font-size:9px;font-weight:500;color:#475569;}
#hm-legend .legend-dot{width:8px;height:8px;border-radius:50%;}

#hm-help{position:fixed;bottom:20px;right:20px;z-index:50;background:rgba(255,255,255,0.88);backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);border:1px solid rgba(0,0,0,0.06);border-radius:12px;padding:10px 16px;font-size:10px;color:#94a3b8;box-shadow:0 4px 16px rgba(0,0,0,0.08);}
#hm-help span{color:#64748b;font-weight:500;}
</style>
</head>
<body>

''' + navbar_html('heatmap', 'hm-lang-sel', 'hmSetLang(this.value)',
    extra_right='<button class="hm-sort-btn active" onclick="hmSetMode(&apos;sites&apos;)" id="sort-sites">By Sites</button>'
    '<button class="hm-sort-btn" onclick="hmSetMode(&apos;rating&apos;)" id="sort-rating">By Rating</button>'
    '<button class="hm-sort-btn" onclick="hmSetMode(&apos;keywords&apos;)" id="sort-keywords">By Keywords</button>') + '''

<canvas id="hm-canvas"></canvas>

<div id="hm-tooltip">
  <div class="tt-cat"></div>
  <div class="tt-row"><span>Sites</span><b class="tt-sites"></b></div>
  <div class="tt-row"><span>Avg Rating</span><b class="tt-rating"></b></div>
  <div class="tt-row"><span>Keywords</span><b class="tt-kw"></b></div>
  <div class="tt-sites-list"></div>
</div>

<div id="hm-cat-panel">
  <div class="cp-header">
    <button class="cp-close" onclick="hmClosePanel()">&times;</button>
    <div class="cp-title"><span class="cp-dot"></span><span class="cp-name"></span></div>
    <div class="cp-stats">
      <span><b class="cp-count"></b> sites</span>
      <span>Avg <b class="cp-rating"></b></span>
      <span><b class="cp-kw"></b> keywords</span>
    </div>
  </div>
  <div class="cp-body"></div>
</div>

<div id="hm-legend">
  <span style="font-weight:600;color:#334155;">Peaks</span>
  <div class="legend-swatches" id="hm-legend-swatches"></div>
</div>

<div id="hm-stats-panel">
  <div class="stats-label">Terrain Overview</div>
  <div class="stats-row">
    <span><b id="st-cats">0</b> peaks</span>
    <span><b id="st-sites">0</b> sites</span>
  </div>
</div>

<div id="hm-help">
  <span>Drag</span> rotate &middot; <span>Scroll</span> zoom &middot; <span>Click</span> peak to explore &middot; <span>0</span> reset
</div>

<script>
// ===== i18n =====
function _gc(){var m=document.cookie.match(/(?:^|; )condo-lang=([^;]*)/);return m?m[1]:null;}
function _sc(l){document.cookie='condo-lang='+l+';path=/;max-age=31536000;SameSite=Lax';}
var _hmCk=_gc();
var _hmLang=_hmCk||localStorage.getItem('condo-lang')||(navigator.language.startsWith('ja')?'ja':navigator.language.startsWith('zh')?'zh':navigator.language.startsWith('fr')?'fr':navigator.language.startsWith('it')?'it':navigator.language.startsWith('de')?'de':'en');
if(_hmCk)localStorage.setItem('condo-lang',_hmCk);
(function(){var s=document.getElementById('hm-lang-sel');if(s)s.value=_hmLang;})();

function hmSetLang(l){_hmLang=l;localStorage.setItem('condo-lang',l);_sc(l);document.getElementById('hm-lang-sel').value=l;hmRebuild();}

var _hmCatsData={};
function _catName(slug){
  if(!slug)return '';
  var cat=_hmCatsData[slug];
  if(cat){var s=cat['slug_'+_hmLang];if(s)return s;}
  return slug.replace(/_/g,' ').replace(/-/g,' ');
}
function esc(s){if(!s)return '';var d=document.createElement('div');d.textContent=s;return d.innerHTML;}

// ===== State =====
var _hmDir=[];
var _hmMode='sites';
var _buckets=[];
var _peaks=[];

var _canvas,_ctx;
var _W=0,_H=0;
var _time=0;
var _animId=0;

// Camera: rotation angles + zoom
var _rotY=-0.6;   // horizontal rotation (radians)
var _rotX=0.55;   // vertical tilt (radians)
var _zoom=1.0;
var _dragging=false,_dragStartX=0,_dragStartY=0,_rotStartY=0,_rotStartX=0;
var _hoveredPeak=null;
var _selectedPeak=null;

// Terrain grid
var GRID=80;
var _heightMap=null;
var _colorMap=null;
var _peakMap=null;

// ===== Peak color palette (vibrant gradients) =====
var PEAK_COLORS=[
  {base:[224,64,160],  top:[255,150,210]},  // magenta/pink
  {base:[255,107,53],  top:[255,200,120]},   // orange
  {base:[220,38,38],   top:[255,130,130]},    // red
  {base:[59,130,246],  top:[147,197,253]},    // blue
  {base:[168,85,247],  top:[216,180,254]},    // purple
  {base:[14,165,233],  top:[125,211,252]},    // sky blue
  {base:[245,158,11],  top:[253,224,71]},     // amber
  {base:[16,185,129],  top:[110,231,183]},    // emerald
  {base:[244,63,94],   top:[253,164,175]},    // rose
  {base:[99,102,241],  top:[165,180,252]},    // indigo
  {base:[236,72,153],  top:[249,168,212]},    // pink
  {base:[234,179,8],   top:[254,240,138]},    // yellow
  {base:[6,182,212],   top:[103,232,249]},    // cyan
  {base:[139,92,246],  top:[196,181,253]},    // violet
  {base:[249,115,22],  top:[253,186,116]},    // orange deep
  {base:[34,197,94],   top:[134,239,172]}     // green
];

// ===== Build category buckets =====
function hmBuildBuckets(){
  var catMap={};
  _hmDir.forEach(function(site){
    (site.categories||[]).forEach(function(cat){
      if(!catMap[cat])catMap[cat]={slug:cat,sites:[],totalRating:0,allKw:{}};
      catMap[cat].sites.push(site);
      catMap[cat].totalRating+=(site.rating||0);
      (site.keywords||[]).forEach(function(kw){catMap[cat].allKw[kw]=(catMap[cat].allKw[kw]||0)+1;});
    });
  });
  _buckets=Object.values(catMap).map(function(b){
    var kwSorted=Object.entries(b.allKw).sort(function(a,c){return c[1]-a[1];});
    return{
      slug:b.slug,
      count:b.sites.length,
      avgRating:b.sites.length?Math.round((b.totalRating/b.sites.length)*10)/10:0,
      topKw:kwSorted.slice(0,5).map(function(e){return e[0];}),
      kwDensity:kwSorted.length,
      sites:b.sites.sort(function(a,c){return(c.rating||0)-(a.rating||0);})
    };
  });
  // Sort by heat value descending
  _buckets.sort(function(a,b){return heatValue(b)-heatValue(a);});
}

function heatValue(b){
  if(_hmMode==='sites')return b.count*3+b.avgRating*2+b.kwDensity;
  if(_hmMode==='rating')return b.avgRating*5+b.count+b.kwDensity;
  return b.kwDensity*3+b.count+b.avgRating*2;
}

// ===== Generate terrain heightmap from category data =====
function hmBuildTerrain(){
  var n=_buckets.length;
  if(n===0)return;

  _heightMap=new Float32Array((GRID+1)*(GRID+1));
  _colorMap=new Array((GRID+1)*(GRID+1));
  _peakMap=new Int32Array((GRID+1)*(GRID+1));
  for(var i=0;i<_peakMap.length;i++)_peakMap[i]=-1;

  // Calculate max heat for normalization
  var maxHeat=1;
  _buckets.forEach(function(b){var h=heatValue(b);if(h>maxHeat)maxHeat=h;});

  // Distribute peaks across the grid
  _peaks=[];
  var cols=Math.ceil(Math.sqrt(n*1.5));
  var rows=Math.ceil(n/cols);
  var margin=6;
  var cellW=(GRID-margin*2)/Math.max(cols,1);
  var cellH=(GRID-margin*2)/Math.max(rows,1);

  for(var i=0;i<n;i++){
    var col=i%cols;
    var row=Math.floor(i/cols);
    var cx=margin+cellW*(col+0.5)+(Math.sin(i*2.7)*cellW*0.15);
    var cy=margin+cellH*(row+0.5)+(Math.cos(i*3.1)*cellH*0.15);
    var heat=heatValue(_buckets[i])/maxHeat;
    var height=0.15+heat*0.85;
    var colorIdx=i%PEAK_COLORS.length;
    var spread=Math.max(2.5,Math.min(cellW,cellH)*0.35+height*1.5);

    _peaks.push({
      idx:i,
      gx:cx,
      gy:cy,
      height:height,
      spread:spread,
      colorIdx:colorIdx,
      bucket:_buckets[i],
      screenX:0,screenY:0,
      labelScreenX:0,labelScreenY:0
    });
  }

  // Stamp each peak as a Gaussian onto the heightmap
  for(var gy=0;gy<=GRID;gy++){
    for(var gx=0;gx<=GRID;gx++){
      var idx=gy*(GRID+1)+gx;
      var maxH=0;
      var bestPeak=-1;
      var bestWeight=0;
      for(var pi=0;pi<_peaks.length;pi++){
        var p=_peaks[pi];
        var dx=gx-p.gx;
        var dy=gy-p.gy;
        var d2=dx*dx+dy*dy;
        var sigma=p.spread;
        var w=Math.exp(-d2/(2*sigma*sigma));
        var h=p.height*w;
        if(h>maxH){maxH=h;bestPeak=pi;bestWeight=w;}
      }
      _heightMap[idx]=maxH;
      _peakMap[idx]=bestPeak;

      // Color: interpolate base->top based on height
      if(bestPeak>=0){
        var pc=PEAK_COLORS[_peaks[bestPeak].colorIdx];
        var t=Math.min(1,maxH/(_peaks[bestPeak].height*0.8));
        _colorMap[idx]=[
          Math.round(pc.base[0]+(pc.top[0]-pc.base[0])*t),
          Math.round(pc.base[1]+(pc.top[1]-pc.base[1])*t),
          Math.round(pc.base[2]+(pc.top[2]-pc.base[2])*t)
        ];
      }else{
        _colorMap[idx]=[14,18,45];
      }
    }
  }

  // Add subtle noise for natural look
  for(var gy=0;gy<=GRID;gy++){
    for(var gx=0;gx<=GRID;gx++){
      var idx=gy*(GRID+1)+gx;
      var noise=(Math.sin(gx*0.8+gy*1.2)*0.5+Math.sin(gx*1.5-gy*0.7)*0.3+Math.sin((gx+gy)*0.4)*0.2)*0.015;
      _heightMap[idx]=Math.max(0,_heightMap[idx]+noise);
    }
  }
}

// ===== 3D Projection =====
function project3D(gx,gy,h){
  // Normalize grid coords to [-1,1]
  var x=(gx/GRID-0.5)*2;
  var z=(gy/GRID-0.5)*2;
  var y=-h*1.2;

  // Rotate around Y axis (horizontal drag)
  var cosY=Math.cos(_rotY),sinY=Math.sin(_rotY);
  var rx=x*cosY-z*sinY;
  var rz=x*sinY+z*cosY;

  // Rotate around X axis (vertical tilt)
  var cosX=Math.cos(_rotX),sinX=Math.sin(_rotX);
  var ry=y*cosX-rz*sinX;
  var rz2=y*sinX+rz*cosX;

  // Perspective projection
  var fov=2.8;
  var dist=fov-rz2;
  if(dist<0.1)dist=0.1;
  var scale=(_W<_H?_W:_H)*0.38*_zoom;
  var sx=_W/2+rx*scale/dist;
  var sy=_H/2+ry*scale/dist;

  return{x:sx,y:sy,z:rz2};
}

// ===== Find peak under mouse =====
function hmFindPeak(mx,my){
  var best=null,bestD=Infinity;
  for(var i=0;i<_peaks.length;i++){
    var p=_peaks[i];
    var dx=p.screenX-mx;
    var dy=p.screenY-my;
    var d=Math.sqrt(dx*dx+dy*dy);
    var hitRadius=20+p.height*30;
    if(d<hitRadius && d<bestD){bestD=d;best=p;}
  }
  return best;
}

// ===== Tooltip =====
function hmShowTooltip(peak,mx,my){
  var b=peak.bucket;
  var tt=document.getElementById('hm-tooltip');
  var pc=PEAK_COLORS[peak.colorIdx];
  var col='rgb('+pc.base[0]+','+pc.base[1]+','+pc.base[2]+')';
  tt.querySelector('.tt-cat').innerHTML='<span class="tt-color" style="background:'+col+'"></span>'+esc(_catName(b.slug));
  tt.querySelector('.tt-sites').textContent=b.count;
  tt.querySelector('.tt-rating').textContent=b.avgRating;
  tt.querySelector('.tt-kw').textContent=b.kwDensity;

  // Top sites list
  var topSites=b.sites.slice(0,4);
  var listHtml='';
  if(topSites.length>0){
    listHtml='<div style="font-weight:600;color:#334155;margin-bottom:3px;">Top sites:</div>';
    topSites.forEach(function(s){
      var r=s.rating||0;
      listHtml+='<div><b>'+esc(s.title||s.hostname)+'</b> <span style="color:'+( r>6?'#16a34a':r>3?'#ca8a04':'#dc2626')+'">'+r+'/10</span></div>';
    });
  }
  tt.querySelector('.tt-sites-list').innerHTML=listHtml;

  tt.style.display='block';
  var tx=mx+20;
  var ty=my+20;
  if(tx+260>_W)tx=mx-270;
  if(ty+180>_H)ty=my-190;
  tt.style.left=tx+'px';
  tt.style.top=ty+'px';
}

function hmHideTooltip(){
  document.getElementById('hm-tooltip').style.display='none';
}

// ===== Category panel =====
function hmShowPanel(peak){
  _selectedPeak=peak;
  var b=peak.bucket;
  var panel=document.getElementById('hm-cat-panel');
  var pc=PEAK_COLORS[peak.colorIdx];
  var col='rgb('+pc.base[0]+','+pc.base[1]+','+pc.base[2]+')';

  panel.querySelector('.cp-dot').style.background=col;
  panel.querySelector('.cp-name').textContent=_catName(b.slug);
  panel.querySelector('.cp-count').textContent=b.count;
  panel.querySelector('.cp-rating').textContent=b.avgRating;
  panel.querySelector('.cp-kw').textContent=b.kwDensity;

  var body=panel.querySelector('.cp-body');
  var html='';
  b.sites.forEach(function(s){
    var r=s.rating||0;
    var rBg=r>6?'#dcfce7':r>3?'#fef9c3':'#fee2e2';
    var rCol=r>6?'#166534':r>3?'#854d0e':'#991b1b';
    var host=encodeURIComponent(s.hostname);
    html+='<div class="cp-site">';
    html+='<div class="cp-site-title" title="'+esc(s.hostname)+'">'+esc(s.title||s.hostname)+'</div>';
    html+='<span class="cp-site-rating" style="background:'+rBg+';color:'+rCol+'">'+r+'</span>';
    html+='<div class="cp-site-links">';
    html+='<a href="/terminal?host='+host+'" target="_blank">Term</a>';
    html+='<a href="/xray?host='+host+'" target="_blank">X-Ray</a>';
    html+='<a href="'+esc(s.url)+'" target="_blank" rel="noopener">Visit</a>';
    html+='</div></div>';
  });
  body.innerHTML=html;
  panel.style.display='block';
}

function hmClosePanel(){
  _selectedPeak=null;
  document.getElementById('hm-cat-panel').style.display='none';
}

// ===== Render frame =====
function hmRenderFrame(ts){
  _animId=requestAnimationFrame(hmRenderFrame);
  _time=ts||0;
  if(!_ctx||!_heightMap)return;

  var dpr=window.devicePixelRatio||1;
  _ctx.setTransform(1,0,0,1,0,0);
  _ctx.clearRect(0,0,_canvas.width,_canvas.height);
  _ctx.scale(dpr,dpr);

  // Background gradient
  var bgGrad=_ctx.createRadialGradient(_W/2,_H*0.4,0,_W/2,_H*0.4,_W*0.8);
  bgGrad.addColorStop(0,'#111640');
  bgGrad.addColorStop(0.5,'#0c1030');
  bgGrad.addColorStop(1,'#070a1e');
  _ctx.fillStyle=bgGrad;
  _ctx.fillRect(0,0,_W,_H);

  // Subtle grid floor glow
  var floorAlpha=0.03+0.01*Math.sin(_time*0.0005);
  _ctx.strokeStyle='rgba(100,140,255,'+floorAlpha+')';
  _ctx.lineWidth=0.5;
  for(var g=0;g<=GRID;g+=4){
    var p1=project3D(g,0,0);
    var p2=project3D(g,GRID,0);
    _ctx.beginPath();_ctx.moveTo(p1.x,p1.y);_ctx.lineTo(p2.x,p2.y);_ctx.stroke();
    p1=project3D(0,g,0);
    p2=project3D(GRID,g,0);
    _ctx.beginPath();_ctx.moveTo(p1.x,p1.y);_ctx.lineTo(p2.x,p2.y);_ctx.stroke();
  }

  // Collect all quads with z-depth for painter algorithm
  var quads=[];
  for(var gy=0;gy<GRID;gy++){
    for(var gx=0;gx<GRID;gx++){
      var i00=gy*(GRID+1)+gx;
      var i10=gy*(GRID+1)+gx+1;
      var i01=(gy+1)*(GRID+1)+gx;
      var i11=(gy+1)*(GRID+1)+gx+1;

      var h00=_heightMap[i00];
      var h10=_heightMap[i10];
      var h01=_heightMap[i01];
      var h11=_heightMap[i11];

      var p00=project3D(gx,gy,h00);
      var p10=project3D(gx+1,gy,h10);
      var p01=project3D(gx,gy+1,h01);
      var p11=project3D(gx+1,gy+1,h11);

      var avgZ=(p00.z+p10.z+p01.z+p11.z)*0.25;
      var avgH=(h00+h10+h01+h11)*0.25;

      // Use color of highest corner
      var maxI=i00;
      var maxHC=h00;
      if(h10>maxHC){maxHC=h10;maxI=i10;}
      if(h01>maxHC){maxHC=h01;maxI=i01;}
      if(h11>maxHC){maxHC=h11;maxI=i11;}
      var c=_colorMap[maxI];
      var peakIdx=_peakMap[maxI];

      // Lighting: simple directional
      var nx=(h00-h10+h01-h11)*0.5;
      var ny=(h00+h10-h01-h11)*0.5;
      var nz=0.15;
      var nl=Math.sqrt(nx*nx+ny*ny+nz*nz)||1;
      nx/=nl;ny/=nl;nz/=nl;
      var lightDot=nx*0.3+ny*0.5+nz*0.8;
      lightDot=Math.max(0.25,Math.min(1.0,lightDot*0.6+0.55));

      // Highlight hovered peak
      var highlight=0;
      if(_hoveredPeak!==null && peakIdx===_hoveredPeak.idx)highlight=0.15;
      if(_selectedPeak!==null && peakIdx===_selectedPeak.idx)highlight=0.2;

      quads.push({
        p00:p00,p10:p10,p01:p01,p11:p11,
        z:avgZ,
        r:Math.min(255,Math.round(c[0]*lightDot+highlight*255)),
        g:Math.min(255,Math.round(c[1]*lightDot+highlight*255)),
        b:Math.min(255,Math.round(c[2]*lightDot+highlight*255)),
        h:avgH,
        peakIdx:peakIdx
      });
    }
  }

  // Sort back to front (highest z = farthest)
  quads.sort(function(a,b){return b.z-a.z;});

  // Draw quads
  for(var qi=0;qi<quads.length;qi++){
    var q=quads[qi];
    // Only draw if height > tiny threshold (skip flat base)
    var alpha=q.h<0.005?0.15:0.92;
    _ctx.fillStyle='rgba('+q.r+','+q.g+','+q.b+','+alpha+')';
    _ctx.beginPath();
    _ctx.moveTo(q.p00.x,q.p00.y);
    _ctx.lineTo(q.p10.x,q.p10.y);
    _ctx.lineTo(q.p11.x,q.p11.y);
    _ctx.lineTo(q.p01.x,q.p01.y);
    _ctx.closePath();
    _ctx.fill();

    // Subtle edge lines for depth
    if(q.h>0.03){
      _ctx.strokeStyle='rgba('+Math.min(255,q.r+30)+','+Math.min(255,q.g+30)+','+Math.min(255,q.b+30)+',0.12)';
      _ctx.lineWidth=0.5;
      _ctx.stroke();
    }
  }

  // Update peak screen positions for hit testing and labels
  var breath=Math.sin(_time*0.001)*0.008;
  for(var pi=0;pi<_peaks.length;pi++){
    var p=_peaks[pi];
    var topProj=project3D(p.gx,p.gy,p.height+breath);
    p.screenX=topProj.x;
    p.screenY=topProj.y;
    var labelProj=project3D(p.gx,p.gy,p.height+0.08+breath);
    p.labelScreenX=labelProj.x;
    p.labelScreenY=labelProj.y;
  }

  // Sort peaks by z for label rendering (back to front)
  var sortedPeaks=_peaks.slice().sort(function(a,b){
    var za=project3D(a.gx,a.gy,0).z;
    var zb=project3D(b.gx,b.gy,0).z;
    return zb-za;
  });

  // Draw peak labels
  for(var li=0;li<sortedPeaks.length;li++){
    var p=sortedPeaks[li];
    var b=p.bucket;
    var name=_catName(b.slug);
    var pc=PEAK_COLORS[p.colorIdx];
    var isHovered=(_hoveredPeak!==null&&_hoveredPeak.idx===p.idx);
    var isSelected=(_selectedPeak!==null&&_selectedPeak.idx===p.idx);

    // Label background pill
    var fontSize=isHovered||isSelected?13:10;
    _ctx.font=(isHovered||isSelected?'700 ':'600 ')+fontSize+'px Inter,sans-serif';
    var textW=_ctx.measureText(name).width;
    var pillW=textW+16;
    var pillH=fontSize+10;
    var pillX=p.labelScreenX-pillW/2;
    var pillY=p.labelScreenY-pillH/2;

    // Pill background
    var pillAlpha=isHovered||isSelected?0.92:0.7;
    _ctx.fillStyle='rgba('+pc.base[0]+','+pc.base[1]+','+pc.base[2]+','+pillAlpha+')';
    _ctx.beginPath();
    var pillR=pillH/2;
    _ctx.moveTo(pillX+pillR,pillY);
    _ctx.lineTo(pillX+pillW-pillR,pillY);
    _ctx.arc(pillX+pillW-pillR,pillY+pillR,pillR,-Math.PI/2,Math.PI/2);
    _ctx.lineTo(pillX+pillR,pillY+pillH);
    _ctx.arc(pillX+pillR,pillY+pillR,pillR,Math.PI/2,3*Math.PI/2);
    _ctx.closePath();
    _ctx.fill();

    // Label text
    _ctx.textAlign='center';
    _ctx.textBaseline='middle';
    _ctx.fillStyle='#fff';
    _ctx.fillText(name,p.labelScreenX,p.labelScreenY);

    // Site count below
    if(isHovered||isSelected||p.height>0.5){
      _ctx.font='600 9px Inter,sans-serif';
      _ctx.fillStyle='rgba(255,255,255,0.6)';
      _ctx.fillText(b.count+' sites',p.labelScreenX,p.labelScreenY+pillH/2+10);
    }
  }
}

// ===== Resize =====
function hmResize(){
  var dpr=window.devicePixelRatio||1;
  _W=window.innerWidth;
  _H=window.innerHeight;
  _canvas.width=_W*dpr;
  _canvas.height=_H*dpr;
  _canvas.style.width=_W+'px';
  _canvas.style.height=_H+'px';
}

// ===== Mode toggle =====
function hmSetMode(m){
  _hmMode=m;
  document.querySelectorAll('.hm-sort-btn').forEach(function(b){b.classList.remove('active');});
  document.getElementById('sort-'+m).classList.add('active');
  hmRebuild();
}

// ===== Full rebuild =====
function hmRebuild(){
  hmBuildBuckets();
  hmBuildTerrain();
  hmUpdateStats();
  hmUpdateLegend();
}

function hmUpdateStats(){
  var totalSites=new Set(_hmDir.map(function(s){return s.hostname;})).size;
  document.getElementById('st-cats').textContent=_peaks.length;
  document.getElementById('st-sites').textContent=totalSites;
}

function hmUpdateLegend(){
  var container=document.getElementById('hm-legend-swatches');
  var html='';
  var shown=Math.min(_peaks.length,8);
  for(var i=0;i<shown;i++){
    var p=_peaks[i];
    var pc=PEAK_COLORS[p.colorIdx];
    var col='rgb('+pc.base[0]+','+pc.base[1]+','+pc.base[2]+')';
    html+='<div class="legend-swatch"><div class="legend-dot" style="background:'+col+'"></div>'+esc(_catName(p.bucket.slug))+'</div>';
  }
  if(_peaks.length>shown)html+='<div class="legend-swatch" style="color:#94a3b8">+'+(_peaks.length-shown)+' more</div>';
  container.innerHTML=html;
}

// ===== Event listeners =====
function hmSetupEvents(){
  _canvas.addEventListener('mousemove',function(e){
    if(_dragging){
      var dx=(e.clientX-_dragStartX)*0.005;
      var dy=(e.clientY-_dragStartY)*0.005;
      _rotY=_rotStartY+dx;
      _rotX=Math.max(0.15,Math.min(1.2,_rotStartX+dy));
      _canvas.style.cursor='grabbing';
      return;
    }
    var peak=hmFindPeak(e.clientX,e.clientY);
    if(peak){
      _hoveredPeak=peak;
      _canvas.style.cursor='pointer';
      hmShowTooltip(peak,e.clientX,e.clientY);
    }else{
      _hoveredPeak=null;
      _canvas.style.cursor='grab';
      hmHideTooltip();
    }
  });

  _canvas.addEventListener('mousedown',function(e){
    if(e.button===0){
      _dragging=true;
      _dragStartX=e.clientX;
      _dragStartY=e.clientY;
      _rotStartY=_rotY;
      _rotStartX=_rotX;
      _canvas.style.cursor='grabbing';
    }
  });

  window.addEventListener('mouseup',function(e){
    if(_dragging){
      var dx=Math.abs(e.clientX-_dragStartX);
      var dy=Math.abs(e.clientY-_dragStartY);
      _dragging=false;
      _canvas.style.cursor='grab';
      if(dx<4&&dy<4){
        var peak=hmFindPeak(e.clientX,e.clientY);
        if(peak){
          hmShowPanel(peak);
        }else{
          hmClosePanel();
        }
      }
    }
  });

  _canvas.addEventListener('wheel',function(e){
    e.preventDefault();
    var delta=e.deltaY>0?0.92:1.08;
    _zoom=Math.max(0.3,Math.min(4,_zoom*delta));
  },{passive:false});

  document.addEventListener('keydown',function(e){
    if(e.key==='Escape')hmClosePanel();
    if(e.key==='0'){_rotY=-0.6;_rotX=0.55;_zoom=1.0;}
  });

  window.addEventListener('resize',function(){
    hmResize();
  });
}

// ===== Init =====
(async function(){
  _canvas=document.getElementById('hm-canvas');
  _ctx=_canvas.getContext('2d');
  hmResize();

  var [dirResp,catResp]=await Promise.all([fetch('/api/directory'),fetch('/api/categories')]);
  var dirData=await dirResp.json();
  _hmDir=dirData.directory||dirData||[];
  _hmCatsData=await catResp.json();

  hmRebuild();
  hmSetupEvents();
  _animId=requestAnimationFrame(hmRenderFrame);
})();
</script>
</body>
</html>'''

TERMINAL_PAGE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>.condo terminal</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:'Noto Sans Mono',Consolas,'Courier New',monospace;background:#0a0a0a;color:#e0e0e0;font-size:12px;min-height:100vh}
''' + navbar_css() + '''

.t-search{padding:12px 16px;display:flex;gap:8px;border-bottom:1px solid #1a1a1a;}
.t-search input{flex:1;background:#111;border:1px solid #222;color:#ff8c00;padding:8px 12px;font-family:inherit;font-size:13px;border-radius:4px;outline:none;}
.t-search input:focus{border-color:#ff8c00;}
.t-search input::placeholder{color:#444;}
.t-search button{background:#ff8c00;color:#000;border:none;padding:8px 16px;font-family:inherit;font-size:12px;font-weight:700;cursor:pointer;border-radius:4px;}
.t-search button:hover{background:#ffa033;}

.t-grid{display:grid;grid-template-columns:1fr 1fr;gap:1px;background:#1a1a1a;}
.t-panel{background:#0a0a0a;padding:12px 16px;}
.t-panel-title{color:#ff8c00;font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:0.08em;margin-bottom:8px;border-bottom:1px solid #1a1a1a;padding-bottom:4px;}

.t-quote{margin-bottom:6px;}
.t-sym{font-size:16px;font-weight:900;color:#fff;}
.t-name{font-size:10px;color:#555;margin-left:8px;}
.t-price{font-size:22px;font-weight:900;margin:4px 0;}
.t-up{color:#00d475;}
.t-down{color:#ff3b3b;}
.t-flat{color:#888;}
.t-change{font-size:13px;font-weight:700;}
.t-meta{display:grid;grid-template-columns:1fr 1fr;gap:2px 16px;margin-top:8px;}
.t-meta-row{display:flex;justify-content:space-between;padding:2px 0;}
.t-meta-label{color:#555;}
.t-meta-val{color:#ccc;font-weight:600;}

.t-chart{width:100%;height:200px;background:#0a0a0a;position:relative;}
.t-chart canvas{width:100%;height:100%;}

.t-watchlist{max-height:300px;overflow-y:auto;}
.t-wl-row{display:flex;align-items:center;padding:4px 0;border-bottom:1px solid #111;cursor:pointer;transition:background .1s;}
.t-wl-row:hover{background:#111;}
.t-wl-sym{width:60px;font-weight:700;color:#fff;font-size:11px;}
.t-wl-price{width:70px;text-align:right;font-size:11px;}
.t-wl-change{flex:1;text-align:right;font-size:11px;font-weight:700;}
.t-wl-name{flex:2;font-size:10px;color:#555;padding-left:8px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;}

.t-results{max-height:200px;overflow-y:auto;border:1px solid #222;border-radius:4px;margin-top:4px;display:none;}
.t-res-row{padding:6px 10px;cursor:pointer;transition:background .1s;display:flex;gap:8px;}
.t-res-row:hover{background:#1a1a1a;}
.t-res-sym{color:#ff8c00;font-weight:700;width:60px;}
.t-res-name{color:#888;flex:1;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;}
.t-res-type{color:#444;font-size:10px;}

.t-rising{margin-top:8px;}
.t-rising-row{display:flex;align-items:center;padding:4px 0;border-bottom:1px solid #111;}
.t-rising-sym{width:60px;font-weight:700;color:#fff;font-size:11px;}
.t-rising-gain{width:60px;text-align:right;font-weight:700;}
.t-rising-bar{flex:1;height:8px;background:#111;border-radius:4px;margin:0 8px;overflow:hidden;}
.t-rising-fill{height:100%;border-radius:4px;}
</style>
</head>
<body>
''' + navbar_html('terminal', 't-lang-sel', 'window._tSetLang&&window._tSetLang(this.value)',
    extra_right='<span class="clock" id="t-clock" style="color:#555;font-size:11px;font-family:\'Noto Sans Mono\',monospace"></span>') + '''

<div class="t-search">
  <input type="text" id="t-input" placeholder="Search ticker or company..." autocomplete="off"
    onkeydown="if(event.key==='Enter')tSearch();" oninput="tLiveSearch(this.value)" data-tl="terminal_search_ph">
  <button onclick="tSearch()">GO</button>
</div>
<div class="t-results" id="t-results"></div>

<div class="t-grid">
  <!-- Quote Panel -->
  <div class="t-panel" id="t-quote-panel">
    <div class="t-panel-title" data-tl="terminal_quote">Quote</div>
    <div id="t-quote-body" style="color:#444;padding:20px 0;text-align:center;" data-tl="terminal_search_hint">Search for a ticker above</div>
  </div>

  <!-- Chart Panel -->
  <div class="t-panel">
    <div class="t-panel-title"><span data-tl="terminal_chart">Chart</span> <span id="t-chart-period" style="float:right;color:#333;"></span></div>
    <div class="t-chart"><canvas id="t-chart-canvas"></canvas></div>
    <div style="display:flex;gap:4px;margin-top:6px;" id="t-period-btns">
      <span onclick="tLoadChart('5d','15m')" style="cursor:pointer;color:#444;padding:2px 6px;">5D</span>
      <span onclick="tLoadChart('1mo','1d')" style="cursor:pointer;color:#444;padding:2px 6px;">1M</span>
      <span onclick="tLoadChart('6mo','1d')" style="cursor:pointer;color:#ff8c00;padding:2px 6px;">6M</span>
      <span onclick="tLoadChart('1y','1d')" style="cursor:pointer;color:#444;padding:2px 6px;">1Y</span>
      <span onclick="tLoadChart('5y','1wk')" style="cursor:pointer;color:#444;padding:2px 6px;">5Y</span>
    </div>
  </div>

  <!-- Watchlist -->
  <div class="t-panel">
    <div class="t-panel-title" data-tl="terminal_watchlist">Watchlist</div>
    <div class="t-watchlist" id="t-watchlist">
      <div style="color:#444;padding:8px 0;" data-tl="terminal_add_watch">Click GO on a ticker to add</div>
    </div>
  </div>

  <!-- Rising -->
  <div class="t-panel">
    <div class="t-panel-title" data-tl="terminal_rising">Rising from 52-week low</div>
    <div id="t-rising"><div style="color:#444;padding:8px 0;" data-tl="terminal_add_trends">Add tickers to see trends</div></div>
  </div>

  <!-- Related Sites from Directory -->
  <div class="t-panel">
    <div class="t-panel-title" data-tl="terminal_related">Related in .condo</div>
    <div id="t-related"><div style="color:#444;padding:8px 0;" data-tl="terminal_search_related">Search a ticker to see related sites</div></div>
  </div>

  <!-- Similar Companies -->
  <div class="t-panel">
    <div class="t-panel-title" data-tl="terminal_similar">Similar companies</div>
    <div id="t-similar"><div style="color:#444;padding:8px 0;" data-tl="terminal_search_similar">Search a ticker to find similar</div></div>
  </div>

  <!-- Compare Panel -->
  <div class="t-panel" style="grid-column:1/-1;">
    <div class="t-panel-title"><span data-tl="terminal_compare">Compare</span> <span id="t-compare-label" style="color:#555;float:right;"></span></div>
    <div id="t-compare" style="display:none;">
      <div style="display:flex;gap:1px;margin-bottom:12px;" id="t-compare-cards"></div>
      <div class="t-chart" style="height:250px;"><canvas id="t-compare-canvas"></canvas></div>
      <div style="display:flex;gap:8px;margin-top:6px;" id="t-compare-legend"></div>
    </div>
    <div id="t-compare-empty" style="color:#444;padding:8px 0;" data-tl="terminal_add_compare">Add 2+ tickers to compare</div>
  </div>
</div>

<script>
var _tCurrent='';
var _tWatchlist=JSON.parse(localStorage.getItem('condo-watchlist')||'[]');
var _tChartData=[];

// Language
function _gc(){var m=document.cookie.match(/(?:^|; )condo-lang=([^;]*)/);return m?m[1]:null;}
function _sc(l){document.cookie='condo-lang='+l+';path=/;max-age=31536000;SameSite=Lax';}
var _tCk=_gc();var _tLang=_tCk||localStorage.getItem('condo-lang')||(navigator.language.startsWith('ja')?'ja':navigator.language.startsWith('zh')?'zh':navigator.language.startsWith('fr')?'fr':navigator.language.startsWith('it')?'it':navigator.language.startsWith('de')?'de':navigator.language.startsWith('ko')?'ko':navigator.language.startsWith('es')?'es':'en');if(_tCk)localStorage.setItem('condo-lang',_tCk);
var _tLocales=null;
(function(){var s=document.getElementById('t-lang-sel');if(s)s.value=_tLang;})();
fetch('/api/locales').then(function(r){return r.json();}).then(function(d){_tLocales=d;_applyTermLang();}).catch(function(){});
function _tt(k){if(!_tLocales)return '';var l=_tLocales[_tLang]||_tLocales['en']||{};var f=_tLocales['en']||{};return l[k]||f[k]||'';}
function _applyTermLang(){
  if(!_tLocales)return;
  document.querySelectorAll('[data-tl]').forEach(function(el){
    var k=el.getAttribute('data-tl');var v=_tt(k);
    if(v){if(el.tagName==='INPUT')el.placeholder=v;else el.textContent=v;}
  });
}
window._tSetLang=function(l){_tLang=l;localStorage.setItem('condo-lang',l);_sc(l);var s=document.getElementById('t-lang-sel');if(s)s.value=l;_applyTermLang();};

var _tCatsData={};
fetch('/api/categories').then(function(r){return r.json();}).then(function(d){_tCatsData=d;}).catch(function(){});
function _catName(slug){
  if(!slug)return '';
  var cat=_tCatsData[slug];
  if(cat){
    var _s=cat['slug_'+_tLang];if(_s)return _s;
  }
  return slug.replace(/_/g,' ').replace(/-/g,' ');
}

// Clock
setInterval(function(){
  var d=new Date();
  document.getElementById('t-clock').textContent=
    d.toLocaleDateString('en',{weekday:'short',month:'short',day:'numeric'})+' '+
    d.toLocaleTimeString('en',{hour12:false});
},1000);

// Live search dropdown
var _tSearchTimer=null;
function tLiveSearch(q){
  clearTimeout(_tSearchTimer);
  var dd=document.getElementById('t-results');
  if(!q||q.length<1){dd.style.display='none';return;}
  _tSearchTimer=setTimeout(async function(){
    var resp=await fetch('/api/finance/search?q='+encodeURIComponent(q));
    var data=await resp.json();
    if(!data.length){dd.style.display='none';return;}
    dd.style.display='block';
    dd.innerHTML='';
    data.forEach(function(r){
      var row=document.createElement('div');
      row.className='t-res-row';
      row.innerHTML='<span class="t-res-sym">'+r.symbol+'</span><span class="t-res-name">'+r.name+'</span><span class="t-res-type">'+r.type+'</span>';
      row.onclick=function(){
        document.getElementById('t-input').value=r.symbol;
        dd.style.display='none';
        tLoadQuote(r.symbol);
      };
      dd.appendChild(row);
    });
  },300);
}

function tSearch(){
  var q=document.getElementById('t-input').value.trim().toUpperCase();
  document.getElementById('t-results').style.display='none';
  if(!q)return;
  tLoadQuote(q);
}

async function tLoadQuote(sym){
  _tCurrent=sym;
  var el=document.getElementById('t-quote-body');
  el.innerHTML='<span style="color:#ff8c00;">Loading '+sym+'...</span>';

  var resp=await fetch('/api/finance/quote?symbol='+encodeURIComponent(sym));
  var q=await resp.json();
  if(q.error){el.innerHTML='<span style="color:#ff3b3b;">'+q.error+'</span>';return;}

  var cls=q.changePct>=0?'t-up':'t-down';
  var arrow=q.changePct>=0?'+':'';
  el.innerHTML=
    '<div class="t-quote">'+
      '<span class="t-sym">'+q.symbol+'</span><span class="t-name">'+q.name+' &middot; '+q.exchange+'</span>'+
      '<div class="t-price '+cls+'">'+q.price.toFixed(2)+' <span style="font-size:11px;">'+q.currency+'</span></div>'+
      '<div class="t-change '+cls+'">'+arrow+q.change.toFixed(2)+' ('+arrow+q.changePct.toFixed(2)+'%)</div>'+
    '</div>'+
    '<div class="t-meta">'+
      '<div class="t-meta-row"><span class="t-meta-label">52w H</span><span class="t-meta-val">'+q.high52+'</span></div>'+
      '<div class="t-meta-row"><span class="t-meta-label">52w L</span><span class="t-meta-val">'+q.low52+'</span></div>'+
      '<div class="t-meta-row"><span class="t-meta-label">Vol</span><span class="t-meta-val">'+(q.volume?q.volume.toLocaleString():'-')+'</span></div>'+
      '<div class="t-meta-row"><span class="t-meta-label">Exch</span><span class="t-meta-val">'+q.exchange+'</span></div>'+
    '</div>';

  // Load related sites + similar companies
  tLoadRelated(sym);

  // Add to watchlist
  if(!_tWatchlist.includes(sym)){
    _tWatchlist.push(sym);
    localStorage.setItem('condo-watchlist',JSON.stringify(_tWatchlist));
  }
  tRefreshWatchlist();
  tLoadChart('6mo','1d');
}

async function tLoadChart(period,interval){
  if(!_tCurrent)return;
  document.getElementById('t-chart-period').textContent=_tCurrent+' '+period.toUpperCase();
  // Highlight active period
  var btns=document.getElementById('t-period-btns').children;
  for(var i=0;i<btns.length;i++){btns[i].style.color=btns[i].textContent.trim().toLowerCase()===period?'#ff8c00':'#444';}

  var resp=await fetch('/api/finance/chart?symbol='+encodeURIComponent(_tCurrent)+'&period='+period+'&interval='+interval);
  _tChartData=await resp.json();
  tDrawChart();
}

function tDrawChart(){
  var canvas=document.getElementById('t-chart-canvas');
  var rect=canvas.parentElement.getBoundingClientRect();
  canvas.width=rect.width;canvas.height=rect.height;
  var ctx=canvas.getContext('2d');
  ctx.clearRect(0,0,canvas.width,canvas.height);

  var data=_tChartData;
  if(!data.length)return;

  var prices=data.map(function(d){return d.c;});
  var min=Math.min.apply(null,prices);
  var max=Math.max.apply(null,prices);
  var range=max-min||1;
  var W=canvas.width,H=canvas.height;
  var padT=10,padB=20,padL=50,padR=10;
  var cW=W-padL-padR,cH=H-padT-padB;

  // Grid lines
  ctx.strokeStyle='#1a1a1a';ctx.lineWidth=1;
  for(var g=0;g<5;g++){
    var gy=padT+cH*(g/4);
    ctx.beginPath();ctx.moveTo(padL,gy);ctx.lineTo(W-padR,gy);ctx.stroke();
    var val=max-range*(g/4);
    ctx.fillStyle='#444';ctx.font='9px monospace';ctx.textAlign='right';
    ctx.fillText(val.toFixed(2),padL-4,gy+3);
  }

  // Price line
  var up=prices[prices.length-1]>=prices[0];
  ctx.beginPath();
  ctx.strokeStyle=up?'#00d475':'#ff3b3b';ctx.lineWidth=1.5;
  data.forEach(function(d,i){
    var x=padL+(i/(data.length-1))*cW;
    var y=padT+((max-d.c)/range)*cH;
    if(i===0)ctx.moveTo(x,y);else ctx.lineTo(x,y);
  });
  ctx.stroke();

  // Fill under
  var lastX=padL+cW;
  var lastY=padT+((max-data[data.length-1].c)/range)*cH;
  ctx.lineTo(lastX,padT+cH);
  ctx.lineTo(padL,padT+cH);
  ctx.closePath();
  ctx.fillStyle=up?'rgba(0,212,117,0.06)':'rgba(255,59,59,0.06)';
  ctx.fill();
}

async function tRefreshWatchlist(){
  var el=document.getElementById('t-watchlist');
  if(!_tWatchlist.length){el.innerHTML='<div style="color:#444;padding:8px 0;">Click GO to add tickers</div>';return;}
  el.innerHTML='<div style="color:#444;">Loading...</div>';

  // Fetch all quotes in parallel
  var promises=_tWatchlist.map(function(s){
    return fetch('/api/finance/quote?symbol='+encodeURIComponent(s)).then(function(r){return r.json();});
  });
  var results=await Promise.all(promises);
  var quotes=results.filter(function(q){return !q.error;});

  el.innerHTML='';
  quotes.forEach(function(q){
    var cls=q.changePct>=0?'t-up':'t-down';
    var arrow=q.changePct>=0?'+':'';
    var row=document.createElement('div');
    row.className='t-wl-row';
    var xSpan=document.createElement('span');
    xSpan.style.cssText='color:#333;cursor:pointer;padding:0 6px;font-size:14px;';
    xSpan.textContent='x';
    xSpan.onclick=(function(s){return function(e){e.stopPropagation();tRemoveWatchlist(s);};})(q.symbol);
    row.innerHTML='<span class="t-wl-sym">'+q.symbol+'</span><span class="t-wl-name">'+q.name+'</span><span class="t-wl-price">'+q.price.toFixed(2)+'</span><span class="t-wl-change '+cls+'">'+arrow+q.changePct.toFixed(2)+'%</span>';
    row.appendChild(xSpan);
    row.onclick=function(){document.getElementById('t-input').value=q.symbol;tLoadQuote(q.symbol);};
    el.appendChild(row);
  });

  // Rising analysis + compare
  tShowRising(quotes);
  tLoadCompare();
}

function tShowRising(quotes){
  var el=document.getElementById('t-rising');
  var rising=[];
  quotes.forEach(function(q){
    if(q.low52>0&&q.price>0){
      var gain=((q.price-q.low52)/q.low52)*100;
      q.gain=Math.round(gain);
      if(gain>5)rising.push(q);
    }
  });
  rising.sort(function(a,b){return b.gain-a.gain;});

  if(!rising.length){el.innerHTML='<div style="color:#444;padding:8px 0;">No significant risers in watchlist</div>';return;}

  el.innerHTML='';
  var maxGain=rising[0].gain;
  rising.forEach(function(q){
    var pct=Math.min(100,q.gain/maxGain*100);
    var row=document.createElement('div');
    row.className='t-rising-row';
    row.innerHTML='<span class="t-rising-sym">'+q.symbol+'</span>'+
      '<div class="t-rising-bar"><div class="t-rising-fill" style="width:'+pct+'%;background:'+
      (q.gain>50?'#00d475':q.gain>20?'#ff8c00':'#555')+'"></div></div>'+
      '<span class="t-rising-gain t-up">+'+q.gain+'%</span>';
    el.appendChild(row);
  });
}

async function tLoadRelated(sym){
  var relEl=document.getElementById('t-related');
  var simEl=document.getElementById('t-similar');
  relEl.innerHTML='<div style="color:#ff8c00;">Loading...</div>';
  simEl.innerHTML='<div style="color:#ff8c00;">Loading...</div>';

  try{
    var resp=await fetch('/api/finance/related?symbol='+encodeURIComponent(sym));
    var data=await resp.json();

    // Related sites
    if(data.sites&&data.sites.length){
      relEl.innerHTML='';
      data.sites.forEach(function(s){
        var row=document.createElement('div');
        row.style.cssText='padding:5px 0;border-bottom:1px solid #111;display:flex;align-items:center;gap:8px;';
        var abbr=(s.hostname||'').replace(/\\./g,'').substring(0,3);
        row.innerHTML='<span style="background:#ff8c00;color:#000;padding:1px 6px;border-radius:4px;font-size:9px;font-weight:800;font-family:monospace;">.'+abbr+'</span>'+
          '<div style="flex:1;min-width:0;"><div style="font-size:11px;color:#ccc;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">'+s.title+'</div>'+
          '<div style="font-size:9px;color:#555;">'+s.hostname+' &middot; '+s.categories.map(function(c){return _catName(c);}).join(', ')+'</div></div>'+
          '<div style="font-size:9px;color:#444;">'+s.matched.join(', ')+'</div>';
        relEl.appendChild(row);
      });
      // Single link to show all related in .condo
      var allHosts=data.sites.map(function(s){return s.hostname;}).join(',');
      var link=document.createElement('a');
      link.href='http://localhost:8090/yacysearch.html?show='+encodeURIComponent(allHosts);
      link.target='_blank';
      link.style.cssText='display:block;text-align:center;margin-top:8px;padding:6px;background:#111;border-radius:6px;color:#ff8c00;font-size:11px;font-weight:700;text-decoration:none;transition:background .15s;';
      link.textContent='Show all '+data.sites.length+' in .condo';
      link.onmouseenter=function(){this.style.background='#1a1a1a';};
      link.onmouseleave=function(){this.style.background='#111';};
      relEl.appendChild(link);
    }else{
      relEl.innerHTML='<div style="color:#444;padding:4px 0;font-size:11px;">No matching sites in directory</div>';
    }

    // Similar companies
    if(data.similar&&data.similar.length){
      simEl.innerHTML='';
      data.similar.forEach(function(q){
        var cls=q.changePct>=0?'t-up':'t-down';
        var arrow=q.changePct>=0?'+':'';
        var row=document.createElement('div');
        row.className='t-wl-row';
        row.innerHTML='<span class="t-wl-sym">'+q.symbol+'</span><span class="t-wl-name">'+q.name+'</span><span class="t-wl-price">'+q.price.toFixed(2)+'</span><span class="t-wl-change '+cls+'">'+arrow+q.changePct.toFixed(2)+'%</span>';
        row.onclick=function(){document.getElementById('t-input').value=q.symbol;tLoadQuote(q.symbol);};
        simEl.appendChild(row);
      });
      // Single link to show all similar in .condo
      // Search directory for similar company names
      var simNames=data.similar.map(function(q){return q.name.split(' ')[0].toLowerCase();}).join(',');
      var sLink=document.createElement('a');
      sLink.href='http://localhost:8090/yacysearch.html?show='+encodeURIComponent(simNames);
      sLink.target='_blank';
      sLink.style.cssText='display:block;text-align:center;margin-top:8px;padding:6px;background:#111;border-radius:6px;color:#ff8c00;font-size:11px;font-weight:700;text-decoration:none;transition:background .15s;';
      sLink.textContent='Show all in .condo';
      sLink.onmouseenter=function(){this.style.background='#1a1a1a';};
      sLink.onmouseleave=function(){this.style.background='#111';};
      simEl.appendChild(sLink);
    }else{
      simEl.innerHTML='<div style="color:#444;padding:4px 0;font-size:11px;">No similar companies found</div>';
    }
  }catch(e){
    relEl.innerHTML='<div style="color:#ff3b3b;font-size:11px;">Error loading</div>';
    simEl.innerHTML='';
  }
}

function tRemoveWatchlist(sym){
  _tWatchlist=_tWatchlist.filter(function(s){return s!==sym;});
  localStorage.setItem('condo-watchlist',JSON.stringify(_tWatchlist));
  tRefreshWatchlist();
}

// Compare overlay chart
var _tCompareColors=['#ff8c00','#00d475','#5b8def','#ff3b3b','#b77bff'];
var _tCompareCharts={};

var _tCompareGen=0;
async function tLoadCompare(){
  if(_tWatchlist.length<2){
    document.getElementById('t-compare').style.display='none';
    document.getElementById('t-compare-empty').style.display='block';
    return;
  }
  var gen=++_tCompareGen;
  document.getElementById('t-compare').style.display='block';
  document.getElementById('t-compare-empty').style.display='none';
  var syms=_tWatchlist.slice(0,5);
  document.getElementById('t-compare-label').textContent=syms.join(' / ');

  // Fetch all quotes and charts in parallel
  var quotePromises=syms.map(function(s){return fetch('/api/finance/quote?symbol='+encodeURIComponent(s)).then(function(r){return r.json()}).catch(function(){return{error:true}})});
  var chartPromises=syms.map(function(s){return fetch('/api/finance/chart?symbol='+encodeURIComponent(s)+'&period=6mo&interval=1d').then(function(r){return r.json()}).catch(function(){return[]})});
  var allQuotes=await Promise.all(quotePromises);
  var allCharts=await Promise.all(chartPromises);

  // Abort if a newer call started
  if(gen!==_tCompareGen)return;

  // Build cards
  var cards=document.getElementById('t-compare-cards');
  cards.innerHTML='';
  _tCompareCharts={};
  for(var i=0;i<syms.length;i++){
    var sym=syms[i];
    var col=_tCompareColors[i%_tCompareColors.length];
    _tCompareCharts[sym]=allCharts[i]||[];
    var q=allQuotes[i];
    if(q&&!q.error){
      var cls=q.changePct>=0?'t-up':'t-down';
      var arrow=q.changePct>=0?'+':'';
      var card=document.createElement('div');
      card.style.cssText='flex:1;padding:10px;border-left:3px solid '+col+';background:#111;border-radius:0 4px 4px 0;';
      card.innerHTML='<div style="font-size:10px;color:'+col+';font-weight:700;">'+q.symbol+'</div>'+
        '<div style="font-size:16px;font-weight:900;color:white;margin:2px 0;">'+q.price.toFixed(2)+'</div>'+
        '<div class="'+cls+'" style="font-size:11px;font-weight:700;">'+arrow+q.changePct.toFixed(2)+'%</div>'+
        '<div style="font-size:9px;color:#444;margin-top:2px;">52w: '+q.low52+' - '+q.high52+'</div>';
      cards.appendChild(card);
    }
  }

  // Draw overlay chart
  tDrawCompareChart(syms);

  // Legend
  var leg=document.getElementById('t-compare-legend');
  leg.innerHTML='';
  syms.forEach(function(sym,i){
    var col=_tCompareColors[i%_tCompareColors.length];
    leg.innerHTML+='<span style="color:'+col+';font-size:10px;font-weight:700;display:flex;align-items:center;gap:3px;"><span style="width:10px;height:2px;background:'+col+';display:inline-block;"></span>'+sym+'</span>';
  });
}

function tDrawCompareChart(syms){
  var canvas=document.getElementById('t-compare-canvas');
  var rect=canvas.parentElement.getBoundingClientRect();
  canvas.width=rect.width;canvas.height=rect.height;
  var ctx=canvas.getContext('2d');
  ctx.clearRect(0,0,canvas.width,canvas.height);

  var W=canvas.width,H=canvas.height;
  var padT=10,padB=20,padL=50,padR=10;
  var cW=W-padL-padR,cH=H-padT-padB;

  // Normalize all to % change from start
  var allPcts=[];
  syms.forEach(function(sym){
    var data=_tCompareCharts[sym]||[];
    if(data.length<2)return;
    var base=data[0].c;
    var pcts=data.map(function(d){return ((d.c-base)/base)*100;});
    allPcts.push({sym:sym,pcts:pcts,len:data.length});
  });
  if(!allPcts.length)return;

  var globalMin=0,globalMax=0;
  allPcts.forEach(function(s){
    s.pcts.forEach(function(p){if(p<globalMin)globalMin=p;if(p>globalMax)globalMax=p;});
  });
  var range=globalMax-globalMin||1;

  // Grid
  ctx.strokeStyle='#1a1a1a';ctx.lineWidth=1;
  for(var g=0;g<5;g++){
    var gy=padT+cH*(g/4);
    ctx.beginPath();ctx.moveTo(padL,gy);ctx.lineTo(W-padR,gy);ctx.stroke();
    var val=globalMax-range*(g/4);
    ctx.fillStyle='#444';ctx.font='9px monospace';ctx.textAlign='right';
    ctx.fillText((val>=0?'+':'')+val.toFixed(1)+'%',padL-4,gy+3);
  }

  // Zero line
  var zeroY=padT+((globalMax-0)/range)*cH;
  ctx.strokeStyle='#333';ctx.lineWidth=1;ctx.setLineDash([4,4]);
  ctx.beginPath();ctx.moveTo(padL,zeroY);ctx.lineTo(W-padR,zeroY);ctx.stroke();
  ctx.setLineDash([]);

  // Lines
  allPcts.forEach(function(s,si){
    var col=_tCompareColors[si%_tCompareColors.length];
    ctx.beginPath();ctx.strokeStyle=col;ctx.lineWidth=1.5;
    s.pcts.forEach(function(p,i){
      var x=padL+(i/(s.len-1))*cW;
      var y=padT+((globalMax-p)/range)*cH;
      if(i===0)ctx.moveTo(x,y);else ctx.lineTo(x,y);
    });
    ctx.stroke();
  });
}

// Consume any queued tickers from other pages (sent via .terminal button)
(function(){
  if(typeof window._navGetQueue!=='function')return;
  var queue=window._navGetQueue('terminal');
  if(!queue||!queue.length)return;
  var added=0;
  queue.forEach(function(item){
    var sym=(item.url||'').toUpperCase().trim();
    if(!sym)return;
    if(_tWatchlist.indexOf(sym)<0){
      _tWatchlist.push(sym);
      added++;
    }
  });
  if(added>0){
    localStorage.setItem('condo-watchlist',JSON.stringify(_tWatchlist));
  }
  window._navClearQueue('terminal');
  // Load the most recently sent ticker into the main panel
  if(queue.length){
    var lastSym=(queue[queue.length-1].url||'').toUpperCase().trim();
    if(lastSym){
      var inp=document.getElementById('t-input');
      if(inp)inp.value=lastSym;
      setTimeout(function(){tLoadQuote(lastSym);},100);
    }
  }
})();

// Load watchlist on start
if(_tWatchlist.length)tRefreshWatchlist();
</script>
</body>
</html>'''
NEWS_PAGE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>.condo news</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
@import url('https://fonts.googleapis.com/css2?family=Noto+Serif:ital,wght@0,400;0,700;1,400&family=Inter:wght@400;500;600;700&family=Noto+Sans+Mono:wght@400;700&display=swap');
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:Georgia,'Noto Serif','Times New Roman',serif;background:#fafaf5;color:#1a1a1a;font-size:16px;min-height:100vh}

/* Top Nav */
''' + navbar_css() + '''

/* Stock Ticker Bar -- newspaper style, static */
.n-ticker-wrap{background:#fafaf5;border-bottom:2px solid #1a1a1a;border-top:1px solid #e0ddd5;padding:0;display:none;}
.n-ticker{display:flex;flex-wrap:wrap;justify-content:center;gap:0;max-width:1200px;margin:0 auto;}
.n-tick{display:flex;align-items:center;gap:8px;padding:8px 18px;cursor:pointer;transition:background .15s;white-space:nowrap;border-right:1px solid #e0ddd5;}
.n-tick:last-child{border-right:none;}
.n-tick:hover{background:#f0ede5;}
.n-tick-sym{font-family:'Noto Sans Mono',monospace;font-weight:700;font-size:11px;color:#1a1a1a;letter-spacing:0.05em;}
.n-tick-price{font-size:12px;color:#555;font-family:'Noto Sans Mono',monospace;}
.n-tick-chg{font-size:11px;font-weight:700;font-family:'Noto Sans Mono',monospace;}
.n-up{color:#2d6a2e;}
.n-down{color:#c41e3a;}

/* Main Layout -- editorial grid */
.n-main{max-width:1200px;margin:0 auto;padding:32px 24px 48px;display:grid;grid-template-columns:1fr 280px;gap:48px;}
@media(max-width:900px){.n-main{grid-template-columns:1fr;}.n-sidebar{display:none;}}

/* Hero Briefing Card */
.n-hero{margin-bottom:40px;padding-bottom:32px;border-bottom:1px solid #e0ddd5;}
.n-hero-label{font-family:Inter,sans-serif;font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:0.12em;color:#c41e3a;margin-bottom:12px;}
.n-hero h1{font-family:Georgia,'Noto Serif',serif;font-size:42px;font-weight:700;color:#1a1a1a;letter-spacing:-0.03em;line-height:1.1;margin-bottom:8px;}
.n-hero-dateline{font-family:Inter,sans-serif;font-size:11px;text-transform:uppercase;letter-spacing:0.1em;color:#888;margin-bottom:28px;}

/* Briefing Content -- editorial typography */
.n-briefing{line-height:1.8;color:#1a1a1a;font-size:17px;font-family:Georgia,'Noto Serif',serif;max-width:680px;}
.n-briefing p:first-of-type::first-letter{float:left;font-size:58px;line-height:0.85;font-weight:700;color:#c41e3a;padding-right:8px;padding-top:4px;font-family:Georgia,serif;}
.n-briefing h2{font-family:Inter,sans-serif;font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.1em;margin:36px 0 14px;color:#1a1a1a;padding-bottom:8px;border-bottom:2px solid #c41e3a;display:inline-block;}
.n-briefing h4{font-family:Georgia,serif;font-size:16px;font-weight:700;font-style:italic;margin:20px 0 8px;color:#333;}
.n-briefing p{margin-bottom:16px;}
.n-briefing ul{margin:10px 0 18px 24px;list-style:none;}
.n-briefing li{margin-bottom:8px;color:#333;line-height:1.7;position:relative;padding-left:16px;}
.n-briefing li::before{content:"";position:absolute;left:0;top:10px;width:6px;height:6px;background:#c41e3a;border-radius:50%;}
.n-briefing strong{color:#000;font-weight:700;}

/* Company Cards -- 2-column editorial grid */
.n-companies-heading{font-family:Inter,sans-serif;font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.12em;color:#888;margin-bottom:20px;padding-bottom:8px;border-bottom:1px solid #e0ddd5;}
.n-companies-grid{display:grid;grid-template-columns:1fr 1fr;gap:24px;}
@media(max-width:700px){.n-companies-grid{grid-template-columns:1fr;}}
.n-co-card{border:1px solid #e0ddd5;padding:24px;background:#fff;transition:border-color .2s;}
.n-co-card:hover{border-color:#c41e3a;}
.n-co-header{display:flex;align-items:baseline;gap:10px;margin-bottom:4px;}
.n-co-name-full{font-family:Georgia,'Noto Serif',serif;font-size:18px;font-weight:700;color:#1a1a1a;letter-spacing:-0.02em;}
.n-co-sym{font-family:'Noto Sans Mono',monospace;font-size:12px;font-weight:700;color:#c41e3a;letter-spacing:0.05em;}
.n-co-metrics{display:flex;gap:16px;margin:8px 0 12px;align-items:baseline;}
.n-co-price{font-family:'Noto Sans Mono',monospace;font-size:22px;font-weight:700;color:#1a1a1a;}
.n-co-change{font-family:'Noto Sans Mono',monospace;font-size:14px;font-weight:700;}
.n-co-currency{font-family:Inter,sans-serif;font-size:11px;color:#888;text-transform:uppercase;letter-spacing:0.05em;}
.n-co-exchange{font-family:Inter,sans-serif;font-size:10px;color:#aaa;text-transform:uppercase;letter-spacing:0.05em;}
.n-co-summary{font-family:Georgia,serif;font-size:14px;color:#444;line-height:1.7;margin:12px 0;}
.n-co-terminal{font-family:Inter,sans-serif;font-size:12px;color:#c41e3a;text-decoration:none;font-weight:600;letter-spacing:0.02em;transition:color .15s;}
.n-co-terminal:hover{color:#8b1528;text-decoration:underline;}
.n-co-sites{margin-top:10px;padding-top:10px;border-top:1px solid #f0ede5;}
.n-co-site{display:flex;align-items:center;gap:6px;padding:3px 0;font-size:12px;}
.n-co-site-dot{width:5px;height:5px;background:#c41e3a;border-radius:50%;flex-shrink:0;}
.n-co-site a{color:#1a1a1a;text-decoration:none;font-family:Inter,sans-serif;font-size:12px;font-weight:500;}.n-co-site a:hover{color:#c41e3a;}
.n-co-site .n-co-site-cat{color:#aaa;font-size:10px;font-family:Inter,sans-serif;}

/* Sidebar */
.n-sidebar{position:sticky;top:80px;align-self:start;}
.n-sidebar-section{border-left:2px solid #c41e3a;padding-left:20px;margin-bottom:32px;}
.n-sidebar-title{font-family:Inter,sans-serif;font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.12em;color:#1a1a1a;margin-bottom:14px;}

/* Sector Watch tags */
.n-sector{padding:10px 0;border-bottom:1px solid #f0ede5;}
.n-sector:last-child{border-bottom:none;}
.n-sector-name{font-family:Inter,sans-serif;font-weight:700;font-size:12px;color:#1a1a1a;margin-bottom:6px;letter-spacing:0.02em;}
.n-sector-tickers{display:flex;gap:4px;flex-wrap:wrap;}
.n-sector-tag{font-family:'Noto Sans Mono',monospace;background:transparent;border:1px solid #e0ddd5;padding:3px 8px;font-size:11px;font-weight:600;color:#555;cursor:pointer;transition:all .15s;text-decoration:none;display:inline-block;}
.n-sector-tag:hover{border-color:#c41e3a;color:#c41e3a;}

/* Trending categories */
.n-trending-tags{display:flex;flex-wrap:wrap;gap:6px;}

/* Quick Actions */
.n-qa-search{width:100%;padding:8px 10px;border:1px solid #e0ddd5;border-radius:0;font-size:12px;outline:none;font-family:Inter,sans-serif;background:#fff;}
.n-qa-search:focus{border-color:#c41e3a;}
.n-qa-link{display:block;padding:6px 0;font-size:12px;color:#555;text-decoration:none;font-weight:500;transition:color .15s;font-family:Inter,sans-serif;}
.n-qa-link:hover{color:#c41e3a;}
.n-qa-divider{height:1px;background:#e0ddd5;margin:10px 0;}

/* Skeleton Loading */
.n-skel{background:linear-gradient(90deg,#ece9e0 25%,#f5f3ec 50%,#ece9e0 75%);background-size:200% 100%;animation:skelPulse 1.5s ease-in-out infinite;}
.n-skel-line{height:14px;margin-bottom:10px;}
.n-skel-line.w80{width:80%;}
.n-skel-line.w60{width:60%;}
.n-skel-line.w40{width:40%;}
.n-skel-block{height:140px;margin-bottom:20px;}
.n-skel-card{height:100px;margin-bottom:16px;}
@keyframes skelPulse{0%{background-position:200% 0}100%{background-position:-200% 0}}

/* Empty State */
.n-empty{text-align:center;padding:64px 24px;color:#888;}
.n-empty h3{font-family:Georgia,'Noto Serif',serif;font-size:24px;color:#1a1a1a;margin-bottom:10px;letter-spacing:-0.02em;}
.n-empty p{font-family:Georgia,serif;font-size:15px;line-height:1.7;max-width:440px;margin:0 auto 24px;color:#666;}
.n-empty a{display:inline-block;padding:12px 28px;background:#c41e3a;color:#fff;text-decoration:none;font-family:Inter,sans-serif;font-weight:600;font-size:12px;letter-spacing:0.05em;text-transform:uppercase;transition:background .15s;}
.n-empty a:hover{background:#a01830;}
</style>
</head>
<body>

<!-- Navigation -->
''' + navbar_html('news', 'n-lang-sel', 'window._nSetLang&&window._nSetLang(this.value)',
    extra_right='<span class="clock" id="n-clock" style="color:#555;font-size:11px;font-family:\'Noto Sans Mono\',monospace"></span>') + '''

<!-- Stock Ticker Bar -->
<div class="n-ticker-wrap" id="n-ticker-wrap">
  <div class="n-ticker" id="n-ticker"></div>
</div>

<!-- Main Content -->
<div class="n-main">
  <!-- Column 1: Editorial Content -->
  <div class="n-col1">
    <div id="n-briefing-area"></div>
    <div id="n-companies-area"></div>
  </div>

  <!-- Sidebar -->
  <div class="n-sidebar">
    <!-- Add Ticker -->
    <div class="n-sidebar-section">
      <div class="n-sidebar-title" data-tl="news_quick_actions">Quick Actions</div>
      <input type="text" class="n-qa-search" id="n-add-ticker" placeholder="Add ticker..."
        data-tl="news_add_ticker_ph" onkeydown="if(event.key===&apos;Enter&apos;)nAddTicker();">
      <div class="n-qa-divider"></div>
      <a href="/terminal" class="n-qa-link" data-tl="news_open_terminal">Terminal</a>
      <a href="/compare" class="n-qa-link" data-tl="news_open_compare">Compare</a>
      <a href="/heatmap" class="n-qa-link" data-tl="news_open_heatmap">Heat Map</a>
      <a href="/profile" class="n-qa-link" data-tl="news_profile">Profile</a>
    </div>

    <!-- Sector Watch -->
    <div class="n-sidebar-section">
      <div class="n-sidebar-title" data-tl="news_sector_watch">Sector Watch</div>
      <div id="n-sectors"></div>
    </div>

    <!-- Trending Categories -->
    <div class="n-sidebar-section">
      <div class="n-sidebar-title" data-tl="news_trending">Trending Categories</div>
      <div id="n-trending" class="n-trending-tags"></div>
    </div>

    <!-- Saved Comparisons -->
    <div class="n-sidebar-section">
      <div class="n-sidebar-title" data-tl="news_saved_comparisons">Saved Comparisons</div>
      <div id="n-saved-comps"><span style="font-size:12px;color:#aaa;font-family:Inter,sans-serif;" data-tl="news_no_saved">None yet</span></div>
    </div>
  </div>
</div>

<script>
var _nWatchlist = JSON.parse(localStorage.getItem('condo-watchlist') || '[]');
var _nLocales = null;
var _nCatsData = {};
var _nLang = 'en';

function _gc(){var m=document.cookie.match(/(?:^|; )condo-lang=([^;]*)/);return m?m[1]:null;}
function _sc(l){document.cookie='condo-lang='+l+';path=/;max-age=31536000;SameSite=Lax';}
(function(){
  var ck=_gc();
  _nLang=ck||localStorage.getItem('condo-lang')||(navigator.language.startsWith('ja')?'ja':navigator.language.startsWith('zh')?'zh':navigator.language.startsWith('fr')?'fr':navigator.language.startsWith('it')?'it':navigator.language.startsWith('de')?'de':navigator.language.startsWith('ko')?'ko':navigator.language.startsWith('es')?'es':'en');
  if(ck)localStorage.setItem('condo-lang',ck);
  var s=document.getElementById('n-lang-sel');if(s)s.value=_nLang;
})();
fetch('/api/locales').then(function(r){return r.json();}).then(function(d){_nLocales=d;_applyNewsLang();}).catch(function(){});
fetch('/api/categories').then(function(r){return r.json();}).then(function(d){_nCatsData=d;}).catch(function(){});

function _nt(k){if(!_nLocales)return '';var l=_nLocales[_nLang]||_nLocales['en']||{};var f=_nLocales['en']||{};return l[k]||f[k]||'';}
function _catName(slug){
  if(!slug)return '';
  var cat=_nCatsData[slug];
  if(cat){var s=cat['slug_'+_nLang];if(s)return s;}
  return slug.replace(/_/g,' ').replace(/-/g,' ');
}
function _applyNewsLang(){
  if(!_nLocales)return;
  document.querySelectorAll('[data-tl]').forEach(function(el){
    var k=el.getAttribute('data-tl');var v=_nt(k);
    if(v){if(el.tagName==='INPUT')el.placeholder=v;else el.textContent=v;}
  });
}
window._nSetLang=function(l){_nLang=l;localStorage.setItem('condo-lang',l);_sc(l);var s=document.getElementById('n-lang-sel');if(s)s.value=l;_applyNewsLang();};

setInterval(function(){
  var d=new Date();
  var el=document.getElementById('n-clock');
  if(el)el.textContent=d.toLocaleDateString('en',{weekday:'short',month:'short',day:'numeric'})+' '+d.toLocaleTimeString('en',{hour12:false});
},1000);

async function nLoadTicker(){
  if(!_nWatchlist.length)return;
  var wrap=document.getElementById('n-ticker-wrap');
  var el=document.getElementById('n-ticker');
  wrap.style.display='block';
  var promises=_nWatchlist.map(function(s){
    return fetch('/api/finance/quote?symbol='+encodeURIComponent(s)).then(function(r){return r.json();}).catch(function(){return null;});
  });
  var results=await Promise.all(promises);
  var quotes=results.filter(function(q){return q&&!q.error;});
  if(!quotes.length){wrap.style.display='none';return;}
  var html='';
  for(var i=0;i<quotes.length;i++){
    var q=quotes[i];
    var cls=q.changePct>=0?'n-up':'n-down';
    var arrow=q.changePct>=0?'+':'';
    html+='<div class="n-tick" onclick="location.href=&apos;/terminal?symbol='+q.symbol+'&apos;"><span class="n-tick-sym">'+q.symbol+'</span><span class="n-tick-price">'+q.price.toFixed(2)+'</span><span class="n-tick-chg '+cls+'">'+arrow+q.changePct.toFixed(2)+'%</span></div>';
  }
  el.innerHTML=html;
}

function nShowSkeleton(){
  var ba=document.getElementById('n-briefing-area');
  ba.innerHTML='<div class="n-hero"><div class="n-skel n-skel-line w40" style="height:10px;margin-bottom:14px;"></div><div class="n-skel n-skel-line w60" style="height:36px;margin-bottom:12px;"></div><div class="n-skel n-skel-line w40" style="height:10px;margin-bottom:28px;"></div><div class="n-skel n-skel-block"></div><div class="n-skel n-skel-line w80"></div><div class="n-skel n-skel-line w60"></div></div>';
  var ca=document.getElementById('n-companies-area');
  ca.innerHTML='<div class="n-companies-heading" style="width:120px;"><div class="n-skel n-skel-line w80"></div></div><div class="n-companies-grid"><div class="n-co-card"><div class="n-skel n-skel-card"></div></div><div class="n-co-card"><div class="n-skel n-skel-card"></div></div></div>';
}

function nShowEmpty(){
  var ba=document.getElementById('n-briefing-area');
  ba.innerHTML='<div class="n-empty"><h3 data-tl="news_empty_title">No Watchlist Yet</h3><p data-tl="news_empty_desc">Add companies to your watchlist in the Terminal to see your personalized market briefing here.</p><a href="/terminal" data-tl="news_go_terminal">Open Terminal</a></div>';
  _applyNewsLang();
}

async function nLoadBriefing(){
  if(!_nWatchlist.length){nShowEmpty();return;}
  nShowSkeleton();
  try{
    var resp=await fetch('/api/news/briefing?symbols='+encodeURIComponent(_nWatchlist.join(',')));
    var data=await resp.json();
    if(data.error){throw new Error(data.error);}
    nRenderBriefing(data);
  }catch(e){
    document.getElementById('n-briefing-area').innerHTML='<div class="n-hero"><h1>Briefing Unavailable</h1><p style="color:#888;margin-top:12px;font-size:16px;">'+e.message+'</p></div>';
  }
}

function nRenderBriefing(data){
  var ba=document.getElementById('n-briefing-area');
  var genTime=data.generated?new Date(data.generated).toLocaleString():'';
  var briefHtml=nMarkdown(data.briefing||'');
  var dateStr=new Date().toLocaleDateString('en',{weekday:'long',year:'numeric',month:'long',day:'numeric'}).toUpperCase();
  ba.innerHTML='<div class="n-hero"><div class="n-hero-label">Editorial</div><h1 data-tl="news_daily_briefing">Daily Briefing</h1><div class="n-hero-dateline">'+dateStr+' &mdash; '+(_nt('news_generated')||'Generated')+' '+genTime+'</div><div class="n-briefing">'+briefHtml+'</div></div>';
  _applyNewsLang();

  var ca=document.getElementById('n-companies-area');
  ca.innerHTML='';
  if(!data.companies||!data.companies.length)return;

  var heading=document.createElement('div');
  heading.className='n-companies-heading';
  heading.textContent='Companies';
  ca.appendChild(heading);

  var grid=document.createElement('div');
  grid.className='n-companies-grid';

  data.companies.forEach(function(c){
    if(!c.price&&!c.summary)return;
    var cls=c.changePct>=0?'n-up':'n-down';
    var arrow=c.changePct>=0?'+':'';
    var sitesHtml='';
    if(c.sites&&c.sites.length){
      sitesHtml='<div class="n-co-sites">';
      c.sites.forEach(function(s){
        var cats=s.categories?s.categories.map(function(sc){return _catName(sc);}).join(', '):'';
        sitesHtml+='<div class="n-co-site"><span class="n-co-site-dot"></span><a href="'+s.url+'" target="_blank">'+(s.title||s.hostname)+'</a><span class="n-co-site-cat">'+cats+'</span></div>';
      });
      sitesHtml+='</div>';
    }
    var card=document.createElement('div');
    card.className='n-co-card';
    card.innerHTML='<div class="n-co-header"><span class="n-co-name-full">'+(c.name||c.symbol)+'</span><span class="n-co-sym">'+c.symbol+'</span></div><div class="n-co-metrics"><span class="n-co-price '+cls+'">'+c.price.toFixed(2)+'</span><span class="n-co-change '+cls+'">'+arrow+c.changePct.toFixed(2)+'%</span>'+(c.currency?'<span class="n-co-currency">'+c.currency+'</span>':'')+(c.exchange?'<span class="n-co-exchange">'+c.exchange+'</span>':'')+'</div>'+(c.summary?'<div class="n-co-summary">'+c.summary+'</div>':'')+'<a class="n-co-terminal" href="/terminal?symbol='+c.symbol+'" data-tl="news_open_in_terminal">Open in Terminal &rarr;</a>'+sitesHtml;
    grid.appendChild(card);
  });
  ca.appendChild(grid);
  _applyNewsLang();
}

async function nLoadSectors(){
  if(!_nWatchlist.length)return;
  var el=document.getElementById('n-sectors');
  el.innerHTML='<div class="n-skel n-skel-line w80"></div><div class="n-skel n-skel-line w60"></div>';
  var promises=_nWatchlist.map(function(s){
    return fetch('/api/finance/quote?symbol='+encodeURIComponent(s)).then(function(r){return r.json();}).catch(function(){return null;});
  });
  var results=await Promise.all(promises);
  var quotes=results.filter(function(q){return q&&!q.error;});
  var groups={};
  quotes.forEach(function(q){
    var key=q.exchange||'Other';
    if(!groups[key])groups[key]=[];
    groups[key].push(q);
  });
  el.innerHTML='';
  Object.keys(groups).forEach(function(exch){
    var div=document.createElement('div');
    div.className='n-sector';
    var tickers='';
    groups[exch].forEach(function(q){
      var cls=q.changePct>=0?'n-up':'n-down';
      tickers+='<span class="n-sector-tag '+cls+'" onclick="location.href=&apos;/terminal?symbol='+q.symbol+'&apos;">'+q.symbol+' '+(q.changePct>=0?'+':'')+q.changePct.toFixed(1)+'%</span>';
    });
    div.innerHTML='<div class="n-sector-name">'+exch+'</div><div class="n-sector-tickers">'+tickers+'</div>';
    el.appendChild(div);
  });
  if(!Object.keys(groups).length){el.innerHTML='<span style="font-size:12px;color:#aaa;" data-tl="news_no_sectors">No data</span>';_applyNewsLang();}
}

async function nLoadTrending(){
  var el=document.getElementById('n-trending');
  try{
    var resp=await fetch('/api/categories');
    var cats=await resp.json();
    var catList=Object.keys(cats).slice(0,12);
    el.innerHTML='';
    catList.forEach(function(slug){
      var a=document.createElement('a');
      a.className='n-sector-tag';
      a.href='/heatmap';
      a.style.cssText='display:inline-block;margin:3px 0;text-decoration:none;';
      a.textContent=_catName(slug);
      el.appendChild(a);
    });
    if(!catList.length)el.innerHTML='<span style="font-size:12px;color:#aaa;font-family:Inter,sans-serif;">No categories</span>';
  }catch(e){el.innerHTML='<span style="font-size:12px;color:#aaa;font-family:Inter,sans-serif;">Error</span>';}
}

async function nLoadSaved(){
  var el=document.getElementById('n-saved-comps');
  try{
    var resp=await fetch('/api/comparisons',{credentials:'include'});
    var data=await resp.json();
    if(data.error||!data.length){el.innerHTML='<span style="font-size:12px;color:#aaa;font-family:Inter,sans-serif;" data-tl="news_no_saved">None yet</span>';_applyNewsLang();return;}
    el.innerHTML='';
    data.slice(0,5).forEach(function(c){
      var a=document.createElement('a');
      a.className='n-qa-link';
      a.href='/compare';
      a.textContent=c.symbols?c.symbols.join(' / '):(c.name||'Comparison');
      a.style.fontSize='12px';
      el.appendChild(a);
    });
  }catch(e){}
}

function nAddTicker(){
  var inp=document.getElementById('n-add-ticker');
  var sym=inp.value.trim().toUpperCase();
  if(!sym)return;
  if(!_nWatchlist.includes(sym)){
    _nWatchlist.push(sym);
    localStorage.setItem('condo-watchlist',JSON.stringify(_nWatchlist));
    inp.value='';
    nLoadTicker();nLoadBriefing();nLoadSectors();
  }else{inp.value='';}
}

function nMarkdown(text){
  if(!text)return '';
  text=text.replace(/^### (.+)$/gm,'<h4>$1</h4>');
  text=text.replace(/^## (.+)$/gm,'<h2>$1</h2>');
  text=text.replace(/^# (.+)$/gm,'<h2>$1</h2>');
  text=text.replace(/\*\*(.+?)\*\*/g,'<strong>$1</strong>');
  text=text.replace(/^[-*] (.+)$/gm,'<li>$1</li>');
  var lines=text.split('\\n');
  var out='',inList=false;
  for(var i=0;i<lines.length;i++){
    var ln=lines[i];
    if(ln.indexOf('<li>')===0){
      if(!inList){out+='<ul>';inList=true;}
      out+=ln;
    }else{
      if(inList){out+='</ul>';inList=false;}
      if(ln.indexOf('<h')===0){out+=ln;}
      else if(ln.trim()){out+='<p>'+ln+'</p>';}
    }
  }
  if(inList)out+='</ul>';
  return out;
}

(function(){
  nLoadTicker();nLoadBriefing();nLoadSectors();nLoadTrending();nLoadSaved();
})();
</script>
</body>
</html>'''



COMPARE_PAGE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>.condo - Compare Sites</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:Inter,-apple-system,'Noto Sans',sans-serif;background:#fafafa;color:#1e1e1e;font-size:13px;min-height:100vh}
''' + navbar_css() + '''

.wrap{max-width:1400px;margin:0 auto;padding:24px 28px}
h2{font-size:16px;font-weight:700;margin-bottom:16px;letter-spacing:-0.02em}

/* Picker */
.picker{position:relative;margin-bottom:24px;max-width:500px}
.picker input{width:100%;padding:10px 14px;border:2px solid #e0e0e0;border-radius:10px;font-size:14px;background:white;outline:none;transition:border-color .2s}
.picker input:focus{border-color:#4f46e5}
.picker .dd{position:absolute;top:100%;left:0;right:0;background:white;border:1px solid #e0e0e0;border-radius:8px;max-height:260px;overflow-y:auto;z-index:50;display:none;box-shadow:0 8px 24px rgba(0,0,0,0.1)}
.picker .dd.open{display:block}
.dd-item{padding:10px 14px;cursor:pointer;display:flex;align-items:center;gap:10px;transition:background .1s}
.dd-item:hover{background:#f3f0ff}
.dd-item .dd-host{font-size:11px;color:#999}
.dd-item .dd-title{font-weight:600;font-size:13px}

.selected-bar{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:20px}
.sel-chip{display:inline-flex;align-items:center;gap:6px;padding:6px 14px;border-radius:20px;font-size:12px;font-weight:600;color:white;animation:chipIn .3s ease}
.sel-chip .x{cursor:pointer;opacity:0.7;font-size:14px;font-weight:900}
.sel-chip .x:hover{opacity:1}
@keyframes chipIn{from{transform:scale(0.7);opacity:0}to{transform:scale(1);opacity:1}}

/* Cards */
.cards{display:flex;gap:16px;flex-wrap:wrap;margin-bottom:32px}
.card{flex:1;min-width:260px;max-width:400px;background:white;border-radius:12px;padding:20px;box-shadow:0 2px 12px rgba(0,0,0,0.06);border:2px solid transparent;animation:cardIn .35s ease}
@keyframes cardIn{from{transform:translateY(16px);opacity:0}to{transform:translateY(0);opacity:1}}
.card-head{display:flex;align-items:center;gap:10px;margin-bottom:14px}
.card-dot{width:12px;height:12px;border-radius:50%;flex-shrink:0}
.card-title{font-size:15px;font-weight:700;letter-spacing:-0.02em}
.card-host{font-size:11px;color:#999}
.card-rating{margin-left:auto;font-size:18px;font-weight:800}

.card-section{margin-bottom:14px}
.card-label{font-size:10px;font-weight:700;color:#999;text-transform:uppercase;letter-spacing:0.06em;margin-bottom:6px}
.bar-row{display:flex;align-items:center;gap:8px;margin-bottom:4px}
.bar-cat{font-size:11px;width:90px;text-align:right;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#555}
.bar-track{flex:1;height:14px;background:#f0f0f0;border-radius:7px;overflow:hidden}
.bar-fill{height:100%;border-radius:7px;transition:width .6s ease}
.bar-val{font-size:10px;color:#999;width:24px}

.kw-list{display:flex;flex-wrap:wrap;gap:4px}
.kw{font-size:10px;padding:2px 8px;border-radius:10px;font-weight:500}
.kw-unique{background:#dcfce7;color:#16a34a}
.kw-shared{background:#dbeafe;color:#2563eb}

.sim-row{display:flex;align-items:center;gap:8px;margin-bottom:4px;font-size:12px}
.sim-label{width:200px;color:#555}
.sim-track{flex:1;height:10px;background:#f0f0f0;border-radius:5px;overflow:hidden}
.sim-fill{height:100%;border-radius:5px;background:linear-gradient(90deg,#818cf8,#6366f1)}
.sim-val{width:40px;text-align:right;font-weight:700;color:#4f46e5}

/* Radar */
.radar-wrap{text-align:center;margin-bottom:32px}
.radar-wrap canvas{background:white;border-radius:12px;box-shadow:0 2px 12px rgba(0,0,0,0.06)}
.radar-legend{display:flex;justify-content:center;gap:16px;margin-top:12px;flex-wrap:wrap}
.radar-legend span{display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:600}
.radar-legend i{width:10px;height:10px;border-radius:50%;display:inline-block}

/* Venn */
.venn-wrap{margin-bottom:32px}
.venn-section{margin-bottom:16px}
.venn-header{font-size:12px;font-weight:700;color:#555;margin-bottom:6px}
.venn-kws{display:flex;flex-wrap:wrap;gap:4px}
.venn-kw{font-size:10px;padding:2px 8px;border-radius:10px;font-weight:500}

/* Save bar */
.save-bar{background:white;border-radius:12px;padding:16px 20px;box-shadow:0 2px 12px rgba(0,0,0,0.06);display:flex;align-items:center;gap:12px;margin-bottom:32px}
.save-bar input{flex:1;padding:8px 12px;border:1px solid #ddd;border-radius:6px;font-size:13px;outline:none}
.save-bar input:focus{border-color:#4f46e5}
.save-bar button{padding:8px 20px;background:#4f46e5;color:white;border:none;border-radius:6px;font-weight:600;cursor:pointer;font-size:13px}
.save-bar button:hover{background:#4338ca}
.save-bar .msg{font-size:12px;color:#16a34a;font-weight:600}

.empty-state{text-align:center;padding:80px 20px;color:#999}
.empty-state h3{font-size:18px;color:#555;margin-bottom:8px}
</style>
</head>
<body>
''' + navbar_html('compare', 'lang-sel', '_setLang(this.value)') + '''
<div class="wrap">
  <h2 id="page-title">Site Comparison</h2>

  <div class="picker">
    <input type="text" id="search-input" placeholder="Search for a site to compare..." autocomplete="off">
    <div class="dd" id="search-dd"></div>
  </div>
  <div class="selected-bar" id="selected-bar"></div>

  <div id="empty-state" class="empty-state">
    <h3>Select 2-4 sites to compare</h3>
    <p>Use the search box above to find and add sites.</p>
  </div>

  <div id="cards-area" class="cards" style="display:none"></div>

  <div id="sim-area" style="display:none;margin-bottom:32px">
    <h2>Similarity Scores</h2>
    <div id="sim-rows"></div>
  </div>

  <div id="radar-area" class="radar-wrap" style="display:none">
    <h2 style="text-align:left">Category Radar</h2>
    <canvas id="radar-canvas" width="400" height="400"></canvas>
    <div class="radar-legend" id="radar-legend"></div>
  </div>

  <div id="venn-area" class="venn-wrap" style="display:none">
    <h2>Keyword Overlap</h2>
    <div id="venn-content"></div>
  </div>

  <div id="save-area" class="save-bar" style="display:none">
    <input type="text" id="save-name" placeholder="Comparison name...">
    <button onclick="saveComparison()">Save Comparison</button>
    <span class="msg" id="save-msg"></span>
  </div>
</div>

<script>
// -- i18n --
function _gc(){var m=document.cookie.match(/(?:^|; )condo-lang=([^;]*)/);return m?m[1]:null;}
var _ck=_gc();var LANG=_ck||localStorage.getItem('condo-lang')||(navigator.language.startsWith('ja')?'ja':navigator.language.startsWith('zh')?'zh':navigator.language.startsWith('fr')?'fr':navigator.language.startsWith('it')?'it':navigator.language.startsWith('de')?'de':navigator.language.startsWith('ko')?'ko':navigator.language.startsWith('es')?'es':'en');if(_ck)localStorage.setItem('condo-lang',_ck);
document.getElementById('lang-sel').value=LANG;
function _setLang(l){document.cookie='condo-lang='+l+';path=/;max-age=31536000';localStorage.setItem('condo-lang',l);location.reload();}

var _catsData={};
function _catName(slug){
  if(!slug)return '';
  var cat=_catsData[slug];
  if(cat){var s=cat['slug_'+LANG];if(s)return s;}
  return slug.replace(/_/g,' ').replace(/-/g,' ');
}

var PALETTE=['#4f46e5','#dc2626','#16a34a','#d97706','#7c3aed','#db2777','#0d9488','#ea580c'];
var PALETTE_LIGHT=['rgba(79,70,229,0.12)','rgba(220,38,38,0.12)','rgba(22,163,74,0.12)','rgba(217,119,6,0.12)'];

var allSites=[];
var selected=[]; // [{hostname,title,url,categories,cat_scores,keywords,rating,color,colorIdx}]

// -- Load data --
(async function(){
  var [dirResp,catResp]=await Promise.all([fetch('/api/directory'),fetch('/api/categories')]);
  var dirData=await dirResp.json();
  allSites=dirData.directory||dirData||[];
  _catsData=await catResp.json();

  // Check URL params for pre-selected hosts
  var params=new URLSearchParams(location.search);
  var hosts=(params.get('hosts')||'').split(',').filter(Boolean);
  // Also support ?sites=url1,url2 (from search page compare button)
  var sitesParam=params.get('sites')||'';
  if(sitesParam){
    decodeURIComponent(sitesParam).split(',').filter(Boolean).forEach(function(u){
      try{var h=new URL(u).hostname;if(h)hosts.push(h);}catch(e){hosts.push(u);}
    });
  }
  // Also support ?pin=hostname
  var pin=params.get('pin')||'';
  if(pin)hosts.push(pin);
  hosts.forEach(function(h){
    var s=allSites.find(function(d){return d.hostname===h||d.url===h;});
    if(s&&selected.length<4)addSite(s);
  });
})();

// -- Search / Autocomplete --
var searchInput=document.getElementById('search-input');
var searchDD=document.getElementById('search-dd');
var debounceTimer=null;

searchInput.addEventListener('input',function(){
  clearTimeout(debounceTimer);
  var q=this.value.trim().toLowerCase();
  if(!q){searchDD.classList.remove('open');return;}
  debounceTimer=setTimeout(function(){
    var matches=allSites.filter(function(s){
      if(selected.some(function(sel){return sel.hostname===s.hostname;}))return false;
      return s.hostname.toLowerCase().indexOf(q)>=0||(s.title||'').toLowerCase().indexOf(q)>=0||
        s.keywords.some(function(k){return k.indexOf(q)>=0;});
    }).slice(0,8);
    if(!matches.length){searchDD.classList.remove('open');return;}
    searchDD.innerHTML=matches.map(function(s){
      return '<div class="dd-item" data-host="'+s.hostname+'">'+
        '<div><div class="dd-title">'+(s.title||s.hostname)+'</div><div class="dd-host">'+s.hostname+'</div></div></div>';
    }).join('');
    searchDD.classList.add('open');
    searchDD.querySelectorAll('.dd-item').forEach(function(el){
      el.addEventListener('click',function(){
        var host=this.dataset.host;
        var site=allSites.find(function(s){return s.hostname===host;});
        if(site)addSite(site);
        searchInput.value='';
        searchDD.classList.remove('open');
      });
    });
  },150);
});

searchInput.addEventListener('keydown',function(e){
  if(e.key==='Escape')searchDD.classList.remove('open');
});
document.addEventListener('click',function(e){
  if(!document.querySelector('.picker').contains(e.target))searchDD.classList.remove('open');
});

// -- Add / Remove sites --
function addSite(site){
  if(selected.length>=4)return;
  if(selected.some(function(s){return s.hostname===site.hostname;}))return;
  var idx=selected.length;
  selected.push(Object.assign({},site,{color:PALETTE[idx],colorIdx:idx}));
  render();
}

function removeSite(hostname){
  selected=selected.filter(function(s){return s.hostname!==hostname;});
  selected.forEach(function(s,i){s.color=PALETTE[i];s.colorIdx=i;});
  render();
}

// -- Render everything --
function render(){
  renderChips();
  if(selected.length<2){
    document.getElementById('empty-state').style.display='block';
    document.getElementById('cards-area').style.display='none';
    document.getElementById('sim-area').style.display='none';
    document.getElementById('radar-area').style.display='none';
    document.getElementById('venn-area').style.display='none';
    document.getElementById('save-area').style.display='none';
    if(selected.length===1){
      document.getElementById('cards-area').style.display='flex';
      renderCards();
    }
    return;
  }
  document.getElementById('empty-state').style.display='none';
  document.getElementById('cards-area').style.display='flex';
  document.getElementById('sim-area').style.display='block';
  document.getElementById('radar-area').style.display='block';
  document.getElementById('venn-area').style.display='block';
  document.getElementById('save-area').style.display='flex';
  renderCards();
  renderSimilarity();
  renderRadar();
  renderVenn();
}

function renderChips(){
  var bar=document.getElementById('selected-bar');
  bar.innerHTML=selected.map(function(s){
    return '<span class="sel-chip" style="background:'+s.color+'">'+
      (s.title||s.hostname)+
      ' <span class="x" onclick="removeSite(\''+s.hostname+'&apos;)">&times;</span></span>';
  }).join('');
}

function renderCards(){
  var area=document.getElementById('cards-area');
  // Compute shared/unique keywords across all selected
  var allKwSets=selected.map(function(s){return new Set(s.keywords);});
  var sharedAll=new Set();
  if(allKwSets.length>=2){
    allKwSets[0].forEach(function(kw){
      if(allKwSets.slice(1).every(function(set){return set.has(kw);}))sharedAll.add(kw);
    });
  }

  // Collect all categories across selected
  var allCats=new Set();
  selected.forEach(function(s){(s.categories||[]).forEach(function(c){allCats.add(c);});});
  var catList=Array.from(allCats).sort();

  area.innerHTML=selected.map(function(s){
    var myKws=new Set(s.keywords);
    var shared=[];var unique=[];
    myKws.forEach(function(kw){
      var inOther=selected.some(function(o){return o.hostname!==s.hostname&&(new Set(o.keywords)).has(kw);});
      if(inOther)shared.push(kw);else unique.push(kw);
    });

    // Category bars
    var bars=catList.map(function(cat){
      var score=(s.cat_scores&&s.cat_scores[cat])||0;
      var pct=score*10;
      return '<div class="bar-row">'+
        '<span class="bar-cat" title="'+cat+'">'+_catName(cat)+'</span>'+
        '<div class="bar-track"><div class="bar-fill" style="width:'+pct+'%;background:'+s.color+'"></div></div>'+
        '<span class="bar-val">'+score.toFixed(1)+'</span></div>';
    }).join('');

    var uniqueHtml=unique.slice(0,15).map(function(k){return '<span class="kw kw-unique">'+k+'</span>';}).join('');
    var sharedHtml=shared.slice(0,15).map(function(k){return '<span class="kw kw-shared">'+k+'</span>';}).join('');
    var ratingColor=s.rating>=7?'#16a34a':s.rating>=4?'#d97706':'#999';

    return '<div class="card" style="border-color:'+s.color+'20">'+
      '<div class="card-head">'+
        '<span class="card-dot" style="background:'+s.color+'"></span>'+
        '<div><div class="card-title">'+(s.title||s.hostname)+'</div>'+
        '<div class="card-host">'+s.hostname+'</div></div>'+
        '<span class="card-rating" style="color:'+ratingColor+'">'+s.rating.toFixed(1)+'</span>'+
      '</div>'+
      '<div class="card-section"><div class="card-label">Category Scores</div>'+bars+'</div>'+
      '<div class="card-section"><div class="card-label">Unique Keywords</div>'+
        '<div class="kw-list">'+uniqueHtml+(unique.length>15?'<span class="kw" style="background:#f0f0f0;color:#999">+'+(unique.length-15)+' more</span>':'')+'</div></div>'+
      '<div class="card-section"><div class="card-label">Shared Keywords</div>'+
        '<div class="kw-list">'+sharedHtml+(shared.length>15?'<span class="kw" style="background:#f0f0f0;color:#999">+'+(shared.length-15)+' more</span>':'')+'</div></div>'+
    '</div>';
  }).join('');
}

// -- Similarity (Jaccard) --
function jaccard(a,b){
  var setA=new Set(a.keywords);var setB=new Set(b.keywords);
  var catsA=new Set(a.categories);var catsB=new Set(b.categories);
  var kwInter=0;setA.forEach(function(k){if(setB.has(k))kwInter++;});
  var kwUnion=new Set([...setA,...setB]).size;
  var catInter=0;catsA.forEach(function(c){if(catsB.has(c))catInter++;});
  var catUnion=new Set([...catsA,...catsB]).size;
  var kwJ=kwUnion?kwInter/kwUnion:0;
  var catJ=catUnion?catInter/catUnion:0;
  return kwJ*0.7+catJ*0.3;
}

function renderSimilarity(){
  var rows=document.getElementById('sim-rows');
  var html=[];
  for(var i=0;i<selected.length;i++){
    for(var j=i+1;j<selected.length;j++){
      var score=jaccard(selected[i],selected[j]);
      var pct=Math.round(score*100);
      html.push('<div class="sim-row">'+
        '<span class="sim-label" style="color:'+selected[i].color+'">'+(selected[i].title||selected[i].hostname)+
        '</span><span style="color:#ccc;margin:0 4px">vs</span>'+
        '<span class="sim-label" style="color:'+selected[j].color+'">'+(selected[j].title||selected[j].hostname)+'</span>'+
        '<div class="sim-track"><div class="sim-fill" style="width:'+pct+'%"></div></div>'+
        '<span class="sim-val">'+pct+'%</span></div>');
    }
  }
  rows.innerHTML=html.join('');
}

// -- Radar Chart (Canvas 2D) --
function renderRadar(){
  var canvas=document.getElementById('radar-canvas');
  var ctx=canvas.getContext('2d');
  var W=400,H=400,cx=W/2,cy=H/2,R=150;
  canvas.width=W;canvas.height=H;
  ctx.clearRect(0,0,W,H);

  // Collect all categories with scores
  var allCats=new Set();
  selected.forEach(function(s){Object.keys(s.cat_scores||{}).forEach(function(c){allCats.add(c);});});
  var cats=Array.from(allCats).sort();
  if(!cats.length)return;
  var n=cats.length;
  var step=Math.PI*2/n;

  // Grid
  ctx.strokeStyle='#e0e0e0';ctx.lineWidth=1;
  for(var ring=1;ring<=5;ring++){
    var r=R*ring/5;
    ctx.beginPath();
    for(var i=0;i<=n;i++){
      var a=-Math.PI/2+i*step;
      var px=cx+r*Math.cos(a),py=cy+r*Math.sin(a);
      i===0?ctx.moveTo(px,py):ctx.lineTo(px,py);
    }
    ctx.closePath();ctx.stroke();
  }

  // Axes + labels
  ctx.strokeStyle='#d0d0d0';ctx.fillStyle='#555';ctx.font='10px Inter,sans-serif';ctx.textAlign='center';ctx.textBaseline='middle';
  cats.forEach(function(cat,i){
    var a=-Math.PI/2+i*step;
    ctx.beginPath();ctx.moveTo(cx,cy);ctx.lineTo(cx+R*Math.cos(a),cy+R*Math.sin(a));ctx.stroke();
    var lx=cx+(R+18)*Math.cos(a),ly=cy+(R+18)*Math.sin(a);
    ctx.fillText(_catName(cat).substring(0,12),lx,ly);
  });

  // Data polygons
  selected.forEach(function(s,si){
    ctx.beginPath();
    ctx.strokeStyle=s.color;ctx.lineWidth=2;
    ctx.fillStyle=s.color.replace(')',',0.12)').replace('rgb','rgba');
    if(s.color.indexOf('#')===0){
      var hex=s.color;
      var rr=parseInt(hex.slice(1,3),16),gg=parseInt(hex.slice(3,5),16),bb=parseInt(hex.slice(5,7),16);
      ctx.fillStyle='rgba('+rr+','+gg+','+bb+',0.12)';
    }
    cats.forEach(function(cat,i){
      var score=(s.cat_scores&&s.cat_scores[cat])||0;
      var val=score/10;
      var a=-Math.PI/2+i*step;
      var px=cx+R*val*Math.cos(a),py=cy+R*val*Math.sin(a);
      i===0?ctx.moveTo(px,py):ctx.lineTo(px,py);
    });
    ctx.closePath();ctx.fill();ctx.stroke();

    // Dots
    ctx.fillStyle=s.color;
    cats.forEach(function(cat,i){
      var score=(s.cat_scores&&s.cat_scores[cat])||0;
      var val=score/10;
      var a=-Math.PI/2+i*step;
      var px=cx+R*val*Math.cos(a),py=cy+R*val*Math.sin(a);
      ctx.beginPath();ctx.arc(px,py,3,0,Math.PI*2);ctx.fill();
    });
  });

  // Legend
  var legend=document.getElementById('radar-legend');
  legend.innerHTML=selected.map(function(s){
    return '<span><i style="background:'+s.color+'"></i>'+(s.title||s.hostname)+'</span>';
  }).join('');
}

// -- Venn-style keyword overlap --
function renderVenn(){
  var content=document.getElementById('venn-content');
  var html=[];

  // Shared by ALL
  if(selected.length>=2){
    var sets=selected.map(function(s){return new Set(s.keywords);});
    var sharedAll=[];
    sets[0].forEach(function(kw){
      if(sets.slice(1).every(function(set){return set.has(kw);}))sharedAll.push(kw);
    });
    if(sharedAll.length){
      html.push('<div class="venn-section"><div class="venn-header">Shared by all '+selected.length+' sites ('+sharedAll.length+')</div>'+
        '<div class="venn-kws">'+sharedAll.sort().map(function(k){return '<span class="venn-kw" style="background:#dbeafe;color:#2563eb">'+k+'</span>';}).join('')+'</div></div>');
    }
  }

  // Pairwise shared (excluding those in ALL)
  var allShared=new Set();
  if(selected.length>=2){
    var sets2=selected.map(function(s){return new Set(s.keywords);});
    sets2[0].forEach(function(kw){if(sets2.slice(1).every(function(set){return set.has(kw);}))allShared.add(kw);});
  }
  for(var i=0;i<selected.length;i++){
    for(var j=i+1;j<selected.length;j++){
      var sA=new Set(selected[i].keywords);var sB=new Set(selected[j].keywords);
      var pair=[];
      sA.forEach(function(kw){if(sB.has(kw)&&!allShared.has(kw))pair.push(kw);});
      if(pair.length){
        html.push('<div class="venn-section"><div class="venn-header">'+
          '<span style="color:'+selected[i].color+'">'+(selected[i].title||selected[i].hostname)+'</span>'+
          ' &cap; <span style="color:'+selected[j].color+'">'+(selected[j].title||selected[j].hostname)+'</span>'+
          ' ('+pair.length+')</div>'+
          '<div class="venn-kws">'+pair.sort().map(function(k){return '<span class="venn-kw" style="background:#ede9fe;color:#7c3aed">'+k+'</span>';}).join('')+'</div></div>');
      }
    }
  }

  // Unique to each site
  selected.forEach(function(s){
    var myKws=new Set(s.keywords);
    var unique=[];
    myKws.forEach(function(kw){
      var inOther=selected.some(function(o){return o.hostname!==s.hostname&&(new Set(o.keywords)).has(kw);});
      if(!inOther)unique.push(kw);
    });
    if(unique.length){
      html.push('<div class="venn-section"><div class="venn-header">'+
        'Unique to <span style="color:'+s.color+'">'+(s.title||s.hostname)+'</span>'+
        ' ('+unique.length+')</div>'+
        '<div class="venn-kws">'+unique.sort().slice(0,30).map(function(k){return '<span class="venn-kw" style="background:'+s.color+'15;color:'+s.color+'">'+k+'</span>';}).join('')+
        (unique.length>30?'<span class="venn-kw" style="background:#f0f0f0;color:#999">+'+(unique.length-30)+' more</span>':'')+
        '</div></div>');
    }
  });

  content.innerHTML=html.join('')||'<p style="color:#999">No keyword data to display.</p>';
}

// -- Save Comparison --
async function saveComparison(){
  var name=document.getElementById('save-name').value.trim();
  if(!name){document.getElementById('save-msg').textContent='Enter a name';return;}
  var hosts=selected.map(function(s){return s.hostname;});
  try{
    var resp=await fetch('/api/comparisons/save',{
      method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',
      body:JSON.stringify({name:name,pinned_hosts:hosts,interval_days:49})
    });
    var data=await resp.json();
    if(data.ok){
      document.getElementById('save-msg').textContent='Saved!';
      document.getElementById('save-name').value='';
      setTimeout(function(){document.getElementById('save-msg').textContent='';},3000);
    }else{
      document.getElementById('save-msg').textContent=data.error||'Error';
      document.getElementById('save-msg').style.color='#dc2626';
    }
  }catch(e){
    document.getElementById('save-msg').textContent='Login required';
    document.getElementById('save-msg').style.color='#dc2626';
  }
}
</script>
</body>
</html>'''

PROFILE_PAGE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>.condo - Profile</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Noto+Sans+Mono:wght@700;900&display=swap');
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:Inter,sans-serif;background:#f3f3f3;color:#333;min-height:100vh}

''' + navbar_css() + '''
.condo-nav .cn-links a.cn-active{color:#fff;background:rgba(255,255,255,0.1)}

.hero{background:#171717;padding:32px 0 28px;}
.hero-inner{max-width:1100px;margin:0 auto;padding:0 28px;}
.hero-name{font-size:26px;font-weight:800;letter-spacing:-0.03em;color:white;}
.hero-meta{font-size:13px;color:#666;margin-top:4px;display:flex;align-items:center;gap:12px;}
.hero-badge{display:inline-block;padding:3px 10px;border-radius:12px;font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:0.05em;background:rgba(255,255,255,0.08);color:#888;}

.container{max-width:1100px;margin:0 auto;padding:28px 28px 40px;display:flex;gap:28px;align-items:flex-start;}
.col-left{flex:1;min-width:0;}
.col-right{width:460px;flex-shrink:0;position:sticky;top:20px;}
.bubble-map{width:100%;height:520px;background:#f3f3f3;border-radius:16px;border:1px solid #e5e5e5;position:relative;overflow:hidden;}
.bubble-map canvas{position:absolute;top:0;left:0;width:100%;height:100%;}
.bubble-map .cat-node{position:absolute;border-radius:50%;display:flex;flex-direction:column;align-items:center;justify-content:center;cursor:default;z-index:2;text-align:center;transition:transform .25s ease,box-shadow .25s ease;}
.bubble-map .cat-node{cursor:pointer;}
.bubble-map .cat-node:hover{transform:scale(1.12);box-shadow:0 8px 28px rgba(0,0,0,0.15);z-index:10;}
.bubble-map .cn-icon{line-height:0;margin-bottom:2px;}
.bubble-map .cn-name{font-size:10px;font-weight:700;max-width:90%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
@media(max-width:800px){.container{flex-direction:column;}.col-right{width:100%;position:static;}}

.section{margin-bottom:28px;}
.section-label{font-size:11px;font-weight:700;color:#999;text-transform:uppercase;letter-spacing:0.06em;margin-bottom:10px;}

.pill{display:inline-flex;align-items:center;padding:6px 16px;border-radius:20px;font-size:12px;font-weight:600;margin:3px;cursor:pointer;transition:all .25s cubic-bezier(.34,1.56,.64,1);border:1.5px solid transparent;user-select:none;}
.pill.active{color:white;transform:scale(1.02);}
.pill.inactive{background:white;color:#888;border-color:#ddd;}
.pill.inactive:hover{border-color:#999;color:#555;transform:scale(1.04);}

.freq-row{display:inline-flex;gap:0;background:white;border-radius:10px;padding:3px;border:1px solid #e0e0e0;}
.freq-opt{padding:7px 20px;border-radius:8px;font-size:12px;font-weight:600;cursor:pointer;color:#999;transition:all .2s;}
.freq-opt.active{background:#171717;color:white;}
.freq-opt:hover:not(.active){color:#333;}

.rec-section{margin-bottom:24px;}
.rec-header{display:flex;align-items:center;gap:10px;margin-bottom:10px;}
.rec-badge{font-family:'Noto Sans Mono',monospace;font-size:11px;font-weight:900;color:white;padding:4px 10px;border-radius:8px;}
.rec-title{font-size:15px;font-weight:700;letter-spacing:-0.02em;}
.rec-count{font-size:11px;color:#bbb;margin-left:auto;}

.site-row{display:flex;align-items:center;gap:12px;padding:10px 14px;border-radius:10px;margin-bottom:2px;background:white;transition:transform .15s;}
.site-row:hover{transform:translateX(4px);}
.site-num{width:18px;font-size:11px;font-weight:700;color:#ccc;flex-shrink:0;}
.site-badge{flex-shrink:0;font-family:'Noto Sans Mono',monospace;font-size:9px;font-weight:900;color:white;padding:3px 8px;border-radius:6px;}
.site-info{flex:1;min-width:0;}
.site-title{font-size:13px;font-weight:600;color:#171717;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
.site-host{font-size:11px;color:#999;}

.empty{color:#bbb;font-size:13px;padding:12px 0;}

.divider{height:1px;background:#e5e5e5;margin:24px 0;}

.fin-card{background:white;border-radius:10px;padding:14px 16px;margin-bottom:8px;display:flex;align-items:center;gap:14px;transition:transform .15s;cursor:pointer;}
.fin-card:hover{transform:translateX(4px);}
.fin-ticker{font-family:'Noto Sans Mono',monospace;font-size:14px;font-weight:900;color:#171717;width:50px;}
.fin-info{flex:1;min-width:0;}
.fin-name{font-size:12px;color:#888;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
.fin-host{font-size:10px;color:#bbb;}
.fin-price{text-align:right;}
.fin-price-val{font-family:'Noto Sans Mono',monospace;font-size:15px;font-weight:800;}
.fin-change{font-size:11px;font-weight:700;}
.fin-up{color:#00d475;}.fin-down{color:#ff3b3b;}
.fin-compare{background:#0a0a0a;border-radius:10px;padding:16px;margin-top:12px;}
.fin-compare-title{font-family:'Noto Sans Mono',monospace;font-size:11px;color:#ff8c00;margin-bottom:10px;font-weight:700;}
.fin-chart-small{height:60px;position:relative;}
.fin-chart-small canvas{width:100%;height:100%;}
.logout-link{color:#ef4444;font-size:13px;font-weight:600;cursor:pointer;border:none;background:none;padding:0;transition:opacity .15s;}
.logout-link:hover{opacity:0.7;}

.saved-toast{position:fixed;bottom:24px;left:50%;transform:translateX(-50%) translateY(60px);background:#171717;color:white;padding:10px 24px;border-radius:10px;font-size:13px;font-weight:600;transition:transform .3s cubic-bezier(.34,1.56,.64,1);z-index:100;pointer-events:none;}
.saved-toast.show{transform:translateX(-50%) translateY(0);}

.sc-card{background:white;border-radius:10px;padding:14px 16px;margin-bottom:8px;border:1px solid #eee;transition:box-shadow .15s;}
.sc-card:hover{box-shadow:0 2px 12px rgba(0,0,0,0.06);}
.sc-name{font-size:14px;font-weight:700;color:#171717;}
.sc-meta{font-size:11px;color:#999;margin-top:2px;}
.sc-hosts{display:flex;flex-wrap:wrap;gap:4px;margin-top:8px;}
.sc-host{font-family:'Noto Sans Mono',monospace;font-size:10px;font-weight:700;padding:3px 8px;border-radius:10px;background:#f3f3f3;color:#555;}
.sc-actions{display:flex;align-items:center;gap:6px;margin-top:10px;flex-wrap:wrap;}
.sc-btn{font-size:11px;font-weight:600;padding:5px 12px;border-radius:8px;border:none;cursor:pointer;text-decoration:none;transition:opacity .15s;}
.sc-btn:hover{opacity:0.8;}
.sc-btn-view{background:#dbeafe;color:#2563eb;}
.sc-btn-snap{background:#dcfce7;color:#16a34a;}
.sc-btn-del{background:#fef2f2;color:#ef4444;}
.sc-interval{font-size:11px;color:#888;display:flex;align-items:center;gap:4px;margin-left:auto;}
.sc-interval select{font-size:11px;border:1px solid #ddd;border-radius:6px;padding:2px 6px;color:#555;background:white;}
.sc-history{margin-top:10px;border-top:1px solid #f0f0f0;padding-top:8px;display:none;}
.sc-snap-row{display:flex;align-items:center;gap:8px;padding:4px 0;font-size:11px;color:#888;}
.sc-snap-date{font-family:'Noto Sans Mono',monospace;font-weight:600;color:#555;}
.sc-toggle{font-size:11px;color:#7c3aed;cursor:pointer;background:none;border:none;font-weight:600;}
.sc-empty{text-align:center;padding:30px;color:#aaa;font-size:13px;}

.nt-card{padding:12px 14px;margin-bottom:6px;border-radius:8px;border-left:3px solid #ddd;background:white;transition:opacity .2s;}
.nt-card.unread{border-left-color:#2563eb;background:#f8faff;}
.nt-card.read{opacity:0.6;}
.nt-type{font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:0.05em;}
.nt-type-trend{color:#d97706;}
.nt-type-match{color:#16a34a;}
.nt-msg{font-size:13px;color:#333;margin-top:2px;}
.nt-time{font-size:10px;color:#bbb;margin-top:4px;}
.nt-empty{text-align:center;padding:30px;color:#aaa;font-size:13px;}
</style>
</head>
<body>
''' + navbar_html('profile', 'p-lang-sel', "document.cookie='condo-lang='+this.value+';path=/;max-age=31536000';localStorage.setItem('condo-lang',this.value);location.reload()") + '''
<div class="hero">
  <div class="hero-inner">
    <div class="hero-name" id="hero-name">Loading...</div>
    <div class="hero-meta">
      <span id="hero-email"></span>
      <span class="hero-badge" id="hero-role"></span>
    </div>
  </div>
</div>
<div class="container">
  <div class="col-left">
    <div class="section">
      <div class="section-label" id="p-lbl-interests">Your Interests</div>
      <div id="interest-selected" style="margin-bottom:10px;"></div>
      <div style="position:relative;">
        <input type="text" id="interest-search" placeholder="Search categories..." autocomplete="off"
          style="width:100%;max-width:320px;padding:8px 14px;border:1.5px solid #ddd;border-radius:10px;font-size:13px;background:white;color:#333;outline:none;transition:border-color .2s;"
          onfocus="this.style.borderColor='#171717'" onblur="setTimeout(function(){document.getElementById('interest-dropdown').style.display='none';},200);this.style.borderColor='#ddd';"
          oninput="filterInterests(this.value)">
        <div id="interest-dropdown" style="display:none;position:absolute;top:100%;left:0;width:320px;max-height:200px;overflow-y:auto;background:white;border:1px solid #ddd;border-radius:10px;margin-top:4px;box-shadow:0 8px 24px rgba(0,0,0,0.1);z-index:10;"></div>
      </div>
    </div>

    <div class="section">
      <div class="section-label" id="p-lbl-digest">Email Digest</div>
      <div class="freq-row" id="freq-pills"></div>
    </div>

    <div class="divider"></div>

    <div id="recs-container"></div>

    <div class="divider"></div>

    <div class="section" id="finance-section" style="display:none;">
      <div class="section-label"><span id="p-lbl-finance">Financial Insights</span> <a href="/terminal" style="font-size:10px;color:#ff8c00;text-decoration:none;text-transform:none;letter-spacing:0;margin-left:8px;" id="p-lbl-open-term">open terminal</a></div>
      <div id="finance-matches"></div>
    </div>

    <div class="divider"></div>

    <div class="section" id="saved-section">
      <div class="section-label" id="p-lbl-saved">Saved Comparisons</div>
      <div id="saved-list" style="margin-top:8px;">
        <div style="color:#aaa;font-size:13px;">Loading...</div>
      </div>
    </div>

    <div class="divider"></div>

    <div class="section" id="notif-section">
      <div class="section-label" style="display:flex;align-items:center;justify-content:space-between;">
        <span id="p-lbl-notif">Notifications</span>
        <button onclick="markAllRead()" id="p-btn-mark-all" style="font-size:11px;color:#2563eb;background:none;border:none;cursor:pointer;font-weight:600;">Mark all read</button>
      </div>
      <div id="notif-list" style="margin-top:8px;">
        <div style="color:#aaa;font-size:13px;">Loading...</div>
      </div>
    </div>

    <div class="divider"></div>
    <button class="logout-link" onclick="doLogout()" id="p-btn-logout">Log out</button>
  </div>

  <div class="col-right">
    <div class="bubble-map" id="profile-bubbles">
      <canvas id="profile-bubble-canvas"></canvas>
    </div>
  </div>
</div>
<div class="saved-toast" id="toast">Saved</div>
<script>
// i18n
function _gc(){var m=document.cookie.match(/(?:^|; )condo-lang=([^;]*)/);return m?m[1]:null;}
function _sc(l){document.cookie='condo-lang='+l+';path=/;max-age=31536000;SameSite=Lax';}
var _pCk=_gc();var _pLang=_pCk||localStorage.getItem('condo-lang')||(navigator.language.startsWith('ja')?'ja':navigator.language.startsWith('zh')?'zh':navigator.language.startsWith('fr')?'fr':navigator.language.startsWith('it')?'it':navigator.language.startsWith('de')?'de':navigator.language.startsWith('ko')?'ko':navigator.language.startsWith('es')?'es':'en');
if(_pCk)localStorage.setItem('condo-lang',_pCk);
var _pL=null;
fetch('/api/locales').then(function(r){return r.json();}).then(function(d){_pL=d;_applyProfileLang();}).catch(function(){});
function _pt(k){if(!_pL)return '';var l=_pL[_pLang]||_pL['en']||{};var f=_pL['en']||{};return l[k]||f[k]||'';}
function _applyProfileLang(){
  if(!_pL)return;
  var m={'p-lbl-interests':'profile_interests','p-lbl-digest':'profile_email_digest',
    'p-lbl-finance':'profile_financial','p-lbl-open-term':'profile_open_terminal',
    'p-lbl-saved':'profile_saved','p-lbl-notif':'profile_notifications',
    'p-btn-mark-all':'profile_mark_all','p-btn-logout':'profile_logout'};
  for(var id in m){var el=document.getElementById(id);if(el){var v=_pt(m[id]);if(v)el.textContent=v;}}
  var s=document.getElementById('interest-search');if(s)s.placeholder=_pt('profile_search_cats')||s.placeholder;
}

var _colors=[
  ['#ffe0e0','#dc2626'],['#dbeafe','#2563eb'],['#dcfce7','#16a34a'],
  ['#fef3c7','#d97706'],['#ede9fe','#7c3aed'],['#fce7f3','#db2777'],
  ['#ccfbf1','#0d9488'],['#fff7ed','#ea580c'],
];
var _profile=null;
var _allCats=[];
var _allCatsData={};
var _selectedInterests=[];
var _selectedFreq='weekly';
var _saveTimer=null;
function _pCatName(slug){
  if(!slug)return '';
  var cat=_allCatsData[slug];
  if(cat){
    var _s=cat['slug_'+_pLang];if(_s)return _s;
  }
  return slug.replace(/_/g,' ').replace(/-/g,' ');
}

function showToast(msg){
  var t=document.getElementById('toast');
  t.textContent=msg;t.classList.add('show');
  setTimeout(function(){t.classList.remove('show');},1800);
}

function autoSave(){
  clearTimeout(_saveTimer);
  _saveTimer=setTimeout(async function(){
    var resp=await fetch('/api/profile',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',
      body:JSON.stringify({email:_profile.email,interests:_selectedInterests,email_freq:_selectedFreq})});
    var d=await resp.json();
    if(d.ok){showToast('Saved');loadRecs();renderProfileBubbles();}
  },400);
}

var _profileAnimId=null;
function renderProfileBubbles(){
  var map=document.getElementById('profile-bubbles');
  if(!map)return;
  if(_profileAnimId){cancelAnimationFrame(_profileAnimId);_profileAnimId=null;}
  map.querySelectorAll('.cat-node').forEach(function(n){n.remove();});
  if(!_selectedInterests.length){
    map.innerHTML='<canvas id="profile-bubble-canvas"></canvas><div style="display:flex;align-items:center;justify-content:center;height:100%;color:#bbb;font-size:13px;">Add interests to see them here</div>';
    return;
  }
  var canvas=document.getElementById('profile-bubble-canvas');
  if(!canvas){canvas=document.createElement('canvas');canvas.id='profile-bubble-canvas';map.insertBefore(canvas,map.firstChild);}
  var W=map.offsetWidth,H=map.offsetHeight;
  canvas.width=W;canvas.height=H;

  var nodes=[];
  _selectedInterests.forEach(function(slug,i){
    var ci=_allCats.indexOf(slug);
    var col=_colors[(ci>=0?ci:i)%_colors.length];
    var r=42+Math.random()*20;
    var pad=r+10;
    var x=pad+Math.random()*(W-2*pad);
    var y=pad+Math.random()*(H-2*pad);
    var abbr=slug.replace(/-/g,'').replace(/_/g,'').substring(0,3);

    var node=document.createElement('div');
    node.className='cat-node';
    node.style.cssText='width:'+(r*2)+'px;height:'+(r*2)+'px;left:'+(x-r)+'px;top:'+(y-r)+'px;background:'+col[0]+'cc;border:1.5px solid '+col[1]+'30;box-shadow:0 2px 12px '+col[1]+'20;';

    var ic=document.createElement('div');
    ic.className='cn-icon';
    var sv=document.createElementNS('http://www.w3.org/2000/svg','svg');
    sv.setAttribute('viewBox','0 0 40 24');sv.setAttribute('width',Math.min(r*0.9,36));sv.setAttribute('height',Math.min(r*0.55,22));
    var re=document.createElementNS('http://www.w3.org/2000/svg','rect');
    re.setAttribute('width','40');re.setAttribute('height','24');re.setAttribute('rx','5');re.setAttribute('fill',col[1]);
    var tx=document.createElementNS('http://www.w3.org/2000/svg','text');
    tx.setAttribute('x','20');tx.setAttribute('y','17');tx.setAttribute('text-anchor','middle');
    tx.setAttribute('font-family','Noto Sans Mono,Consolas,monospace');
    tx.setAttribute('font-size','12');tx.setAttribute('font-weight','800');tx.setAttribute('fill','white');
    tx.textContent='.'+abbr;
    sv.appendChild(re);sv.appendChild(tx);ic.appendChild(sv);node.appendChild(ic);

    var nm=document.createElement('div');
    nm.className='cn-name';nm.style.color=col[1];
    nm.textContent=_pCatName(slug);
    node.appendChild(nm);

    node.onclick=(function(s){return function(){
      // Scroll to that category's recommendation section
      var secs=document.querySelectorAll('.rec-section');
      for(var j=0;j<secs.length;j++){
        if(secs[j].querySelector('.rec-title')&&secs[j].querySelector('.rec-title').textContent.trim()===_pCatName(s)){
          secs[j].scrollIntoView({behavior:'smooth',block:'center'});
          break;
        }
      }
    };})(slug);

    map.appendChild(node);
    nodes.push({x:x,y:y,r:r,el:node,seed:i});
  });

  // Noise-based float
  function noise(t,seed){
    return Math.sin(t*0.31+seed*7.13)*0.5+Math.sin(t*0.17+seed*3.71)*0.3+Math.sin(t*0.53+seed*11.3)*0.15+Math.sin(t*0.07+seed*1.97)*0.4;
  }
  var time=Math.random()*100;
  function tick(){
    time+=0.008;
    nodes.forEach(function(n){
      var dx=noise(time,n.seed)*14;
      var dy=noise(time+100,n.seed+50)*16;
      var nx=n.x+dx,ny=n.y+dy;
      if(nx-n.r<0)nx=n.r;if(nx+n.r>W)nx=W-n.r;
      if(ny-n.r<0)ny=n.r;if(ny+n.r>H)ny=H-n.r;
      n.el.style.left=(nx-n.r)+'px';
      n.el.style.top=(ny-n.r)+'px';
    });
    requestAnimationFrame(tick);
  }
  tick();

  var ctx=canvas.getContext('2d');
  ctx.clearRect(0,0,W,H);
}

function renderSelectedInterests(){
  var el=document.getElementById('interest-selected');
  el.innerHTML='';
  _selectedInterests.forEach(function(slug){
    var i=_allCats.indexOf(slug);
    var col=_colors[(i>=0?i:0)%_colors.length];
    var pill=document.createElement('span');
    pill.className='pill active';
    pill.style.background=col[1];
    pill.style.borderColor=col[1];
    var xBtn=document.createElement('span');
    xBtn.style.cssText='margin-left:6px;opacity:0.7;cursor:pointer;font-size:11px;';
    xBtn.textContent='x';
    xBtn.onmousedown=function(e){e.preventDefault();removeInterest(slug);};
    pill.textContent=_pCatName(slug)+' ';
    pill.appendChild(xBtn);
    el.appendChild(pill);
  });
  if(!_selectedInterests.length){
    el.innerHTML='<span style="font-size:12px;color:#aaa;">No interests selected yet. Search below to add some.</span>';
  }
}

function removeInterest(slug){
  var idx=_selectedInterests.indexOf(slug);
  if(idx>=0)_selectedInterests.splice(idx,1);
  renderSelectedInterests();
  autoSave();
}

function addInterest(slug){
  if(_selectedInterests.indexOf(slug)<0){
    _selectedInterests.push(slug);
    renderSelectedInterests();
    autoSave();
  }
  document.getElementById('interest-search').value='';
  document.getElementById('interest-dropdown').style.display='none';
}

function filterInterests(query){
  var dd=document.getElementById('interest-dropdown');
  if(!query){dd.style.display='none';return;}
  var q=query.toLowerCase();
  var matches=_allCats.filter(function(slug){
    return slug.toLowerCase().indexOf(q)>=0 && _selectedInterests.indexOf(slug)<0;
  });
  if(!matches.length){dd.style.display='none';return;}
  dd.style.display='block';
  dd.innerHTML='';
  matches.slice(0,8).forEach(function(slug,mi){
    var i=_allCats.indexOf(slug);
    var col=_colors[(i>=0?i:0)%_colors.length];
    var opt=document.createElement('div');
    opt.style.cssText='padding:8px 14px;cursor:pointer;font-size:13px;display:flex;align-items:center;gap:8px;transition:background .1s;';
    opt.onmouseenter=function(){this.style.background='#f5f5f5';};
    opt.onmouseleave=function(){this.style.background='';};
    opt.innerHTML='<span style="width:8px;height:8px;border-radius:50%;background:'+col[1]+';flex-shrink:0;"></span>'+_pCatName(slug);
    opt.onmousedown=function(e){e.preventDefault();addInterest(slug);};
    dd.appendChild(opt);
  });
}

async function loadFinanceMatches(){
  try{
    var resp=await fetch('/api/finance/match-sites',{credentials:'include'});
    var matches=await resp.json();
    var sec=document.getElementById('finance-section');
    var el=document.getElementById('finance-matches');
    if(!matches.length||matches.error){sec.style.display='none';return;}
    sec.style.display='block';
    el.innerHTML='';
    matches.forEach(function(q){
      var cls=q.changePct>=0?'fin-up':'fin-down';
      var arrow=q.changePct>=0?'+':'';
      var card=document.createElement('div');
      card.className='fin-card';
      card.onclick=function(){window.open('/terminal','_blank');};
      card.innerHTML=
        '<div class="fin-ticker">'+q.symbol+'</div>'+
        '<div class="fin-info"><div class="fin-name">'+q.name+'</div><div class="fin-host">'+q.matched_host+'</div></div>'+
        '<div class="fin-price"><div class="fin-price-val">'+q.price.toFixed(2)+'</div>'+
        '<div class="fin-change '+cls+'">'+arrow+q.changePct.toFixed(2)+'%</div></div>';
      el.appendChild(card);
    });
    // Link to compare in terminal
    if(matches.length>=2){
      var link=document.createElement('a');
      link.href='/terminal';
      link.style.cssText='display:block;text-align:center;font-size:11px;color:#ff8c00;margin-top:8px;text-decoration:none;';
      link.textContent='Compare '+matches.length+' tickers in terminal';
      link.onmouseenter=function(){this.style.textDecoration='underline';};
      link.onmouseleave=function(){this.style.textDecoration='none';};
      el.appendChild(link);
    }
  }catch(e){}
}

async function loadProfile(){
  var [profResp,catResp]=await Promise.all([
    fetch('/api/profile',{credentials:'include'}),
    fetch('/api/categories')
  ]);
  _profile=await profResp.json();
  var _catData=await catResp.json();
  _allCatsData=_catData;
  _allCats=Object.keys(_catData);
  _selectedInterests=_profile.interests||[];
  _selectedFreq=_profile.email_freq||'weekly';

  // Hero
  document.getElementById('hero-name').textContent=_profile.username;
  document.getElementById('hero-email').textContent=_profile.email||'No email';
  var rb=document.getElementById('hero-role');
  rb.textContent=_profile.role;
  rb.style.background=_profile.role==='admin'?'rgba(139,92,246,0.3)':'rgba(255,255,255,0.12)';

  renderSelectedInterests();
  renderProfileBubbles();
  document.getElementById('interest-search').value='';
  loadFinanceMatches();

  // Frequency
  var fel=document.getElementById('freq-pills');
  fel.innerHTML='';
  ['daily','weekly','monthly'].forEach(function(f){
    var fp=document.createElement('div');
    fp.className='freq-opt'+(f===_selectedFreq?' active':'');
    fp.textContent=_pt('profile_'+f)||(f.charAt(0).toUpperCase()+f.slice(1));
    fp.onclick=function(){
      _selectedFreq=f;
      fel.querySelectorAll('.freq-opt').forEach(function(p){p.classList.remove('active');});
      this.classList.add('active');
      autoSave();
    };
    fel.appendChild(fp);
  });

  loadRecs();
}

async function loadRecs(){
  var resp=await fetch('/api/profile',{credentials:'include'});
  var data=await resp.json();
  var recs=data.recommendations||{};
  var rc=document.getElementById('recs-container');
  rc.innerHTML='';

  Object.keys(recs).forEach(function(cat,ci){
    var sites=recs[cat];
    var idx=_allCats.indexOf(cat);
    var col=_colors[(idx>=0?idx:ci)%_colors.length];

    var sec=document.createElement('div');
    sec.className='rec-section';

    var hdr=document.createElement('div');
    hdr.className='rec-header';
    var abbr=cat.replace(/-/g,'').replace(/_/g,'').substring(0,3);
    hdr.innerHTML='<span class="rec-badge" style="background:'+col[1]+';">.'+abbr+'</span>'+
      '<span class="rec-title" style="color:'+col[1]+';">'+_pCatName(cat)+'</span>'+
      '<span class="rec-count">'+sites.length+' site'+(sites.length!==1?'s':'')+'</span>';
    sec.appendChild(hdr);

    if(!sites.length){
      var empty=document.createElement('div');
      empty.className='empty';
      empty.textContent='No sites found yet. Check back later.';
      sec.appendChild(empty);
    }else{
      sites.forEach(function(s,si){
        var row=document.createElement('div');
        row.className='site-row';
        var sAbbr=(s.hostname||'').replace(/\./g,'').substring(0,3);
        row.innerHTML='<span class="site-num">'+(si+1)+'</span>'+
          '<span class="site-badge" style="background:'+col[1]+';">.'+sAbbr+'</span>'+
          '<div class="site-info"><div class="site-title">'+(s.title||s.hostname)+'</div>'+
          '<div class="site-host">'+(s.hostname||'')+'</div></div>';
        sec.appendChild(row);
      });
    }
    rc.appendChild(sec);
  });
}

async function doLogout(){
  await fetch('/api/auth/logout',{method:'POST',credentials:'include'});
  window.location.href='/login';
}

// -- Saved Comparisons -------------------------------------
async function loadSaved(){
  var el=document.getElementById('saved-list');
  try{
    var resp=await fetch('/api/comparisons',{credentials:'include'});
    var comps=await resp.json();
    if(!comps.length){el.innerHTML='<div class="sc-empty">No saved comparisons yet.<br>Pin sites on the <a href="http://localhost:8090/yacysearch.html" style="color:#2563eb;">search page</a> and save them.</div>';return;}
    el.innerHTML=comps.map(function(c,i){
      var hosts=Array.isArray(c.pinned_hosts)?c.pinned_hosts:JSON.parse(c.pinned_hosts||'[]');
      var created=new Date(c.created_at).toLocaleDateString();
      var snapCount=c.snapshot_count||0;
      var interval=c.interval_days||49;
      return '<div class="sc-card" id="sc-'+c.id+'">'+
        '<div style="display:flex;align-items:center;justify-content:space-between;">'+
          '<div class="sc-name">'+c.name+'</div>'+
          '<button class="sc-toggle" onclick="toggleHistory('+c.id+')">history</button>'+
        '</div>'+
        '<div class="sc-meta">Created '+created+' &middot; '+snapCount+' snapshot'+(snapCount!==1?'s':'')+'</div>'+
        '<div class="sc-hosts">'+hosts.map(function(h){return '<span class="sc-host">'+h+'</span>';}).join('')+'</div>'+
        '<div class="sc-actions">'+
          '<a href="http://localhost:8090/yacysearch.html?pin='+encodeURIComponent(hosts.join(','))+'" class="sc-btn sc-btn-view">View in Search</a>'+
          '<button class="sc-btn sc-btn-snap" onclick="takeSnapshot('+c.id+')">Snapshot</button>'+
          '<button class="sc-btn sc-btn-del" onclick="deleteComparison('+c.id+')">Delete</button>'+
          '<div class="sc-interval"><span>Every</span>'+
            '<select onchange="updateInterval('+c.id+',this.value)">'+
              '<option value="7"'+(interval===7?' selected':'')+'>week</option>'+
              '<option value="14"'+(interval===14?' selected':'')+'>2 weeks</option>'+
              '<option value="30"'+(interval===30?' selected':'')+'>month</option>'+
              '<option value="49"'+(interval===49?' selected':'')+'>7 weeks</option>'+
              '<option value="90"'+(interval===90?' selected':'')+'>quarter</option>'+
            '</select>'+
          '</div>'+
        '</div>'+
        '<div class="sc-history" id="sc-hist-'+c.id+'"></div>'+
      '</div>';
    }).join('');
  }catch(e){el.innerHTML='<div class="sc-empty">Error loading comparisons.</div>';}
}

async function toggleHistory(id){
  var el=document.getElementById('sc-hist-'+id);
  if(el.style.display==='block'){el.style.display='none';return;}
  el.style.display='block';
  el.innerHTML='<div style="color:#aaa;font-size:11px;">Loading...</div>';
  var resp=await fetch('/api/comparisons/history?id='+id,{credentials:'include'});
  var snaps=await resp.json();
  if(!snaps.length){el.innerHTML='<div style="color:#aaa;font-size:11px;">No snapshots yet.</div>';return;}
  el.innerHTML=snaps.map(function(s){
    var d=new Date(s.snapshot_at);
    var data=typeof s.data==='string'?JSON.parse(s.data):s.data;
    var count=Array.isArray(data)?data.length:0;
    return '<div class="sc-snap-row">'+
      '<span class="sc-snap-date">'+d.toLocaleDateString()+' '+d.toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'})+'</span>'+
      '<span>'+count+' sites tracked</span>'+
    '</div>';
  }).join('');
}

async function takeSnapshot(id){
  await fetch('/api/comparisons/snapshot',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({id:id})});
  showToast('Snapshot taken');
  loadSaved();
}

async function deleteComparison(id){
  if(!confirm('Delete this comparison and all its snapshots?'))return;
  await fetch('/api/comparisons/delete',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({id:id})});
  showToast('Deleted');
  loadSaved();
}

async function updateInterval(id,days){
  await fetch('/api/comparisons/interval',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({id:id,interval_days:parseInt(days)})});
  showToast('Interval updated');
}

// -- Notifications -----------------------------------------
async function loadNotifications(){
  var el=document.getElementById('notif-list');
  try{
    var resp=await fetch('/api/notifications',{credentials:'include'});
    var notifs=await resp.json();
    if(!notifs.length){el.innerHTML='<div class="nt-empty">No notifications yet.<br>Save a comparison to start receiving alerts.</div>';return;}
    el.innerHTML=notifs.map(function(n){
      var cls=n.read?'nt-card read':'nt-card unread';
      var typeCls=n.type==='trend_change'?'nt-type-trend':'nt-type-match';
      var typeLabel=n.type==='trend_change'?'Rating Change':'New Match';
      var time=new Date(n.created_at).toLocaleDateString()+' '+new Date(n.created_at).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});
      return '<div class="'+cls+'" onclick="markRead('+n.id+',this)">'+
        '<div class="nt-type '+typeCls+'">'+typeLabel+'</div>'+
        '<div class="nt-msg">'+n.message+'</div>'+
        '<div class="nt-time">'+time+'</div>'+
      '</div>';
    }).join('');
  }catch(e){el.innerHTML='<div class="nt-empty">Error loading notifications.</div>';}
}

async function markRead(id,el){
  await fetch('/api/notifications/read',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({id:id})});
  if(el){el.className='nt-card read';}
}

async function markAllRead(){
  await fetch('/api/notifications/read',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({all:true})});
  showToast('All read');
  loadNotifications();
}

loadProfile();
loadSaved();
loadNotifications();
</script>
</body>
</html>'''

WATCHDOG_PAGE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>.condo watchdog</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
@import url('https://fonts.googleapis.com/css2?family=Noto+Sans+Mono:wght@400;500;600;700;900&family=Noto+Serif:wght@400;500;600;700;900&display=swap');
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:Georgia,'Noto Serif',serif;background:#1a1510;color:#d4a855;min-height:100vh;overflow-x:hidden}

''' + navbar_css() + '''

/* -- Victorian Texture Overlay -- */
body::after{content:"";position:fixed;top:0;left:0;right:0;bottom:0;pointer-events:none;z-index:9999;
  background:repeating-linear-gradient(0deg,transparent,transparent 3px,rgba(0,0,0,0.03) 3px,rgba(0,0,0,0.03) 6px);
  mix-blend-mode:multiply;
}

/* -- Status Strip -- */
.wd-status-strip{padding:10px 24px;background:#15120d;border-bottom:1px solid #3a3025;font-family:'Noto Sans Mono',Consolas,monospace;font-size:11px;color:#d4a855;letter-spacing:0.1em;text-shadow:0 0 6px rgba(212,168,85,0.3);display:flex;align-items:center;gap:16px;flex-wrap:wrap;}
.wd-status-strip .sep{color:#3a3025;margin:0 4px;}

/* -- Modal -- */
.wd-modal-bg{position:fixed;top:0;left:0;right:0;bottom:0;background:rgba(10,8,5,0.9);z-index:200;display:none;align-items:center;justify-content:center;}
.wd-modal-bg.open{display:flex;}
.wd-modal{background:#1a1510;border:2px solid #c87533;border-radius:4px;padding:24px;width:460px;max-width:90vw;max-height:80vh;overflow-y:auto;box-shadow:0 0 30px rgba(200,117,51,0.15),inset 0 1px 0 rgba(212,168,85,0.1);}
.wd-modal h3{font-family:Georgia,'Noto Serif',serif;font-size:15px;font-weight:700;color:#e8c068;margin-bottom:14px;text-shadow:0 0 8px rgba(232,192,104,0.3);text-transform:uppercase;letter-spacing:0.15em;font-variant:small-caps;}
.wd-modal input{width:100%;padding:10px 14px;background:#15120d;border:1px solid #3a3025;border-radius:2px;color:#f5e6c8;font-size:13px;font-family:'Noto Sans Mono',Consolas,monospace;outline:none;margin-bottom:8px;}
.wd-modal input:focus{border-color:#d4a855;box-shadow:0 0 10px rgba(212,168,85,0.15);}
.wd-modal input::placeholder{color:#5a4a35;}
.wd-modal-results{max-height:300px;overflow-y:auto;}
.wd-modal-item{padding:10px 14px;cursor:pointer;border-radius:2px;transition:background .1s;display:flex;align-items:center;gap:10px;border-bottom:1px solid #251f18;}
.wd-modal-item:hover{background:rgba(212,168,85,0.06);}
.wd-modal-item .mi-title{font-size:13px;font-weight:600;color:#e8c068;font-family:Georgia,'Noto Serif',serif;}
.wd-modal-item .mi-host{font-size:11px;color:#8a7255;font-family:'Noto Sans Mono',Consolas,monospace;}

/* -- Main Layout: 3-column -- */
.wd-layout{display:flex;gap:0;min-height:calc(100vh - 110px);}
.wd-panel-left{width:25%;min-width:220px;background:#15120d;border-right:1px solid #3a3025;padding:0;flex-shrink:0;overflow-y:auto;display:flex;flex-direction:column;}
.wd-panel-center{flex:1;padding:16px;overflow-y:auto;display:flex;flex-direction:column;gap:16px;}
.wd-panel-right{width:15%;min-width:180px;background:#15120d;border-left:1px solid #3a3025;padding:0;flex-shrink:0;overflow-y:auto;display:flex;flex-direction:column;}

/* -- Left Panel: Monitoring Station -- */
.wd-panel-header{padding:14px 16px;border-bottom:1px solid #3a3025;font-family:Georgia,'Noto Serif',serif;font-size:12px;font-weight:700;color:#e8c068;text-transform:uppercase;letter-spacing:0.2em;text-shadow:0 0 8px rgba(232,192,104,0.3);font-variant:small-caps;background:linear-gradient(180deg,rgba(212,168,85,0.04) 0%,transparent 100%);}
.wd-site-list{flex:1;overflow-y:auto;padding:4px 0;}
.wd-site-row{display:flex;align-items:center;gap:8px;padding:8px 16px;cursor:pointer;transition:background .15s;border-left:2px solid transparent;}
.wd-site-row:hover{background:rgba(212,168,85,0.04);}
.wd-site-row.active{background:rgba(212,168,85,0.06);border-left-color:#d4a855;}
.wd-site-dot{width:8px;height:8px;border-radius:50%;flex-shrink:0;}
.wd-site-dot.up{background:#d4a855;box-shadow:0 0 8px rgba(212,168,85,0.8);}
.wd-site-dot.changed{background:#c87533;box-shadow:0 0 8px rgba(200,117,51,0.8);}
.wd-site-dot.down{background:#a03030;box-shadow:0 0 8px rgba(160,48,48,0.8);}
.wd-site-dot.unknown{background:#3a3025;}
@keyframes pulse-dot{0%,100%{opacity:1}50%{opacity:0.3}}
.wd-site-dot.recent{animation:pulse-dot 2s ease-in-out infinite;}
.wd-site-info{flex:1;min-width:0;overflow:hidden;}
.wd-site-host{font-size:11px;color:#f5e6c8;font-family:'Noto Sans Mono',Consolas,monospace;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
.wd-site-meta{font-size:9px;color:#8a7255;font-family:'Noto Sans Mono',Consolas,monospace;display:flex;gap:8px;}
.wd-site-remove{color:#5a4a35;font-size:14px;font-weight:900;cursor:pointer;line-height:1;padding:2px;}
.wd-site-remove:hover{color:#a03030;text-shadow:0 0 8px rgba(160,48,48,0.6);}
.wd-add-site-btn{margin:8px 12px;padding:8px 12px;background:rgba(212,168,85,0.04);border:1px dashed #5a4a35;color:#8a7255;font-size:11px;font-family:Georgia,'Noto Serif',serif;cursor:pointer;transition:all .2s;text-align:center;text-transform:uppercase;letter-spacing:0.15em;font-variant:small-caps;}
.wd-add-site-btn:hover{border-color:#d4a855;color:#e8c068;text-shadow:0 0 6px rgba(212,168,85,0.3);background:rgba(212,168,85,0.08);}

/* -- Center: Oscilloscope Canvas (Brass Instrument Bezel) -- */
.wd-scope-container{position:relative;background:#1a1510;border:3px solid #5a4a35;border-radius:6px;overflow:hidden;box-shadow:inset 0 0 20px rgba(0,0,0,0.5),0 2px 8px rgba(0,0,0,0.3),inset 0 1px 0 rgba(212,168,85,0.08);}
.wd-scope-container::before{content:"";position:absolute;top:0;left:0;right:0;height:1px;background:linear-gradient(90deg,transparent,rgba(212,168,85,0.2),transparent);z-index:3;}
.wd-scope-container canvas{display:block;width:100%;height:350px;}
.wd-scope-label{position:absolute;top:10px;left:14px;font-family:Georgia,'Noto Serif',serif;font-size:10px;color:#d4a855;text-shadow:0 0 6px rgba(212,168,85,0.4);text-transform:uppercase;letter-spacing:0.15em;pointer-events:none;z-index:2;font-variant:small-caps;}
.wd-scope-legend{position:absolute;top:8px;right:12px;font-size:9px;color:#8a7255;font-family:'Noto Sans Mono',Consolas,monospace;text-align:right;pointer-events:none;z-index:2;line-height:1.6;}
.wd-scope-legend .leg-item{display:flex;align-items:center;gap:4px;justify-content:flex-end;}
.wd-scope-legend .leg-color{width:12px;height:2px;display:inline-block;}

/* -- Empty State -- */
.wd-empty{text-align:center;padding:80px 20px;color:#5a4a35;}
.wd-empty h3{font-family:Georgia,'Noto Serif',serif;font-size:16px;color:#8a7255;margin-bottom:8px;text-shadow:0 0 8px rgba(212,168,85,0.15);text-transform:uppercase;letter-spacing:0.15em;font-variant:small-caps;}
.wd-empty p{font-size:12px;font-family:Georgia,'Noto Serif',serif;}

/* -- Right Panel: Ship Log -- */
.wd-event-log{flex:1;overflow-y:auto;padding:4px 0;}
.wd-log-entry{padding:6px 12px;border-bottom:1px solid #251f18;font-size:10px;font-family:'Noto Sans Mono',Consolas,monospace;line-height:1.5;transition:opacity .3s;}
.wd-log-entry .log-time{color:#c87533;}
.wd-log-entry .log-icon{margin:0 4px;color:#8a7255;}
.wd-log-entry .log-host{color:#e8c068;font-weight:600;}
.wd-log-entry .log-desc{color:#b8941f;}
.wd-log-entry.age-0{opacity:1;color:#e8c068;}
.wd-log-entry.age-1{opacity:0.8;}
.wd-log-entry.age-2{opacity:0.6;}
.wd-log-entry.age-3{opacity:0.4;}
.wd-log-entry.age-4{opacity:0.25;}
@keyframes log-slide-in{from{transform:translateX(20px);opacity:0}to{transform:translateX(0);opacity:1}}
.wd-log-entry.new-entry{animation:log-slide-in .3s ease;}

/* -- Bottom: Instrument Panel -- */
.wd-controls{background:#15120d;border-top:2px solid #3a3025;padding:12px 24px;display:flex;align-items:center;gap:24px;flex-wrap:wrap;}
.wd-ctrl-group{display:flex;align-items:center;gap:8px;}
.wd-ctrl-label{font-family:Georgia,'Noto Serif',serif;font-size:10px;color:#c87533;text-transform:uppercase;letter-spacing:0.15em;flex-shrink:0;font-variant:small-caps;}
.wd-ctrl-btn{padding:6px 14px;background:linear-gradient(180deg,#251f18 0%,#1a1510 100%);border:1px solid #5a4a35;border-radius:3px;color:#8a7255;font-size:10px;font-family:'Noto Sans Mono',Consolas,monospace;cursor:pointer;transition:all .15s;text-transform:uppercase;letter-spacing:0.05em;box-shadow:0 1px 3px rgba(0,0,0,0.3),inset 0 1px 0 rgba(212,168,85,0.05);}
.wd-ctrl-btn:hover{border-color:#d4a855;color:#d4a855;text-shadow:0 0 6px rgba(212,168,85,0.3);}
.wd-ctrl-btn.active{background:linear-gradient(180deg,#2a2318 0%,#1f1a12 100%);border-color:#d4a855;color:#e8c068;text-shadow:0 0 8px rgba(232,192,104,0.4);box-shadow:0 0 8px rgba(212,168,85,0.15),inset 0 1px 0 rgba(212,168,85,0.1);}
.wd-ctrl-btn.amber{border-color:#3a3025;color:#8a7255;}
.wd-ctrl-btn.amber:hover,.wd-ctrl-btn.amber.active{border-color:#c87533;color:#c87533;text-shadow:0 0 6px rgba(200,117,51,0.4);}
.wd-check-all-btn{padding:7px 20px;background:linear-gradient(180deg,#2a2010 0%,#1a1510 100%);border:2px solid #d4a855;border-radius:4px;color:#e8c068;font-size:11px;font-family:Georgia,'Noto Serif',serif;font-weight:700;cursor:pointer;text-transform:uppercase;letter-spacing:0.15em;text-shadow:0 0 8px rgba(232,192,104,0.4);box-shadow:0 0 12px rgba(212,168,85,0.1),inset 0 1px 0 rgba(212,168,85,0.1);transition:all .2s;margin-left:auto;font-variant:small-caps;}
.wd-check-all-btn:hover{background:linear-gradient(180deg,#352a15 0%,#201a10 100%);box-shadow:0 0 20px rgba(212,168,85,0.2);}
.wd-check-all-btn:disabled{background:#15120d;border-color:#3a3025;color:#5a4a35;text-shadow:none;box-shadow:none;cursor:not-allowed;}

/* -- Trend Section: Navigation Charts -- */
.wd-trend-section{background:#15120d;border:2px solid #3a3025;border-radius:4px;padding:12px 16px;box-shadow:inset 0 1px 0 rgba(212,168,85,0.04);}
.wd-trend-header{font-family:Georgia,'Noto Serif',serif;font-size:11px;color:#d4a855;text-transform:uppercase;letter-spacing:0.2em;text-shadow:0 0 6px rgba(212,168,85,0.3);margin-bottom:10px;font-variant:small-caps;}
.wd-trend-grid{display:flex;gap:12px;flex-wrap:wrap;}
.wd-trend-item{flex:1;min-width:140px;background:#1a1510;border:1px solid #3a3025;border-radius:2px;padding:8px 10px;}
.wd-trend-item .trend-host{font-size:9px;color:#d4a855;font-family:'Noto Sans Mono',Consolas,monospace;text-shadow:0 0 4px rgba(212,168,85,0.2);margin-bottom:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
.wd-trend-item canvas{display:block;width:100%;height:40px;}
.wd-trend-placeholder{text-align:center;padding:20px;color:#5a4a35;font-size:11px;font-family:Georgia,'Noto Serif',serif;letter-spacing:0.05em;font-style:italic;}
.wd-trend-placeholder a{color:#d4a855;text-decoration:none;}
.wd-trend-placeholder a:hover{text-shadow:0 0 8px rgba(212,168,85,0.4);}

/* -- Responsive -- */
@media(max-width:1000px){
  .wd-layout{flex-direction:column;}
  .wd-panel-left,.wd-panel-right{width:100%;min-width:0;border:none;border-bottom:1px solid #3a3025;max-height:200px;}
  .wd-scope-container canvas{height:250px;}
}
@media(max-width:600px){
  .wd-controls{gap:10px;padding:10px 12px;}
}
</style>
</head>
<body>
''' + navbar_html('watchdog', 'wd-lang-sel', 'wdSetLang(this.value)') + '''

<div class="wd-status-strip" id="wd-status-strip">
  CHANNELS: <span id="wd-strip-channels">0</span> active
  <span class="sep">|</span>
  SWEEP: <span id="wd-strip-sweep">1hr</span>
  <span class="sep">|</span>
  TRIGGER: <span id="wd-strip-trigger">content/uptime</span>
</div>

<div class="wd-modal-bg" id="wd-modal" onclick="if(event.target===this)wdCloseModal()">
  <div class="wd-modal">
    <h3 data-tl="wd_add_site">Add Vessel to Watchdog</h3>
    <input type="text" id="wd-search" placeholder="Search for a site..." autocomplete="off" data-tl="wd_search_ph">
    <div class="wd-modal-results" id="wd-search-results"></div>
  </div>
</div>

<div class="wd-layout">
  <!-- Left Panel: Monitoring Station -->
  <div class="wd-panel-left">
    <div class="wd-panel-header" data-tl="wd_monitoring">Monitoring Station</div>
    <div class="wd-site-list" id="wd-site-list"></div>
    <div class="wd-add-site-btn" onclick="wdOpenModal()" data-tl="wd_add">+ Add Vessel</div>
  </div>

  <!-- Center Panel: Oscilloscope + Navigation Charts -->
  <div class="wd-panel-center">
    <div id="wd-empty" class="wd-empty" style="display:none;">
      <h3 data-tl="wd_empty_title">No channels active</h3>
      <p data-tl="wd_empty_desc">Add a vessel to begin monitoring waveforms.</p>
    </div>

    <div class="wd-scope-container" id="wd-scope-wrap">
      <div class="wd-scope-label">Response Time -- 24h Sweep</div>
      <div class="wd-scope-legend" id="wd-scope-legend"></div>
      <canvas id="wd-scope-canvas" width="900" height="350"></canvas>
    </div>

    <!-- Navigation Charts Section -->
    <div class="wd-trend-section" id="wd-trend-section">
      <div class="wd-trend-header">Navigation Charts -- Search Interest Over Time</div>
      <div class="wd-trend-grid" id="wd-trend-grid">
        <div class="wd-trend-placeholder">Connect Google Trends API for live data</div>
      </div>
    </div>
  </div>

  <!-- Right Panel: Ship Log -->
  <div class="wd-panel-right">
    <div class="wd-panel-header">Ship&apos;s Log</div>
    <div class="wd-event-log" id="wd-event-log"></div>
  </div>
</div>

<!-- Bottom: Instrument Panel -->
<div class="wd-controls">
  <div class="wd-ctrl-group">
    <span class="wd-ctrl-label">Sweep:</span>
    <button class="wd-ctrl-btn" data-freq="300" onclick="wdSetFreqAll(300,this)">5m</button>
    <button class="wd-ctrl-btn" data-freq="900" onclick="wdSetFreqAll(900,this)">15m</button>
    <button class="wd-ctrl-btn active" data-freq="3600" onclick="wdSetFreqAll(3600,this)">1h</button>
    <button class="wd-ctrl-btn" data-freq="21600" onclick="wdSetFreqAll(21600,this)">6h</button>
  </div>
  <div class="wd-ctrl-group">
    <span class="wd-ctrl-label">Trigger:</span>
    <button class="wd-ctrl-btn amber active" id="wd-trig-uptime" onclick="wdToggleTrigger(&apos;uptime&apos;,this)">UPTIME</button>
    <button class="wd-ctrl-btn amber active" id="wd-trig-content" onclick="wdToggleTrigger(&apos;content&apos;,this)">CONTENT</button>
    <button class="wd-ctrl-btn amber" id="wd-trig-scores" onclick="wdToggleTrigger(&apos;scores&apos;,this)">SCORES</button>
    <button class="wd-ctrl-btn amber" id="wd-trig-rating" onclick="wdToggleTrigger(&apos;rating&apos;,this)">RATING</button>
  </div>
  <button class="wd-check-all-btn" id="wd-check-all-btn" onclick="wdCheckAll()" data-tl="wd_check_now">ENGAGE ALL</button>
</div>

<script>
// -- i18n --
function _gc(){var m=document.cookie.match(/(?:^|; )condo-lang=([^;]*)/);return m?m[1]:null;}
function _sc(l){document.cookie="condo-lang="+l+";path=/;max-age=31536000;SameSite=Lax";}
var _wdCk=_gc();
var LANG=_wdCk||localStorage.getItem("condo-lang")||(navigator.language.startsWith("ja")?"ja":navigator.language.startsWith("zh")?"zh":navigator.language.startsWith("fr")?"fr":navigator.language.startsWith("it")?"it":navigator.language.startsWith("de")?"de":"en");
if(_wdCk)localStorage.setItem("condo-lang",_wdCk);
(function(){var s=document.getElementById("wd-lang-sel");if(s)s.value=LANG;})();
function wdSetLang(l){LANG=l;localStorage.setItem("condo-lang",l);_sc(l);document.getElementById("wd-lang-sel").value=l;_applyWdLang();wdRenderSiteList();wdRenderEventLog();}

var _wdLocales={};
var _wdCatsData={};
fetch("/api/locales").then(function(r){return r.json();}).then(function(d){_wdLocales=d;_applyWdLang();}).catch(function(){});
fetch("/api/categories").then(function(r){return r.json();}).then(function(d){_wdCatsData=d;}).catch(function(){});

function _wt(k){var L=_wdLocales[LANG];if(L&&L[k])return L[k];var E=_wdLocales["en"];if(E&&E[k])return E[k];return null;}
function _applyWdLang(){
  document.querySelectorAll("[data-tl]").forEach(function(el){
    var k=el.getAttribute("data-tl");var v=_wt(k);
    if(v){if(el.tagName==="INPUT")el.placeholder=v;else el.textContent=v;}
  });
}
function _catName(slug){
  if(!slug)return "";
  var cat=_wdCatsData[slug];
  if(cat){var s=cat["slug_"+LANG];if(s)return s;}
  return slug.replace(/_/g," ").replace(/-/g," ");
}

// -- Data --
var allSites=[];
var watchdog=JSON.parse(localStorage.getItem("condo-watchdog")||"{}");
var wdHistory=[];
var wdFilter=null;
var wdSelectedHost=null;
var wdTriggers={uptime:true,content:true,scores:false,rating:false};
var wdGlobalFreq=3600;
// Channel colors: warm brass/copper/gold palette for Victorian instrument needles
var wdChannelColors=["#d4a855","#c87533","#e8c068","#b8941f","#d4783a","#e0a848","#a06828","#dab870","#c89048","#b87830"];
// Response time history per host: { hostname: [{t:unixSec, ms:responseMs}, ...] }
var wdRtHistory={};

function wdSave(){localStorage.setItem("condo-watchdog",JSON.stringify(watchdog));}

// -- Init --
(async function(){
  try{
    var results=await Promise.all([fetch("/api/directory"),fetch("/api/watchdog/history")]);
    var dirData=await results[0].json();
    allSites=dirData.directory||dirData||[];
    try{
      var histData=await results[1].json();
      wdHistory=histData.events||[];
    }catch(e){wdHistory=[];}
  }catch(e){console.error("Init error",e);}
  wdRenderSiteList();
  wdRenderEventLog();
  wdUpdateStrip();
  wdStartScope();
  wdRenderTrends();

  // Process queue from search page
  var _wdQueue=window._navGetQueue?window._navGetQueue('watchdog'):JSON.parse(localStorage.getItem('condo-queue-watchdog')||'[]');
  if(_wdQueue.length>0){
    var added=0;
    _wdQueue.forEach(function(s){
      var host=s.url;
      try{host=new URL(s.url).hostname;}catch(e){}
      if(!watchdog[host]){
        watchdog[host]={url:s.url,enabled:true,freq:3600,types:['down','content'],notify:'app',hash:'',lastCheck:null};
        added++;
      }
    });
    if(added>0){
      wdSave();
      wdRenderSiteList();
      wdUpdateStrip();
    }
    if(window._navClearQueue)window._navClearQueue('watchdog');
  }
})();

// -- Modal --
function wdOpenModal(){document.getElementById("wd-modal").classList.add("open");document.getElementById("wd-search").value="";document.getElementById("wd-search-results").innerHTML="";document.getElementById("wd-search").focus();}
function wdCloseModal(){document.getElementById("wd-modal").classList.remove("open");}

document.getElementById("wd-search").addEventListener("input",function(){
  var q=this.value.trim().toLowerCase();
  var res=document.getElementById("wd-search-results");
  if(!q){res.innerHTML="";return;}
  var matches=allSites.filter(function(s){
    if(watchdog[s.hostname])return false;
    return s.hostname.toLowerCase().indexOf(q)>=0||(s.title||"").toLowerCase().indexOf(q)>=0||
      (s.keywords||[]).some(function(k){return k.indexOf(q)>=0;});
  }).slice(0,10);
  if(!matches.length){res.innerHTML='<div style="padding:14px;color:#5a4a35;font-size:12px;font-family:Georgia,serif;font-style:italic;">No matching vessels</div>';return;}
  res.innerHTML=matches.map(function(s){
    return '<div class="wd-modal-item" onclick="wdAddSite(&quot;'+s.hostname+'&quot;)">'
      +'<div><div class="mi-title">'+(s.title||s.hostname)+'</div><div class="mi-host">'+s.hostname+'</div></div></div>';
  }).join("");
});

function wdAddSite(hostname){
  if(watchdog[hostname])return;
  watchdog[hostname]={enabled:true,freq:wdGlobalFreq,alerts:{downtime:true,content:true,score:true,rating:true},notify:"inapp",lastStatus:"unknown",lastChecked:0,contentHash:""};
  wdSave();
  wdCloseModal();
  wdRenderSiteList();
  wdUpdateStrip();
  wdCheckSingle(hostname);
}

function wdRemoveSite(hostname,ev){
  if(ev)ev.stopPropagation();
  delete watchdog[hostname];
  delete wdRtHistory[hostname];
  wdSave();
  if(wdFilter===hostname)wdFilter=null;
  if(wdSelectedHost===hostname)wdSelectedHost=null;
  wdRenderSiteList();
  wdRenderEventLog();
  wdUpdateStrip();
  wdRenderTrends();
}

// -- Site List (Left Panel) --
function wdRenderSiteList(){
  var list=document.getElementById("wd-site-list");
  var empty=document.getElementById("wd-empty");
  var hosts=Object.keys(watchdog);
  if(!hosts.length){empty.style.display="block";list.innerHTML="";return;}
  empty.style.display="none";
  var html="";
  hosts.forEach(function(host,idx){
    var cfg=watchdog[host];
    var dotCls=cfg.lastStatus==="up"?"up":cfg.lastStatus==="down"?"down":cfg.lastStatus==="changed"?"changed":"unknown";
    var recent=cfg.lastChecked&&(Date.now()/1000-cfg.lastChecked<300);
    if(recent)dotCls+=" recent";
    var timeStr=cfg.lastChecked?wdTimeAgo(cfg.lastChecked):"--";
    var msStr=cfg.lastResponseMs?cfg.lastResponseMs+"ms":"--";
    var activeCls=wdFilter===host?" active":"";
    html+='<div class="wd-site-row'+activeCls+'" onclick="wdToggleFilter(&quot;'+host+'&quot;)" data-host="'+host+'">'
      +'<span class="wd-site-dot '+dotCls+'"></span>'
      +'<div class="wd-site-info"><div class="wd-site-host">'+host+'</div>'
      +'<div class="wd-site-meta"><span>'+msStr+'</span><span>'+timeStr+'</span></div></div>'
      +'<span class="wd-site-remove" onclick="wdRemoveSite(&quot;'+host+'&quot;,event)">&times;</span>'
      +'</div>';
  });
  list.innerHTML=html;
  _applyWdLang();
}

function wdToggleFilter(host){
  if(wdFilter===host){wdFilter=null;wdSelectedHost=null;}
  else{wdFilter=host;wdSelectedHost=host;}
  wdRenderSiteList();
  wdRenderEventLog();
}

// -- Event Log (Right Panel) --
function wdRenderEventLog(){
  var log=document.getElementById("wd-event-log");
  var events=wdHistory.slice();
  if(wdFilter){events=events.filter(function(e){return e.hostname===wdFilter;});}
  events.sort(function(a,b){return b.timestamp-a.timestamp;});
  events=events.slice(0,100);
  var now=Math.floor(Date.now()/1000);
  var html="";
  var icons={up:"[UP]",down:"[DN]",changed:"[CH]",score:"[SC]",rating:"[RT]",new:"[++]"};
  events.forEach(function(ev,i){
    var ageHours=(now-ev.timestamp)/3600;
    var ageCls=ageHours<1?"age-0":ageHours<6?"age-1":ageHours<24?"age-2":ageHours<72?"age-3":"age-4";
    var t=new Date(ev.timestamp*1000);
    var timeStr=String(t.getHours()).padStart(2,"0")+":"+String(t.getMinutes()).padStart(2,"0");
    var icon=icons[ev.type]||"[--]";
    html+='<div class="wd-log-entry '+ageCls+'">'
      +'<span class="log-time">'+timeStr+'</span>'
      +'<span class="log-icon">'+icon+'</span>'
      +'<span class="log-host">'+wdEsc(ev.hostname)+'</span> '
      +'<span class="log-desc">'+wdEsc(ev.description||"")+'</span>'
      +'</div>';
  });
  if(!events.length){
    html='<div style="padding:16px 12px;color:#5a4a35;font-size:10px;text-align:center;font-family:Georgia,serif;font-style:italic;">No entries in the log</div>';
  }
  log.innerHTML=html;
}

function wdEsc(s){return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");}

// -- Status Strip --
function wdUpdateStrip(){
  var hosts=Object.keys(watchdog);
  var active=hosts.filter(function(h){return watchdog[h].enabled!==false;}).length;
  document.getElementById("wd-strip-channels").textContent=active;
  var freqMap={300:"5m",900:"15m",3600:"1hr",21600:"6hr"};
  document.getElementById("wd-strip-sweep").textContent=freqMap[wdGlobalFreq]||wdGlobalFreq+"s";
  var trigs=[];
  if(wdTriggers.uptime)trigs.push("uptime");
  if(wdTriggers.content)trigs.push("content");
  if(wdTriggers.scores)trigs.push("scores");
  if(wdTriggers.rating)trigs.push("rating");
  document.getElementById("wd-strip-trigger").textContent=trigs.join("/")||"none";
}

// -- Controls --
function wdSetFreqAll(freq,btn){
  wdGlobalFreq=freq;
  var hosts=Object.keys(watchdog);
  hosts.forEach(function(h){watchdog[h].freq=freq;});
  wdSave();
  document.querySelectorAll(".wd-ctrl-group .wd-ctrl-btn[data-freq]").forEach(function(b){b.classList.remove("active");});
  btn.classList.add("active");
  wdUpdateStrip();
}

function wdToggleTrigger(type,btn){
  wdTriggers[type]=!wdTriggers[type];
  btn.classList.toggle("active");
  wdUpdateStrip();
}

// -- Health Checks --
async function wdCheckSingle(hostname){
  var site=allSites.find(function(s){return s.hostname===hostname;});
  if(!site)return;
  try{
    var t0=performance.now();
    var resp=await fetch("/api/watchdog/check?url="+encodeURIComponent(site.url)+"&hostname="+encodeURIComponent(hostname)+"&hash="+encodeURIComponent(watchdog[hostname].contentHash||""));
    var data=await resp.json();
    var elapsed=Math.round(performance.now()-t0);
    watchdog[hostname].lastStatus=data.status||"unknown";
    watchdog[hostname].lastChecked=Math.floor(Date.now()/1000);
    watchdog[hostname].lastResponseMs=data.response_ms||elapsed;
    if(data.content_hash)watchdog[hostname].contentHash=data.content_hash;
    // Store response time for oscilloscope
    if(!wdRtHistory[hostname])wdRtHistory[hostname]=[];
    wdRtHistory[hostname].push({t:Math.floor(Date.now()/1000),ms:watchdog[hostname].lastResponseMs});
    if(wdRtHistory[hostname].length>200)wdRtHistory[hostname]=wdRtHistory[hostname].slice(-200);
    wdSave();
    if(data.events){data.events.forEach(function(ev){wdHistory.push(ev);});}
    wdRenderSiteList();
    wdRenderEventLog();
    wdUpdateStrip();
    wdRenderTrends();
  }catch(e){
    watchdog[hostname].lastStatus="down";
    watchdog[hostname].lastChecked=Math.floor(Date.now()/1000);
    wdSave();
    wdRenderSiteList();
  }
}

async function wdCheckAll(){
  var btn=document.getElementById("wd-check-all-btn");
  btn.disabled=true;btn.textContent="SCANNING...";
  var hosts=Object.keys(watchdog).filter(function(h){return watchdog[h].enabled!==false;});
  var urls=[];
  hosts.forEach(function(h){
    var site=allSites.find(function(s){return s.hostname===h;});
    if(site)urls.push({hostname:h,url:site.url,hash:watchdog[h].contentHash||""});
  });
  try{
    var t0=performance.now();
    var resp=await fetch("/api/watchdog/check-all",{
      method:"POST",
      headers:{"Content-Type":"application/json"},
      credentials:"include",
      body:JSON.stringify({sites:urls})
    });
    var data=await resp.json();
    var elapsed=Math.round(performance.now()-t0);
    if(data.results){
      data.results.forEach(function(r){
        if(watchdog[r.hostname]){
          watchdog[r.hostname].lastStatus=r.status||"unknown";
          watchdog[r.hostname].lastChecked=Math.floor(Date.now()/1000);
          watchdog[r.hostname].lastResponseMs=r.response_ms||elapsed;
          if(!wdRtHistory[r.hostname])wdRtHistory[r.hostname]=[];
          wdRtHistory[r.hostname].push({t:Math.floor(Date.now()/1000),ms:watchdog[r.hostname].lastResponseMs});
          if(wdRtHistory[r.hostname].length>200)wdRtHistory[r.hostname]=wdRtHistory[r.hostname].slice(-200);
          if(r.content_hash)watchdog[r.hostname].contentHash=r.content_hash;
        }
        if(r.events){r.events.forEach(function(ev){wdHistory.push(ev);});}
      });
      wdSave();
    }
  }catch(e){console.error("Check-all error",e);}
  btn.disabled=false;btn.textContent=_wt("wd_check_now")||"ENGAGE ALL";
  wdRenderSiteList();
  wdRenderEventLog();
  wdUpdateStrip();
  wdRenderTrends();
}

// -- Oscilloscope Canvas --
var scopeCanvas,scopeCtx,scopeAnimId;
var scopeSweepX=0;

function wdStartScope(){
  scopeCanvas=document.getElementById("wd-scope-canvas");
  if(!scopeCanvas)return;
  scopeCtx=scopeCanvas.getContext("2d");
  wdResizeScope();
  window.addEventListener("resize",wdResizeScope);
  wdAnimateScope();
}

function wdResizeScope(){
  var rect=scopeCanvas.parentElement.getBoundingClientRect();
  scopeCanvas.width=Math.floor(rect.width);
  scopeCanvas.height=350;
}

function wdAnimateScope(){
  wdDrawScope();
  scopeAnimId=requestAnimationFrame(wdAnimateScope);
}

function wdDrawScope(){
  var W=scopeCanvas.width;
  var H=scopeCanvas.height;
  var ctx=scopeCtx;
  var hosts=Object.keys(watchdog);

  // Background - dark mahogany
  ctx.fillStyle="#1a1510";
  ctx.fillRect(0,0,W,H);

  // Grid - faint copper
  var gridCols=12;
  var gridRows=8;
  ctx.strokeStyle="rgba(200,117,51,0.08)";
  ctx.lineWidth=1;
  ctx.setLineDash([2,4]);
  for(var i=1;i<gridCols;i++){
    var gx=Math.floor(W*i/gridCols)+0.5;
    ctx.beginPath();ctx.moveTo(gx,0);ctx.lineTo(gx,H);ctx.stroke();
  }
  for(var j=1;j<gridRows;j++){
    var gy=Math.floor(H*j/gridRows)+0.5;
    ctx.beginPath();ctx.moveTo(0,gy);ctx.lineTo(W,gy);ctx.stroke();
  }
  ctx.setLineDash([]);

  // Center crosshair - brass
  ctx.strokeStyle="rgba(212,168,85,0.1)";
  ctx.lineWidth=1;
  ctx.beginPath();ctx.moveTo(W/2,0);ctx.lineTo(W/2,H);ctx.stroke();
  ctx.beginPath();ctx.moveTo(0,H/2);ctx.lineTo(W,H/2);ctx.stroke();

  // Axis labels - aged parchment
  ctx.fillStyle="rgba(245,230,200,0.3)";
  ctx.font="9px 'Noto Sans Mono',monospace";
  ctx.textAlign="left";
  // Y axis: ms labels
  var maxMs=2000;
  for(var r=0;r<=gridRows;r++){
    var msVal=Math.round(maxMs*(1-r/gridRows));
    var ly=Math.floor(H*r/gridRows)+12;
    if(r===0)ly=12;
    ctx.fillText(msVal+"ms",4,ly);
  }
  // X axis: hour labels
  ctx.textAlign="center";
  for(var c=0;c<=gridCols;c++){
    var hourVal=Math.round(24*(1-c/gridCols));
    var lx=Math.floor(W*c/gridCols);
    ctx.fillText(hourVal+"h",lx,H-4);
  }

  // Draw traces for each host
  var legend=document.getElementById("wd-scope-legend");
  var legHtml="";
  hosts.forEach(function(host,idx){
    var color=wdChannelColors[idx%wdChannelColors.length];
    var cfg=watchdog[host];
    var data=wdRtHistory[host]||[];

    // Build trace: real data or synthetic
    var points=[];
    if(data.length>1){
      var now=Math.floor(Date.now()/1000);
      data.forEach(function(d){
        var age=(now-d.t)/86400; // fraction of 24h
        var x=W*(1-age);
        var y=H*(1-Math.min(d.ms,maxMs)/maxMs);
        if(x>=0)points.push({x:x,y:y,ms:d.ms});
      });
    }
    if(points.length<2){
      // Synthetic flat line with noise
      var baseY=H*0.5+idx*20-hosts.length*10;
      for(var p=0;p<W;p+=3){
        var noise=Math.sin(p*0.02+idx*2+Date.now()*0.001)*4+Math.random()*2;
        points.push({x:p,y:Math.max(20,Math.min(H-20,baseY+noise))});
      }
    }

    // Draw trace with warm amber glow
    ctx.save();
    // Outer glow
    ctx.strokeStyle=color;
    ctx.lineWidth=3;
    ctx.globalAlpha=0.15;
    ctx.beginPath();
    points.forEach(function(pt,i){
      if(i===0)ctx.moveTo(pt.x,pt.y);
      else ctx.lineTo(pt.x,pt.y);
    });
    ctx.stroke();
    // Inner glow
    ctx.lineWidth=2;
    ctx.globalAlpha=0.5;
    ctx.shadowColor=color;
    ctx.shadowBlur=8;
    ctx.beginPath();
    points.forEach(function(pt,i){
      if(i===0)ctx.moveTo(pt.x,pt.y);
      else ctx.lineTo(pt.x,pt.y);
    });
    ctx.stroke();
    // Core line
    ctx.lineWidth=1.5;
    ctx.globalAlpha=1;
    ctx.shadowBlur=4;
    ctx.beginPath();
    points.forEach(function(pt,i){
      if(i===0)ctx.moveTo(pt.x,pt.y);
      else ctx.lineTo(pt.x,pt.y);
    });
    ctx.stroke();
    ctx.restore();

    legHtml+='<div class="leg-item"><span class="leg-color" style="background:'+color+';box-shadow:0 0 4px '+color+';"></span>'+wdEsc(host)+'</div>';
  });
  legend.innerHTML=legHtml;

  // Sweep line - warm brass
  scopeSweepX=(scopeSweepX+0.5)%W;
  ctx.save();
  ctx.strokeStyle="#d4a855";
  ctx.lineWidth=1;
  ctx.globalAlpha=0.6;
  ctx.shadowColor="#d4a855";
  ctx.shadowBlur=12;
  ctx.beginPath();
  ctx.moveTo(scopeSweepX,0);
  ctx.lineTo(scopeSweepX,H);
  ctx.stroke();
  // Sweep fade trail
  var grad=ctx.createLinearGradient(scopeSweepX-40,0,scopeSweepX,0);
  grad.addColorStop(0,"rgba(212,168,85,0)");
  grad.addColorStop(1,"rgba(212,168,85,0.04)");
  ctx.fillStyle=grad;
  ctx.fillRect(scopeSweepX-40,0,40,H);
  ctx.restore();

  // If no hosts, show empty message
  if(!hosts.length){
    ctx.fillStyle="rgba(212,168,85,0.2)";
    ctx.font="14px Georgia,'Noto Serif',serif";
    ctx.textAlign="center";
    ctx.fillText("NO CHANNELS -- ADD VESSELS TO BEGIN",W/2,H/2);
  }
}

// -- Trends --
function wdRenderTrends(){
  var grid=document.getElementById("wd-trend-grid");
  var hosts=Object.keys(watchdog);
  if(!hosts.length){
    grid.innerHTML='<div class="wd-trend-placeholder">Add monitored vessels to chart navigation data</div>';
    return;
  }
  var html="";
  hosts.forEach(function(host,idx){
    var cid="wd-trend-cv-"+idx;
    html+='<div class="wd-trend-item"><div class="trend-host">'+wdEsc(host)+'</div><canvas id="'+cid+'" width="200" height="40"></canvas></div>';
  });
  grid.innerHTML=html;
  // Fetch real P2P interest trends from Solr
  fetch("/api/watchdog/trends?hosts="+encodeURIComponent(hosts.join(","))).then(function(r){return r.json()}).then(function(trends){
    hosts.forEach(function(host,idx){
      var cv=document.getElementById("wd-trend-cv-"+idx);
      if(!cv)return;
      var c=cv.getContext("2d");
      var w=cv.width=cv.parentElement.clientWidth-20;
      var h=40;
      cv.height=h;
      c.fillStyle="#1a1510";
      c.fillRect(0,0,w,h);
      c.strokeStyle="rgba(212,168,85,0.06)";
      c.setLineDash([1,3]);
      for(var g=1;g<4;g++){c.beginPath();c.moveTo(0,h*g/4);c.lineTo(w,h*g/4);c.stroke();}
      c.setLineDash([]);
      // Use real P2P data
      var data=trends[host]||trends["_overall"]||[];
      var points=[];
      if(data.length>1){
        var maxV=1;
        data.forEach(function(d){if(d.count>maxV)maxV=d.count;});
        data.forEach(function(d,i){
          points.push({x:w*i/(data.length-1),y:h*(1-d.count/Math.max(maxV,1))*0.8+h*0.1});
        });
      }
      if(points.length<2)return;
      // Draw fill
      c.fillStyle="rgba(212,168,85,0.08)";
      c.beginPath();
      c.moveTo(points[0].x,h);
      points.forEach(function(pt){c.lineTo(pt.x,pt.y)});
      c.lineTo(points[points.length-1].x,h);
      c.fill();
      // Draw line
      c.strokeStyle="#d4a855";
      c.lineWidth=1.5;
      c.globalAlpha=0.8;
      c.shadowColor="#d4a855";
      c.shadowBlur=4;
      c.beginPath();
      points.forEach(function(pt,i){
        if(i===0)c.moveTo(pt.x,pt.y);else c.lineTo(pt.x,pt.y);
      });
      c.stroke();
      c.globalAlpha=1;
      c.shadowBlur=0;
      // Draw month labels
      c.fillStyle="rgba(212,168,85,0.3)";
      c.font="6px monospace";
      c.textAlign="center";
      data.forEach(function(d,i){
        if(i%3===0){
          var x=w*i/(data.length-1);
          c.fillText(d.month.substring(5),x,h-2);
        }
      });
      // Draw latest count
      if(data.length>0){
        var last=data[data.length-1];
        c.fillStyle="#d4a855";
        c.font="bold 8px monospace";
        c.textAlign="right";
        c.fillText(last.count+" docs",w-2,10);
      }
    });
  }).catch(function(){});
}

// -- Helpers --
function wdTimeAgo(ts){
  var diff=Math.floor(Date.now()/1000)-ts;
  if(diff<60)return diff+"s ago";
  if(diff<3600)return Math.floor(diff/60)+"m ago";
  if(diff<86400)return Math.floor(diff/3600)+"h ago";
  return Math.floor(diff/86400)+"d ago";
}
</script>
</body>
</html>'''


XRAY_PAGE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>.condo X-Ray</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Noto+Sans+Mono:wght@700;900&display=swap');
*{margin:0;padding:0;box-sizing:border-box}
html{scroll-behavior:smooth}
body{font-family:Inter,'Noto Sans',system-ui,sans-serif;background:#0d1117;color:#e6edf3;min-height:100vh;overflow-x:hidden}

/* -- Nav bar (from navbar_full) -- */
''' + navbar_css() + '''

/* -- Content overlay -- */
.xr-wrap{position:relative;z-index:2}
.xr-hero{text-align:center;padding:80px 20px 40px;min-height:calc(100vh - 50px);display:flex;flex-direction:column;align-items:center;justify-content:center}
.xr-hero h1{font-family:'Noto Sans Mono',Consolas,monospace;font-size:38px;font-weight:900;color:#fff;margin-bottom:8px;letter-spacing:-0.03em}
.xr-hero h1 span.dot{color:#0891b2}
.xr-hero h1 span.xr{color:#ff8c00}
.xr-hero .xr-sub{font-size:14px;color:#8b949e;margin-bottom:32px;max-width:500px}

/* -- Input bar -- */
.xr-input-row{display:flex;max-width:620px;width:100%;margin:0 auto;gap:8px}
.xr-autocomplete{position:relative;flex:1}
.xr-input{width:100%;padding:14px 18px;border:2px solid #30363d;border-radius:12px;font-size:15px;font-family:Inter,sans-serif;outline:none;transition:border .2s,box-shadow .2s;background:#161b22;color:#e6edf3}
.xr-input::placeholder{color:#484f58}
.xr-input:focus{border-color:#0891b2;box-shadow:0 0 0 3px rgba(8,145,178,0.15)}
.xr-btn{padding:14px 28px;background:#ff8c00;color:#fff;border:none;border-radius:12px;font-size:14px;font-weight:700;cursor:pointer;font-family:Inter,sans-serif;transition:background .15s,transform .1s}
.xr-btn:hover{background:#e07800;transform:translateY(-1px)}
.xr-btn:active{transform:translateY(0)}
.xr-btn:disabled{background:#30363d;color:#484f58;cursor:not-allowed;transform:none}

/* -- Autocomplete dropdown -- */
.xr-ac-list{position:absolute;top:100%;left:0;right:0;background:#161b22;border:1px solid #30363d;border-radius:10px;margin-top:4px;max-height:240px;overflow-y:auto;z-index:50;display:none;box-shadow:0 8px 24px rgba(0,0,0,0.4)}
.xr-ac-list.show{display:block}
.xr-ac-item{padding:10px 16px;cursor:pointer;font-size:13px;border-bottom:1px solid #21262d;display:flex;align-items:center;gap:8px;color:#e6edf3;transition:background .1s}
.xr-ac-item:hover{background:rgba(255,140,0,0.08)}
.xr-ac-item:last-child{border-bottom:none}
.xr-ac-host{color:#484f58;font-size:11px}

/* -- Tip -- */
.xr-tip{margin-top:24px;padding:12px 22px;background:rgba(8,145,178,0.08);border:1px solid rgba(8,145,178,0.2);border-radius:8px;display:inline-block}
.xr-tip span.lbl{font-size:13px;color:#0891b2;font-weight:600}
.xr-tip span.msg{font-size:13px;color:#8b949e}
.xr-tip a{color:#0891b2;font-weight:600;text-decoration:none}
.xr-tip a:hover{text-decoration:underline}

/* -- Recent pills -- */
.xr-recent{display:flex;gap:6px;flex-wrap:wrap;justify-content:center;margin-top:18px;max-width:620px}
.xr-pill{padding:5px 14px;background:rgba(255,255,255,0.04);border:1px solid #30363d;border-radius:20px;font-size:11px;color:#8b949e;cursor:pointer;transition:all .15s}
.xr-pill:hover{border-color:#ff8c00;color:#ff8c00}

/* -- Loading spinner -- */
.xr-loading{text-align:center;padding:60px 20px}
.xr-spinner{width:40px;height:40px;border:3px solid #21262d;border-top-color:#0891b2;border-radius:50%;animation:xrspin .6s linear infinite;margin:0 auto 16px}
@keyframes xrspin{to{transform:rotate(360deg)}}

/* -- Report area -- */
.xr-report{max-width:800px;margin:0 auto;padding:24px 20px 80px}
.xr-overview{display:flex;align-items:center;gap:20px;background:rgba(13,17,23,0.85);border-radius:14px;padding:24px;margin-bottom:16px;border:1px solid #30363d;backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px)}
.xr-grade-badge{width:72px;height:72px;border-radius:16px;display:flex;align-items:center;justify-content:center;font-family:'Noto Sans Mono',monospace;font-size:36px;font-weight:900;color:#fff;flex-shrink:0}
.xr-overview-info{flex:1;min-width:0}
.xr-overview-title{font-size:18px;font-weight:700;color:#fff;margin-bottom:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.xr-overview-host{font-size:13px;color:#8b949e;margin-bottom:6px}
.xr-overview-meta{display:flex;gap:16px;flex-wrap:wrap;font-size:12px;color:#8b949e}
.xr-overview-meta span{display:flex;align-items:center;gap:4px}
.xr-overview-meta strong{color:#e6edf3}

/* -- Report cards -- */
.xr-card{background:rgba(13,17,23,0.85);border-radius:14px;padding:20px 24px;margin-bottom:12px;border:1px solid #30363d;border-left:4px solid #30363d;backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px)}
.xr-card.perf{border-left-color:#3b82f6}
.xr-card.sec{border-left-color:#8b5cf6}
.xr-card.seo{border-left-color:#10b981}
.xr-card.tech{border-left-color:#f59e0b}
.xr-card.dir{border-left-color:#ff8c00}
.xr-card-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:14px}
.xr-card-title{font-size:14px;font-weight:700;color:#e6edf3}
.xr-card-grade{font-family:'Noto Sans Mono',monospace;font-size:18px;font-weight:900;padding:4px 12px;border-radius:8px;color:#fff}
.grade-A{background:#10b981}
.grade-B{background:#3b82f6}
.grade-C{background:#eab308}
.grade-D{background:#f97316}
.grade-F{background:#ef4444}

/* -- Gauges -- */
.xr-gauge{height:8px;background:#21262d;border-radius:4px;margin-bottom:12px;overflow:hidden}
.xr-gauge-fill{height:100%;border-radius:4px;transition:width .6s ease}
.xr-gauge-fill.fast{background:linear-gradient(90deg,#10b981,#34d399)}
.xr-gauge-fill.mid{background:linear-gradient(90deg,#eab308,#fbbf24)}
.xr-gauge-fill.slow{background:linear-gradient(90deg,#ef4444,#f87171)}
.xr-metric{display:flex;justify-content:space-between;align-items:center;padding:6px 0;font-size:13px}
.xr-metric-label{color:#8b949e}
.xr-metric-value{font-weight:600;color:#e6edf3}

/* -- Checks -- */
.xr-check{display:flex;align-items:center;gap:8px;padding:5px 0;font-size:13px;color:#e6edf3}
.xr-check-icon{width:20px;height:20px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:11px;font-weight:700;flex-shrink:0}
.xr-check-pass{background:rgba(16,185,129,0.2);color:#34d399}
.xr-check-fail{background:rgba(239,68,68,0.2);color:#f87171}

/* -- Chips -- */
.xr-chips{display:flex;gap:6px;flex-wrap:wrap}
.xr-chip{padding:5px 12px;border-radius:20px;font-size:11px;font-weight:600}
.xr-chip.server{background:rgba(59,130,246,0.15);color:#60a5fa}
.xr-chip.runtime{background:rgba(139,92,246,0.15);color:#a78bfa}
.xr-chip.framework{background:rgba(245,158,11,0.15);color:#fbbf24}
.xr-chip.javascript{background:rgba(236,72,153,0.15);color:#f472b6}
.xr-chip.css{background:rgba(16,185,129,0.15);color:#34d399}
.xr-chip.analytics{background:rgba(139,92,246,0.15);color:#c084fc}
.xr-chip.cms{background:rgba(255,140,0,0.15);color:#ffb347}
.xr-chip.generator{background:rgba(99,102,241,0.15);color:#818cf8}

/* -- SSL info -- */
.xr-ssl-info{background:rgba(255,255,255,0.03);border-radius:8px;padding:12px 16px;margin-bottom:12px;border:1px solid #21262d}
.xr-ssl-row{display:flex;justify-content:space-between;font-size:12px;padding:3px 0}
.xr-ssl-row .lbl{color:#8b949e}
.xr-ssl-row .val{font-weight:600;color:#e6edf3}

/* -- Directory related -- */
.xr-dir-related{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}
.xr-dir-site{background:rgba(255,255,255,0.03);border:1px solid #30363d;border-radius:8px;padding:8px 12px;font-size:12px;cursor:pointer;transition:border .15s}
.xr-dir-site:hover{border-color:#ff8c00}
.xr-dir-site-name{font-weight:600;color:#e6edf3}
.xr-dir-site-host{color:#484f58;font-size:10px}

/* -- Error -- */
.xr-error{max-width:600px;margin:40px auto;text-align:center;padding:40px;background:rgba(13,17,23,0.85);border-radius:14px;border:1px solid rgba(239,68,68,0.3)}
.xr-error h3{color:#f87171;margin-bottom:8px}
.xr-error p{color:#8b949e;font-size:13px}

/* -- Score bar -- */
.xr-score-bar{display:flex;align-items:center;gap:10px;margin-bottom:4px}
.xr-score-bar .bar{flex:1;height:6px;background:#21262d;border-radius:3px;overflow:hidden}
.xr-score-bar .fill{height:100%;border-radius:3px}
.xr-score-bar .pct{font-size:12px;font-weight:700;color:#e6edf3;min-width:36px;text-align:right}

/* -- OG tags -- */
.xr-og-tags{display:flex;flex-direction:column;gap:4px;margin-top:8px}
.xr-og-row{display:flex;gap:8px;font-size:12px;padding:3px 0}
.xr-og-row .k{color:#8b949e;min-width:120px}
.xr-og-row .v{color:#e6edf3;word-break:break-all}

/* -- Responsive -- */
@media(max-width:640px){
  .xr-hero h1{font-size:28px}
  .xr-input-row{flex-direction:column}
  .xr-btn{width:100%}
  .xr-overview{flex-direction:column;text-align:center}
}
</style>
</head>
<body>
''' + navbar_html('xray', 'xr-lang-sel', 'xrSetLang(this.value)') + '''

<div class="xr-wrap">
  <div class="xr-hero" id="xr-hero">
    <h1><span class="dot">.</span>condo <span class="xr">X-Ray</span></h1>
    <p class="xr-sub" id="xr-subtitle">Deep diagnostic teardown for any website</p>
    <div class="xr-input-row">
      <div class="xr-autocomplete" id="xr-ac-wrap">
        <input class="xr-input" id="xr-url" type="text" placeholder="Enter URL to analyze..." autocomplete="off"
          oninput="xrAutoComplete(this.value)" onkeydown="if(event.key==='Enter')xrAnalyze()">
        <div class="xr-ac-list" id="xr-ac-list"></div>
      </div>
      <button class="xr-btn" id="xr-go" onclick="xrAnalyze()">Analyze</button>
    </div>
    <div class="xr-tip" id="xr-hint">
      <span class="lbl">Tip: </span>
      <span class="msg">You can also send sites directly from the <a href="http://localhost:8090/yacysearch.html">Search page</a></span>
    </div>
    <div class="xr-recent" id="xr-recent"></div>
  </div>

  <div class="xr-loading" id="xr-loading" style="display:none">
    <div class="xr-spinner"></div>
    <div style="color:#8b949e;font-size:14px" id="xr-loading-text">Analyzing site...</div>
  </div>

  <div class="xr-report" id="xr-report" style="display:none"></div>
</div>

<script>
// -- i18n --
function _gc(){var m=document.cookie.match(/(?:^|; )condo-lang=([^;]*)/);return m?m[1]:null;}
function _sc(l){document.cookie='condo-lang='+l+';path=/;max-age=31536000;SameSite=Lax';}
var _xrCk=_gc();
var _xrLang=_xrCk||localStorage.getItem('condo-lang')||(navigator.language.startsWith('ja')?'ja':navigator.language.startsWith('zh')?'zh':navigator.language.startsWith('fr')?'fr':navigator.language.startsWith('it')?'it':navigator.language.startsWith('de')?'de':navigator.language.startsWith('ko')?'ko':navigator.language.startsWith('es')?'es':'en');
if(_xrCk)localStorage.setItem('condo-lang',_xrCk);
(function(){var s=document.getElementById('xr-lang-sel');if(s)s.value=_xrLang;})();
function xrSetLang(l){_xrLang=l;localStorage.setItem('condo-lang',l);_sc(l);document.getElementById('xr-lang-sel').value=l;xrApplyLang();if(window._navTranslate)window._navTranslate();}

var _xrI18n={
  en:{title:'X-Ray',subtitle:'Deep diagnostic teardown for any website',analyze:'Analyze',analyzing:'Analyzing site...',
    perf:'Performance',sec:'Security',seo:'SEO Health',tech:'Tech Stack',dir:'Directory Integration',
    resp_time:'Response Time',page_size:'Page Size',status:'Status Code',overall:'Overall Grade',
    ssl_cert:'SSL Certificate',issuer:'Issuer',expires:'Expires',days_left:'Days Until Expiry',
    has_title:'Has title tag',has_desc:'Has meta description',has_canonical:'Has canonical URL',
    has_og:'Has Open Graph tags',has_robots:'Has robots.txt',has_sitemap:'Has sitemap.xml',
    in_dir:'In .condo directory',not_in_dir:'Not in directory',suggest_add:'Consider adding this site to the .condo directory',
    related:'Related sites',categories:'Categories',keywords:'Keywords',rating:'Rating',
    headers_present:'Security Headers Present',headers_missing:'Security Headers Missing',
    https_enabled:'HTTPS Enabled',ssl_valid:'SSL Certificate Valid',cert_not_expiring:'Certificate not expiring soon',
    detected_tech:'Detected Technologies',no_tech:'No technologies detected',recent:'Recent',
    tip:'Tip:',tip_msg:'You can also send sites directly from the'},
  ja:{title:'X-Ray',subtitle:'Webサイトの詳細な診断分析',analyze:'分析',analyzing:'サイトを分析中...',
    perf:'パフォーマンス',sec:'セキュリティ',seo:'SEO診断',tech:'技術スタック',dir:'ディレクトリ連携',
    resp_time:'応答時間',page_size:'ページサイズ',status:'ステータスコード',overall:'総合評価',
    ssl_cert:'SSL証明書',issuer:'発行者',expires:'有効期限',days_left:'残り日数',
    has_title:'titleタグ',has_desc:'meta description',has_canonical:'canonical URL',
    has_og:'Open Graphタグ',has_robots:'robots.txt',has_sitemap:'sitemap.xml',
    in_dir:'.condoディレクトリに登録済み',not_in_dir:'未登録',suggest_add:'このサイトを.condoディレクトリに追加することを検討してください',
    related:'関連サイト',categories:'カテゴリ',keywords:'キーワード',rating:'評価',
    headers_present:'検出されたセキュリティヘッダー',headers_missing:'未検出のセキュリティヘッダー',
    https_enabled:'HTTPS有効',ssl_valid:'SSL証明書有効',cert_not_expiring:'証明書の有効期限に余裕あり',
    detected_tech:'検出された技術',no_tech:'技術が検出されませんでした',recent:'最近の分析',
    tip:'ヒント：',tip_msg:'検索ページからも直接サイトを送信できます'},
  zh:{title:'X-Ray',subtitle:'网站深度诊断分析',analyze:'分析',analyzing:'正在分析网站...',
    perf:'性能',sec:'安全',seo:'SEO健康',tech:'技术栈',dir:'目录集成',
    resp_time:'响应时间',page_size:'页面大小',status:'状态码',overall:'总体评分',
    ssl_cert:'SSL证书',issuer:'颁发者',expires:'过期时间',days_left:'剩余天数',
    has_title:'有title标签',has_desc:'有meta描述',has_canonical:'有canonical URL',
    has_og:'有Open Graph标签',has_robots:'有robots.txt',has_sitemap:'有sitemap.xml',
    in_dir:'已收录在.condo目录中',not_in_dir:'未收录',suggest_add:'建议将此网站添加到.condo目录',
    related:'相关网站',categories:'分类',keywords:'关键词',rating:'评分',
    headers_present:'已检测到的安全头',headers_missing:'未检测到的安全头',
    https_enabled:'HTTPS已启用',ssl_valid:'SSL证书有效',cert_not_expiring:'证书未即将过期',
    detected_tech:'检测到的技术',no_tech:'未检测到技术',recent:'最近分析',
    tip:'提示：',tip_msg:'您也可以直接从搜索页面发送网站'},
  fr:{title:'X-Ray',subtitle:'Analyse diagnostique approfondie de tout site web',analyze:'Analyser',analyzing:'Analyse en cours...',
    perf:'Performance',sec:'Securite',seo:'Sante SEO',tech:'Stack technique',dir:'Repertoire',
    resp_time:'Temps de reponse',page_size:'Taille de la page',status:'Code de statut',overall:'Note globale',
    ssl_cert:'Certificat SSL',issuer:'Emetteur',expires:'Expire le',days_left:'Jours restants',
    has_title:'Balise title',has_desc:'Meta description',has_canonical:'URL canonique',
    has_og:'Balises Open Graph',has_robots:'robots.txt',has_sitemap:'sitemap.xml',
    in_dir:'Dans le repertoire .condo',not_in_dir:'Pas dans le repertoire',suggest_add:'Envisagez d ajouter ce site au repertoire .condo',
    related:'Sites lies',categories:'Categories',keywords:'Mots-cles',rating:'Note',
    headers_present:'En-tetes de securite presents',headers_missing:'En-tetes de securite manquants',
    https_enabled:'HTTPS active',ssl_valid:'Certificat SSL valide',cert_not_expiring:'Certificat non expirant bientot',
    detected_tech:'Technologies detectees',no_tech:'Aucune technologie detectee',recent:'Recentes',
    tip:'Astuce :',tip_msg:'Vous pouvez aussi envoyer des sites depuis la'},
  it:{title:'X-Ray',subtitle:'Analisi diagnostica approfondita per qualsiasi sito web',analyze:'Analizza',analyzing:'Analisi in corso...',
    perf:'Prestazioni',sec:'Sicurezza',seo:'Salute SEO',tech:'Stack tecnologico',dir:'Directory',
    resp_time:'Tempo di risposta',page_size:'Dimensione pagina',status:'Codice di stato',overall:'Voto complessivo',
    ssl_cert:'Certificato SSL',issuer:'Emittente',expires:'Scadenza',days_left:'Giorni rimanenti',
    has_title:'Tag title',has_desc:'Meta description',has_canonical:'URL canonico',
    has_og:'Tag Open Graph',has_robots:'robots.txt',has_sitemap:'sitemap.xml',
    in_dir:'Nella directory .condo',not_in_dir:'Non nella directory',suggest_add:'Considera di aggiungere questo sito alla directory .condo',
    related:'Siti correlati',categories:'Categorie',keywords:'Parole chiave',rating:'Valutazione',
    headers_present:'Header di sicurezza presenti',headers_missing:'Header di sicurezza mancanti',
    https_enabled:'HTTPS attivo',ssl_valid:'Certificato SSL valido',cert_not_expiring:'Certificato non in scadenza',
    detected_tech:'Tecnologie rilevate',no_tech:'Nessuna tecnologia rilevata',recent:'Recenti',
    tip:'Suggerimento:',tip_msg:'Puoi anche inviare siti direttamente dalla'},
  de:{title:'X-Ray',subtitle:'Tiefgehende diagnostische Analyse jeder Website',analyze:'Analysieren',analyzing:'Website wird analysiert...',
    perf:'Leistung',sec:'Sicherheit',seo:'SEO-Gesundheit',tech:'Tech-Stack',dir:'Verzeichnis',
    resp_time:'Antwortzeit',page_size:'Seitengroesse',status:'Statuscode',overall:'Gesamtnote',
    ssl_cert:'SSL-Zertifikat',issuer:'Aussteller',expires:'Ablaufdatum',days_left:'Verbleibende Tage',
    has_title:'Hat title-Tag',has_desc:'Hat Meta-Beschreibung',has_canonical:'Hat kanonische URL',
    has_og:'Hat Open-Graph-Tags',has_robots:'Hat robots.txt',has_sitemap:'Hat sitemap.xml',
    in_dir:'Im .condo-Verzeichnis',not_in_dir:'Nicht im Verzeichnis',suggest_add:'Erwaegen Sie, diese Website zum .condo-Verzeichnis hinzuzufuegen',
    related:'Verwandte Seiten',categories:'Kategorien',keywords:'Schluesselwoerter',rating:'Bewertung',
    headers_present:'Vorhandene Sicherheitsheader',headers_missing:'Fehlende Sicherheitsheader',
    https_enabled:'HTTPS aktiviert',ssl_valid:'SSL-Zertifikat gueltig',cert_not_expiring:'Zertifikat laeuft nicht bald ab',
    detected_tech:'Erkannte Technologien',no_tech:'Keine Technologien erkannt',recent:'Letzte',
    tip:'Tipp:',tip_msg:'Sie koennen auch Seiten direkt von der'},
  ko:{title:'X-Ray',subtitle:'모든 웹사이트에 대한 심층 진단 분석',analyze:'분석',analyzing:'사이트 분석 중...',
    perf:'성능',sec:'보안',seo:'SEO 상태',tech:'기술 스택',dir:'디렉토리',
    resp_time:'응답 시간',page_size:'페이지 크기',status:'상태 코드',overall:'종합 등급',
    ssl_cert:'SSL 인증서',issuer:'발급자',expires:'만료일',days_left:'남은 일수',
    has_title:'title 태그',has_desc:'meta description',has_canonical:'canonical URL',
    has_og:'Open Graph 태그',has_robots:'robots.txt',has_sitemap:'sitemap.xml',
    in_dir:'.condo 디렉토리에 등록됨',not_in_dir:'미등록',suggest_add:'이 사이트를 .condo 디렉토리에 추가하는 것을 고려하세요',
    related:'관련 사이트',categories:'카테고리',keywords:'키워드',rating:'평점',
    headers_present:'감지된 보안 헤더',headers_missing:'누락된 보안 헤더',
    https_enabled:'HTTPS 활성화',ssl_valid:'SSL 인증서 유효',cert_not_expiring:'인증서 만료 임박하지 않음',
    detected_tech:'감지된 기술',no_tech:'감지된 기술 없음',recent:'최근',
    tip:'팁:',tip_msg:'검색 페이지에서도 직접 사이트를 보낼 수 있습니다'}
};

function t(k){var l=_xrI18n[_xrLang]||_xrI18n['en'];return l[k]||(_xrI18n['en'][k])||k;}

function xrApplyLang(){
  document.getElementById('xr-subtitle').textContent=t('subtitle');
  document.getElementById('xr-go').textContent=t('analyze');
  document.getElementById('xr-url').placeholder=t('subtitle')+'...';
  if(_lastReport)xrRenderReport(_lastReport);
}

var _xrCats={};
function _catName(slug){
  if(!slug)return '';
  var cat=_xrCats[slug];
  if(cat){var s=cat['slug_'+_xrLang];if(s)return s;}
  return slug.replace(/_/g,' ').replace(/-/g,' ');
}

// Directory data for autocomplete
var _xrDir=[];
var _lastReport=null;

function esc(s){var d=document.createElement('div');d.textContent=s;return d.innerHTML;}

// Load directory + categories
fetch('/api/directory').then(function(r){return r.json();}).then(function(d){_xrDir=d.directory||[];}).catch(function(){});
fetch('/api/categories').then(function(r){return r.json();}).then(function(d){_xrCats=d;}).catch(function(){});

// -- Autocomplete --
function xrAutoComplete(val){
  var list=document.getElementById('xr-ac-list');
  if(!val||val.length<2){list.classList.remove('show');return;}
  var q=val.toLowerCase();
  var matches=_xrDir.filter(function(s){
    return (s.hostname||'').toLowerCase().indexOf(q)>=0||(s.title||'').toLowerCase().indexOf(q)>=0;
  }).slice(0,8);
  if(!matches.length){list.classList.remove('show');return;}
  list.innerHTML=matches.map(function(s){
    return '<div class="xr-ac-item" onclick="xrPickSite(\''+esc(s.url||('https://'+s.hostname))+'&apos;)">'+
      '<span>'+esc(s.title||s.hostname)+'</span>'+
      '<span class="xr-ac-host">'+esc(s.hostname)+'</span></div>';
  }).join('');
  list.classList.add('show');
}

function xrPickSite(url){
  document.getElementById('xr-url').value=url;
  document.getElementById('xr-ac-list').classList.remove('show');
  xrAnalyze();
}

// -- Recent analyses --
var _xrRecent=JSON.parse(localStorage.getItem('xray-recent')||'[]');
function xrRenderRecent(){
  var el=document.getElementById('xr-recent');
  if(!_xrRecent.length){el.innerHTML='';return;}
  el.innerHTML='<span style="font-size:11px;color:#484f58;margin-right:4px;">'+t('recent')+':</span>'+
    _xrRecent.map(function(u){return '<span class="xr-pill" onclick="xrPickSite(\''+esc(u)+'&apos;)">'+esc(u.replace(/^https?:\\/\\//,''))+'</span>';}).join('');
}
function xrAddRecent(url){
  _xrRecent=_xrRecent.filter(function(u){return u!==url;});
  _xrRecent.unshift(url);
  if(_xrRecent.length>6)_xrRecent=_xrRecent.slice(0,6);
  localStorage.setItem('xray-recent',JSON.stringify(_xrRecent));
  xrRenderRecent();
}
xrRenderRecent();

// Close autocomplete on outside click
document.addEventListener('click',function(e){
  if(!document.getElementById('xr-ac-wrap').contains(e.target)){
    document.getElementById('xr-ac-list').classList.remove('show');
  }
});

// -- Grade color --
function gradeColor(g){
  if(g==='A')return '#10b981';
  if(g==='B')return '#3b82f6';
  if(g==='C')return '#eab308';
  if(g==='D')return '#f97316';
  return '#ef4444';
}

// -- Main analyze --
function xrAnalyze(){
  var url=document.getElementById('xr-url').value.trim();
  if(!url)return;
  if(!url.match(/^https?:\\/\\//))url='https://'+url;
  document.getElementById('xr-url').value=url;
  document.getElementById('xr-ac-list').classList.remove('show');
  document.getElementById('xr-loading').style.display='block';
  document.getElementById('xr-report').style.display='none';
  document.getElementById('xr-loading-text').textContent=t('analyzing');
  document.getElementById('xr-go').disabled=true;
  // Collapse hero to compact mode
  document.getElementById('xr-hero').style.minHeight='auto';
  document.getElementById('xr-hero').style.paddingTop='40px';
  document.getElementById('xr-hero').style.paddingBottom='24px';
  document.getElementById('xr-hero').style.justifyContent='flex-start';

  fetch('/api/xray/analyze',{
    method:'POST',
    headers:{'Content-Type':'application/json'},
    credentials:'include',
    body:JSON.stringify({url:url})
  })
  .then(function(r){return r.json();})
  .then(function(data){
    document.getElementById('xr-loading').style.display='none';
    document.getElementById('xr-go').disabled=false;
    if(data.error&&!data.status_code){
      document.getElementById('xr-report').style.display='block';
      document.getElementById('xr-report').innerHTML=
        '<div class="xr-error"><h3>Analysis Failed</h3><p>'+esc(data.error)+'</p></div>';
      return;
    }
    xrAddRecent(url);
    _lastReport=data;
    xrRenderReport(data);
  })
  .catch(function(err){
    document.getElementById('xr-loading').style.display='none';
    document.getElementById('xr-go').disabled=false;
    document.getElementById('xr-report').style.display='block';
    document.getElementById('xr-report').innerHTML=
      '<div class="xr-error"><h3>Network Error</h3><p>'+esc(err.message||'Unknown error')+'</p></div>';
  });
}

// -- Render report --
function xrRenderReport(d){
  var el=document.getElementById('xr-report');
  el.style.display='block';
  var gc=gradeColor(d.overall_grade);
  var perf=d.performance||{};
  var sec=d.security||{};
  var seo=d.seo||{};
  var techs=d.tech||[];
  var dir=d.directory||{};

  // Response time gauge class
  var rtClass='fast';
  if(perf.response_time_ms>2000)rtClass='slow';
  else if(perf.response_time_ms>500)rtClass='mid';
  var rtPct=Math.min(100,Math.round((perf.response_time_ms/3000)*100));

  var html='';

  // Overview card
  html+='<div class="xr-overview">';
  html+='<div class="xr-grade-badge" style="background:'+gc+'">'+esc(d.overall_grade)+'</div>';
  html+='<div class="xr-overview-info">';
  html+='<div class="xr-overview-title">'+esc(d.title||d.hostname)+'</div>';
  html+='<div class="xr-overview-host">'+esc(d.hostname)+'</div>';
  html+='<div class="xr-overview-meta">';
  html+='<span>'+t('status')+': <strong>'+esc(String(d.status_code||'?'))+'</strong></span>';
  html+='<span>'+t('resp_time')+': <strong>'+esc(String(perf.response_time_ms||0))+'ms</strong></span>';
  html+='<span>'+t('page_size')+': <strong>'+esc(String(perf.page_size_kb||0))+'KB</strong></span>';
  if(dir.in_directory&&dir.entry){
    html+='<span>'+t('rating')+': <strong>'+esc(String(dir.entry.rating||0))+'</strong></span>';
  }
  html+='</div></div></div>';

  // Performance card
  html+='<div class="xr-card perf">';
  html+='<div class="xr-card-head"><span class="xr-card-title">'+t('perf')+'</span>';
  html+='<span class="xr-card-grade grade-'+perf.grade+'">'+esc(perf.grade||'?')+'</span></div>';
  html+='<div class="xr-metric"><span class="xr-metric-label">'+t('resp_time')+'</span><span class="xr-metric-value">'+esc(String(perf.response_time_ms||0))+'ms</span></div>';
  html+='<div class="xr-gauge"><div class="xr-gauge-fill '+rtClass+'" style="width:'+rtPct+'%"></div></div>';
  html+='<div class="xr-metric"><span class="xr-metric-label">'+t('page_size')+'</span><span class="xr-metric-value">'+esc(String(perf.page_size_kb||0))+' KB</span></div>';
  var psPct=Math.min(100,Math.round((perf.page_size/(2*1024*1024))*100));
  var psClass=psPct<25?'fast':psPct<60?'mid':'slow';
  html+='<div class="xr-gauge"><div class="xr-gauge-fill '+psClass+'" style="width:'+psPct+'%"></div></div>';
  html+='</div>';

  // Security card
  html+='<div class="xr-card sec">';
  html+='<div class="xr-card-head"><span class="xr-card-title">'+t('sec')+'</span>';
  html+='<span class="xr-card-grade grade-'+sec.grade+'">'+esc(sec.grade||'?')+'</span></div>';
  if(sec.ssl&&sec.ssl.valid){
    html+='<div class="xr-ssl-info">';
    html+='<div style="font-size:12px;font-weight:700;margin-bottom:6px;color:#e6edf3">'+t('ssl_cert')+'</div>';
    html+='<div class="xr-ssl-row"><span class="lbl">'+t('issuer')+'</span><span class="val">'+esc(sec.ssl.issuer||'')+'</span></div>';
    html+='<div class="xr-ssl-row"><span class="lbl">'+t('expires')+'</span><span class="val">'+esc(sec.ssl.expiry_date||'')+'</span></div>';
    html+='<div class="xr-ssl-row"><span class="lbl">'+t('days_left')+'</span><span class="val" style="color:'+(sec.ssl.days_until_expiry<30?'#f87171':'#34d399')+'">'+esc(String(sec.ssl.days_until_expiry))+'</span></div>';
    html+='</div>';
  }
  html+='<div class="xr-check"><span class="xr-check-icon '+(sec.https?'xr-check-pass':'xr-check-fail')+'">'+(sec.https?'&#10003;':'&#10007;')+'</span>'+t('https_enabled')+'</div>';
  html+='<div class="xr-check"><span class="xr-check-icon '+(sec.ssl&&sec.ssl.valid?'xr-check-pass':'xr-check-fail')+'">'+(sec.ssl&&sec.ssl.valid?'&#10003;':'&#10007;')+'</span>'+t('ssl_valid')+'</div>';
  var sslOk=sec.ssl&&sec.ssl.days_until_expiry>30;
  html+='<div class="xr-check"><span class="xr-check-icon '+(sslOk?'xr-check-pass':'xr-check-fail')+'">'+(sslOk?'&#10003;':'&#10007;')+'</span>'+t('cert_not_expiring')+'</div>';
  if(sec.headers_present&&sec.headers_present.length){
    html+='<div style="margin-top:10px;font-size:12px;font-weight:600;color:#8b949e;margin-bottom:4px">'+t('headers_present')+'</div>';
    html+='<div class="xr-chips">';
    sec.headers_present.forEach(function(h){html+='<span class="xr-chip server">'+esc(h)+'</span>';});
    html+='</div>';
  }
  if(sec.headers_missing&&sec.headers_missing.length){
    html+='<div style="margin-top:8px;font-size:12px;font-weight:600;color:#484f58;margin-bottom:4px">'+t('headers_missing')+'</div>';
    html+='<div class="xr-chips">';
    sec.headers_missing.forEach(function(h){html+='<span class="xr-chip" style="background:rgba(239,68,68,0.15);color:#f87171">'+esc(h)+'</span>';});
    html+='</div>';
  }
  html+='</div>';

  // SEO card
  html+='<div class="xr-card seo">';
  html+='<div class="xr-card-head"><span class="xr-card-title">'+t('seo')+'</span>';
  html+='<span class="xr-card-grade grade-'+seo.grade+'">'+esc(seo.grade||'?')+'</span></div>';
  var seoChecks=[
    ['has_title',t('has_title'),!!seo.title],
    ['has_desc',t('has_desc'),!!seo.meta_description],
    ['has_canonical',t('has_canonical'),!!seo.canonical],
    ['has_og',t('has_og'),Object.keys(seo.og_tags||{}).length>=2],
    ['has_robots',t('has_robots'),seo.has_robots_txt],
    ['has_sitemap',t('has_sitemap'),seo.has_sitemap_xml],
  ];
  seoChecks.forEach(function(c){
    html+='<div class="xr-check"><span class="xr-check-icon '+(c[2]?'xr-check-pass':'xr-check-fail')+'">'+(c[2]?'&#10003;':'&#10007;')+'</span>'+esc(c[1])+'</div>';
  });
  if(seo.meta_description){
    html+='<div style="margin-top:8px;padding:8px 12px;background:rgba(16,185,129,0.08);border:1px solid rgba(16,185,129,0.15);border-radius:6px;font-size:12px;color:#e6edf3"><strong>Description:</strong> '+esc(seo.meta_description)+'</div>';
  }
  if(seo.og_tags&&Object.keys(seo.og_tags).length){
    html+='<div class="xr-og-tags">';
    Object.keys(seo.og_tags).forEach(function(k){
      html+='<div class="xr-og-row"><span class="k">'+esc(k)+'</span><span class="v">'+esc(seo.og_tags[k])+'</span></div>';
    });
    html+='</div>';
  }
  html+='</div>';

  // Tech card
  html+='<div class="xr-card tech">';
  html+='<div class="xr-card-head"><span class="xr-card-title">'+t('tech')+'</span>';
  html+='<span class="xr-card-grade" style="background:#f59e0b;font-size:13px">'+esc(String(techs.length))+'</span></div>';
  if(techs.length){
    html+='<div class="xr-chips">';
    techs.forEach(function(tech){
      var cat=tech.category||'server';
      var tip=tech.detail?(' title="'+esc(tech.detail)+'"'):'';
      html+='<span class="xr-chip '+esc(cat)+'"'+tip+'>'+esc(tech.name)+'</span>';
    });
    html+='</div>';
  } else {
    html+='<div style="color:#484f58;font-size:13px;padding:8px 0">'+t('no_tech')+'</div>';
  }
  html+='</div>';

  // Directory card
  html+='<div class="xr-card dir">';
  html+='<div class="xr-card-head"><span class="xr-card-title">'+t('dir')+'</span>';
  if(dir.in_directory){
    html+='<span class="xr-card-grade grade-A" style="font-size:12px">'+t('in_dir')+'</span>';
  } else {
    html+='<span class="xr-card-grade" style="background:#484f58;font-size:12px">'+t('not_in_dir')+'</span>';
  }
  html+='</div>';
  if(dir.in_directory&&dir.entry){
    var entry=dir.entry;
    if(entry.categories&&entry.categories.length){
      html+='<div style="margin-bottom:8px"><span style="font-size:12px;font-weight:600;color:#8b949e">'+t('categories')+':</span> ';
      html+=entry.categories.map(function(c){return '<span class="xr-chip css">'+esc(_catName(c))+'</span>';}).join(' ');
      html+='</div>';
    }
    if(entry.keywords&&entry.keywords.length){
      html+='<div style="margin-bottom:8px"><span style="font-size:12px;font-weight:600;color:#8b949e">'+t('keywords')+':</span> ';
      html+=entry.keywords.slice(0,15).map(function(k){return '<span style="font-size:11px;color:#8b949e;background:rgba(255,255,255,0.05);padding:2px 8px;border-radius:10px;margin:1px">'+esc(k)+'</span>';}).join(' ');
      html+='</div>';
    }
    if(entry.rating){
      html+='<div class="xr-score-bar"><span style="font-size:12px;color:#8b949e">'+t('rating')+'</span>';
      html+='<div class="bar"><div class="fill" style="width:'+Math.round(entry.rating*10)+'%;background:#ff8c00"></div></div>';
      html+='<span class="pct">'+esc(String(entry.rating))+'/10</span></div>';
    }
    if(dir.related&&dir.related.length){
      html+='<div style="margin-top:12px;font-size:12px;font-weight:600;color:#8b949e;margin-bottom:6px">'+t('related')+'</div>';
      html+='<div class="xr-dir-related">';
      dir.related.forEach(function(r){
        html+='<div class="xr-dir-site" onclick="xrPickSite(\'https://'+esc(r.hostname)+'&apos;)">';
        html+='<div class="xr-dir-site-name">'+esc(r.title||r.hostname)+'</div>';
        html+='<div class="xr-dir-site-host">'+esc(r.hostname)+'</div>';
        html+='</div>';
      });
      html+='</div>';
    }
  } else {
    html+='<div style="color:#484f58;font-size:13px;padding:8px 0">'+t('suggest_add')+'</div>';
  }
  html+='</div>';

  el.innerHTML=html;
  // Scroll report into view
  el.scrollIntoView({behavior:'smooth',block:'start'});
}

// -- Check URL params for pre-loaded analysis --
(function(){
  // Check queue from search page
  var _xrQueue=window._navGetQueue?window._navGetQueue('xray'):JSON.parse(localStorage.getItem('condo-queue-xray')||'[]');
  if(_xrQueue.length>0){
    // Show queued sites as pills
    var qHtml='<div style="margin:12px 0;padding:10px 16px;background:rgba(8,145,178,0.08);border:1px solid rgba(8,145,178,0.2);border-radius:8px;"><span style="font-size:11px;color:#0891b2;font-weight:700;">QUEUED FROM SEARCH:</span> ';
    _xrQueue.forEach(function(s,i){
      qHtml+='<span class="xr-pill" onclick="xrPickSite(&apos;'+esc(s.url)+'&apos;)" style="cursor:pointer;margin:2px;">'+esc((s.title||s.url).substring(0,30))+'</span>';
    });
    qHtml+='<span style="font-size:10px;color:#666;margin-left:8px;cursor:pointer;text-decoration:underline;" onclick="if(window._navClearQueue)window._navClearQueue(&apos;xray&apos;);this.parentElement.remove();">clear</span></div>';
    var hint=document.getElementById('xr-hint');
    if(hint)hint.insertAdjacentHTML('afterend',qHtml);
    // Auto-analyze first queued site
    document.getElementById('xr-url').value=_xrQueue[0].url;
    xrAnalyze();
  }

  var params=new URLSearchParams(window.location.search);
  var url=params.get('url');
  if(url){
    document.getElementById('xr-url').value=url;
    xrAnalyze();
  }
})();
</script>

<script>
// -- Full-page wired particle network background --
// Dynamically creates canvas, runs immediately
(function(){
  var c = document.createElement('canvas');
  c.id = 'xr-particles';
  c.style.cssText = 'position:fixed;top:0;left:0;width:100%;height:100%;z-index:0;pointer-events:none;';
  document.body.insertBefore(c, document.body.firstChild);
  var ctx = c.getContext('2d');
  var W, H, pts = [], N = 90, MD = 140, mX = -9999, mY = -9999, mR = 180;
  var dpr = window.devicePixelRatio || 1;

  function sz(){
    W = window.innerWidth;
    H = window.innerHeight;
    c.width = W * dpr;
    c.height = H * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  sz();
  window.addEventListener('resize', sz);

  // Track mouse globally (pointer-events:none on canvas, so we listen on document)
  document.addEventListener('mousemove', function(e){
    mX = e.clientX;
    mY = e.clientY;
  });
  document.addEventListener('mouseleave', function(){
    mX = -9999;
    mY = -9999;
  });

  // Initialize particles
  for(var i = 0; i < N; i++){
    pts.push({
      x: Math.random() * W,
      y: Math.random() * H,
      vx: (Math.random() - 0.5) * 0.4,
      vy: (Math.random() - 0.5) * 0.4,
      r: Math.random() * 2.2 + 0.8
    });
  }

  (function draw(){
    ctx.clearRect(0, 0, W, H);

    // Update positions + mouse repulsion
    for(var i = 0; i < N; i++){
      var p = pts[i];
      p.x += p.vx;
      p.y += p.vy;
      if(p.x < 0 || p.x > W) p.vx *= -1;
      if(p.y < 0 || p.y > H) p.vy *= -1;
      // Keep in bounds
      if(p.x < 0) p.x = 0;
      if(p.x > W) p.x = W;
      if(p.y < 0) p.y = 0;
      if(p.y > H) p.y = H;
      // Mouse repulsion
      var dx = p.x - mX, dy = p.y - mY;
      var md = Math.sqrt(dx * dx + dy * dy);
      if(md < mR && md > 0){
        p.vx += dx / md * 0.15;
        p.vy += dy / md * 0.15;
        var spd = Math.sqrt(p.vx * p.vx + p.vy * p.vy);
        if(spd > 1.8){ p.vx *= 1.8 / spd; p.vy *= 1.8 / spd; }
      }
    }

    // Draw connections between particles
    ctx.lineWidth = 0.6;
    for(var i = 0; i < N; i++){
      for(var j = i + 1; j < N; j++){
        var dx = pts[i].x - pts[j].x, dy = pts[i].y - pts[j].y;
        var d = Math.sqrt(dx * dx + dy * dy);
        if(d < MD){
          var alpha = (1 - d / MD) * 0.4;
          ctx.strokeStyle = 'rgba(8,200,220,' + alpha + ')';
          ctx.beginPath();
          ctx.moveTo(pts[i].x, pts[i].y);
          ctx.lineTo(pts[j].x, pts[j].y);
          ctx.stroke();
        }
      }
      // Mouse connection lines (orange)
      if(mX > -999){
        var dx2 = pts[i].x - mX, dy2 = pts[i].y - mY;
        var d2 = Math.sqrt(dx2 * dx2 + dy2 * dy2);
        if(d2 < mR){
          var alpha2 = (1 - d2 / mR) * 0.6;
          ctx.strokeStyle = 'rgba(255,140,0,' + alpha2 + ')';
          ctx.lineWidth = 1.2;
          ctx.beginPath();
          ctx.moveTo(pts[i].x, pts[i].y);
          ctx.lineTo(mX, mY);
          ctx.stroke();
          ctx.lineWidth = 0.6;
        }
      }
    }

    // Draw particles
    for(var i = 0; i < N; i++){
      var p = pts[i];
      ctx.fillStyle = 'rgba(8,200,220,0.75)';
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, 6.2832);
      ctx.fill();
    }

    // Draw mouse dot
    if(mX > -999){
      ctx.fillStyle = '#ff8c00';
      ctx.beginPath();
      ctx.arc(mX, mY, 4, 0, 6.2832);
      ctx.fill();
    }

    requestAnimationFrame(draw);
  })();
})();
</script>
</body>
</html>'''



MESH_PAGE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>.condo mesh</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Noto+Sans+Mono:wght@700;900&display=swap');
*{margin:0;padding:0;box-sizing:border-box}
html,body{width:100%;height:100%;overflow:hidden;font-family:Inter,sans-serif;background:#f0f0f0;color:#1e1e1e;font-size:13px;user-select:none}

/* -- Canvas layer (grid + lines) -- */
#mesh-canvas{position:fixed;top:0;left:0;width:100%;height:100%;z-index:0;pointer-events:none}

/* -- Transform container for all items -- */
#mesh-world{position:fixed;top:0;left:0;width:0;height:0;z-index:1;transform-origin:0 0}

/* -- Toolbar -- */
.m-toolbar{position:fixed;top:50%;left:12px;transform:translateY(-50%);z-index:200;display:flex;flex-direction:column;gap:4px;background:#1a1a24;border-radius:14px;padding:8px 6px;box-shadow:0 4px 24px rgba(0,0,0,0.35)}
.m-tool{width:36px;height:36px;border:none;background:transparent;color:#888;cursor:pointer;border-radius:10px;display:flex;align-items:center;justify-content:center;transition:all .15s;font-size:16px}
.m-tool:hover{background:rgba(255,255,255,0.08);color:#ccc}
.m-tool.active{background:#ff8c00;color:#000}
.m-tool svg{width:18px;height:18px;stroke:currentColor;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.m-tool-sep{height:1px;background:#333;margin:4px 2px}

/* -- Nav Bar -- */
''' + navbar_css() + '''
.condo-nav{position:fixed;z-index:200;background:rgba(255,255,255,0.92);backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px)}
.m-topbar-btns{display:flex;gap:4px;align-items:center}
.m-topbar-btns button{background:#1a1a24;border:1px solid #333;color:#aaa;padding:6px 12px;border-radius:8px;font-size:11px;font-weight:600;cursor:pointer;transition:all .15s;font-family:Inter,sans-serif}
.m-topbar-btns button:hover{background:#333;color:#fff}

/* -- Site cards -- */
.m-card{position:absolute;background:#fff;border-radius:12px;box-shadow:0 2px 12px rgba(0,0,0,0.1);border:2px solid #e0e0e0;min-width:200px;max-width:280px;cursor:grab;transition:box-shadow .15s;z-index:10}
.m-card:hover{box-shadow:0 4px 20px rgba(0,0,0,0.18)}
.m-card.selected{border-color:#ff8c00;box-shadow:0 0 0 3px rgba(255,140,0,0.25)}
.m-card.dragging{cursor:grabbing;box-shadow:0 8px 32px rgba(0,0,0,0.25);z-index:50;opacity:0.92}
.m-card-head{padding:12px 14px 8px;border-bottom:1px solid #f0f0f0}
.m-card-host{font-size:10px;color:#888;font-weight:600;letter-spacing:0.02em;margin-bottom:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.m-card-title{font-size:13px;font-weight:700;color:#1a1a24;line-height:1.3;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.m-card-body{padding:8px 14px 10px}
.m-card-rating{font-size:11px;font-weight:700;margin-bottom:4px}
.m-card-cats{display:flex;flex-wrap:wrap;gap:3px}
.m-card-cat{font-size:9px;padding:2px 7px;border-radius:8px;font-weight:600;white-space:nowrap}
.m-card-actions{position:absolute;top:-10px;right:-10px;display:none;gap:3px;z-index:20}
.m-card:hover .m-card-actions{display:flex}
.m-card-act{width:24px;height:24px;border-radius:50%;background:#1a1a24;color:#fff;border:none;cursor:pointer;font-size:11px;display:flex;align-items:center;justify-content:center;transition:background .15s}
.m-card-act:hover{background:#ff8c00;color:#000}

/* -- Sticky notes -- */
.m-note{position:absolute;width:180px;min-height:120px;border-radius:4px;padding:12px;cursor:grab;box-shadow:0 2px 8px rgba(0,0,0,0.12);z-index:10;font-size:12px;line-height:1.5}
.m-note:hover{box-shadow:0 4px 16px rgba(0,0,0,0.2)}
.m-note.selected{outline:2px solid #ff8c00;outline-offset:2px}
.m-note.dragging{cursor:grabbing;opacity:0.9;z-index:50}
.m-note-text{min-height:60px;outline:none;word-wrap:break-word;color:rgba(0,0,0,0.75);font-weight:500}
.m-note-del{position:absolute;top:4px;right:6px;background:none;border:none;cursor:pointer;color:rgba(0,0,0,0.25);font-size:14px;display:none;line-height:1}
.m-note:hover .m-note-del{display:block}
.m-note-del:hover{color:rgba(0,0,0,0.6)}
.m-note-resize{position:absolute;bottom:2px;right:2px;width:14px;height:14px;cursor:nwse-resize;opacity:0.3}
.m-note-resize:hover{opacity:0.6}

/* -- Group boxes -- */
.m-group{position:absolute;border:2px dashed #bbb;border-radius:12px;min-width:100px;min-height:80px;z-index:2;cursor:grab;background:rgba(255,255,255,0.03)}
.m-group:hover{border-color:#999}
.m-group.selected{border-color:#ff8c00}
.m-group.dragging{cursor:grabbing;opacity:0.85}
.m-group-title{position:absolute;top:-12px;left:16px;background:#f0f0f0;padding:0 8px;font-size:11px;font-weight:700;color:#666;outline:none;border:none;cursor:text;border-radius:4px}
.m-group-title:focus{background:#fff;color:#1a1a24}
.m-group-del{position:absolute;top:-10px;right:-10px;width:22px;height:22px;border-radius:50%;background:#ef4444;color:#fff;border:none;cursor:pointer;font-size:12px;display:none;align-items:center;justify-content:center;line-height:1}
.m-group:hover .m-group-del{display:flex}

/* -- Right panel (directory browser) -- */
.m-panel{position:fixed;top:0;right:0;width:320px;height:100%;background:#fff;border-left:1px solid #e0e0e0;z-index:150;display:flex;flex-direction:column;transform:translateX(100%);transition:transform .25s ease;box-shadow:-4px 0 24px rgba(0,0,0,0.08)}
.m-panel.open{transform:translateX(0)}
.m-panel-toggle{position:fixed;top:50%;right:0;transform:translateY(-50%);z-index:151;background:#1a1a24;color:#aaa;border:none;padding:8px 4px;border-radius:8px 0 0 8px;cursor:pointer;font-size:14px;transition:all .15s}
.m-panel-toggle:hover{color:#ff8c00;background:#111}
.m-panel-toggle.shifted{right:320px}
.m-panel-head{padding:14px 16px;border-bottom:1px solid #eee;display:flex;flex-direction:column;gap:8px;flex-shrink:0}
.m-panel-title{font-size:14px;font-weight:800;color:#1a1a24}
.m-panel-search{width:100%;padding:7px 10px;border:1px solid #ddd;border-radius:8px;font-size:12px;outline:none;background:#fafafa}
.m-panel-search:focus{border-color:#ff8c00;background:#fff}
.m-panel-cats{display:flex;gap:4px;flex-wrap:wrap}
.m-panel-cat-btn{padding:3px 8px;border-radius:6px;border:1px solid #ddd;background:#fff;font-size:10px;font-weight:600;cursor:pointer;color:#666;transition:all .12s;white-space:nowrap}
.m-panel-cat-btn:hover,.m-panel-cat-btn.active{background:#ff8c00;color:#000;border-color:#ff8c00}
.m-panel-list{flex:1;overflow-y:auto;padding:8px}
.m-panel-item{padding:10px 12px;border-radius:8px;cursor:grab;transition:background .12s;border:1px solid transparent;margin-bottom:4px;position:relative}
.m-panel-item:hover{background:#f8f6ff;border-color:#e8e4f0}
.m-panel-item.on-canvas{opacity:0.5}
.m-panel-item.on-canvas::after{content:'\2713';position:absolute;top:10px;right:12px;color:#22c55e;font-weight:800;font-size:14px}
.m-panel-item-host{font-size:10px;color:#999;font-weight:600}
.m-panel-item-title{font-size:12px;font-weight:700;color:#1a1a24;margin-top:1px}
.m-panel-item-meta{font-size:10px;color:#888;margin-top:3px;display:flex;gap:6px}

/* -- Connection label -- */
.m-conn-label{position:absolute;background:#fff;border:1px solid #ddd;border-radius:6px;padding:2px 8px;font-size:10px;font-weight:600;color:#666;cursor:text;outline:none;z-index:8;white-space:nowrap;box-shadow:0 1px 4px rgba(0,0,0,0.06)}
.m-conn-label:focus{border-color:#ff8c00}
.m-conn-label-del{position:absolute;top:-8px;right:-8px;width:16px;height:16px;border-radius:50%;background:#ef4444;color:#fff;border:none;cursor:pointer;font-size:9px;display:none;align-items:center;justify-content:center;line-height:1}
.m-conn-label:hover .m-conn-label-del{display:flex}

/* -- Zoom indicator -- */
.m-zoom{position:fixed;bottom:14px;left:60px;z-index:200;display:flex;gap:4px;align-items:center}
.m-zoom button{background:#1a1a24;border:none;color:#aaa;width:28px;height:28px;border-radius:8px;cursor:pointer;font-size:16px;font-weight:700;display:flex;align-items:center;justify-content:center}
.m-zoom button:hover{color:#ff8c00}
.m-zoom span{font-size:11px;color:#666;font-weight:600;min-width:40px;text-align:center}

/* -- Search overlay for Add Site tool -- */
.m-search-overlay{position:fixed;top:0;left:0;width:100%;height:100%;background:rgba(0,0,0,0.5);z-index:300;display:none;align-items:flex-start;justify-content:center;padding-top:120px}
.m-search-overlay.open{display:flex}
.m-search-box{background:#fff;border-radius:14px;width:420px;max-height:500px;box-shadow:0 12px 40px rgba(0,0,0,0.3);display:flex;flex-direction:column;overflow:hidden}
.m-search-input{padding:16px 20px;border:none;font-size:16px;font-weight:600;outline:none;border-bottom:1px solid #eee;font-family:Inter,sans-serif}
.m-search-results{flex:1;overflow-y:auto;padding:8px}
.m-search-row{padding:10px 14px;border-radius:8px;cursor:pointer;transition:background .1s}
.m-search-row:hover{background:#f5f3ff}
.m-search-row-host{font-size:10px;color:#999;font-weight:600}
.m-search-row-title{font-size:13px;font-weight:700;color:#1a1a24}
</style>
</head>
<body>

<!-- Grid + Lines canvas -->
<canvas id="mesh-canvas"></canvas>

<!-- Item container (transformed by pan/zoom) -->
<div id="mesh-world"></div>

''' + navbar_html('mesh', 'mesh-lang-sel', 'meshSetLang(this.value)',
    extra_right='<div class="m-topbar-btns"><button onclick="meshClearCanvas()">Clear Canvas</button><button onclick="meshExportImage()">Export PNG</button></div>') + '''

<!-- Toolbar -->
<div class="m-toolbar">
  <button class="m-tool active" data-tool="select" title="Select (V)"><svg viewBox="0 0 24 24"><path d="M3 3l7.07 16.97 2.51-7.39 7.39-2.51z"/></svg></button>
  <button class="m-tool" data-tool="site" title="Add Site (S)"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="16"/><line x1="8" y1="12" x2="16" y2="12"/></svg></button>
  <button class="m-tool" data-tool="note" title="Sticky Note (N)"><svg viewBox="0 0 24 24"><path d="M16 3H5a2 2 0 00-2 2v14a2 2 0 002 2h14a2 2 0 002-2V8z"/><polyline points="14 3 14 8 21 8"/></svg></button>
  <button class="m-tool" data-tool="line" title="Draw Line (L)"><svg viewBox="0 0 24 24"><line x1="5" y1="19" x2="19" y2="5"/><circle cx="5" cy="19" r="2"/><circle cx="19" cy="5" r="2"/></svg></button>
  <button class="m-tool" data-tool="group" title="Group Box (G)"><svg viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="2" stroke-dasharray="4 2"/></svg></button>
  <div class="m-tool-sep"></div>
  <button class="m-tool" data-tool="eraser" title="Eraser (E)"><svg viewBox="0 0 24 24"><path d="M20 20H7L3 16l9-9 8 8-4 4"/><line x1="6" y1="11" x2="13" y2="18"/></svg></button>
</div>

<!-- Zoom controls -->
<div class="m-zoom">
  <button onclick="meshZoom(-0.15)" title="Zoom out">-</button>
  <span id="mesh-zoom-label">100%</span>
  <button onclick="meshZoom(0.15)" title="Zoom in">+</button>
  <button onclick="meshResetView()" title="Reset view" style="font-size:11px;width:auto;padding:0 8px">Fit</button>
</div>

<!-- Top bar (integrated into condo-nav above) -->

<!-- Right panel toggle -->
<button class="m-panel-toggle" id="mesh-panel-toggle" onclick="meshTogglePanel()">&#9664;</button>

<!-- Right panel: directory browser -->
<div class="m-panel" id="mesh-panel">
  <div class="m-panel-head">
    <div class="m-panel-title">Directory</div>
    <input class="m-panel-search" id="mesh-panel-search" placeholder="Search sites..." oninput="meshFilterPanel()">
    <div class="m-panel-cats" id="mesh-panel-cats"></div>
  </div>
  <div class="m-panel-list" id="mesh-panel-list"></div>
</div>

<!-- Search overlay for Add Site tool -->
<div class="m-search-overlay" id="mesh-search-overlay" onclick="if(event.target===this)meshCloseSearch()">
  <div class="m-search-box">
    <input class="m-search-input" id="mesh-search-input" placeholder="Search directory..." oninput="meshSearchSites()">
    <div class="m-search-results" id="mesh-search-results"></div>
  </div>
</div>

<script>
// ═══════════════════════════════════════════════════════════════
// .condo Mesh -- Collaborative Canvas
// ═══════════════════════════════════════════════════════════════

// -- i18n -----------------------------------------------------
function _gc(){var m=document.cookie.match(/(?:^|; )condo-lang=([^;]*)/);return m?m[1]:null}
function _sc(l){document.cookie='condo-lang='+l+';path=/;max-age=31536000;SameSite=Lax'}
var _mLang=_gc()||localStorage.getItem('condo-lang')||(navigator.language.startsWith('ja')?'ja':navigator.language.startsWith('zh')?'zh':navigator.language.startsWith('fr')?'fr':navigator.language.startsWith('it')?'it':navigator.language.startsWith('de')?'de':navigator.language.startsWith('ko')?'ko':navigator.language.startsWith('es')?'es':'en');
if(_gc())localStorage.setItem('condo-lang',_gc());
(function(){var s=document.getElementById('mesh-lang-sel');if(s)s.value=_mLang})();
function meshSetLang(l){_mLang=l;localStorage.setItem('condo-lang',l);_sc(l);document.getElementById('mesh-lang-sel').value=l;meshRenderAll()}

var _mCats={};
var _mDir=[];

function _catName(slug){
  if(!slug)return '';
  var cat=_mCats[slug];
  if(cat){var s=cat['slug_'+_mLang];if(s)return s}
  return slug.replace(/_/g,' ').replace(/-/g,' ')
}

function esc(s){if(!s)return '';var d=document.createElement('div');d.textContent=s;return d.innerHTML}

// -- Category colors ------------------------------------------
var _catColors={};
var _catPalette=['#6366f1','#8b5cf6','#d946ef','#ec4899','#f43f5e','#ef4444','#f97316','#f59e0b','#eab308','#84cc16','#22c55e','#14b8a6','#06b6d4','#3b82f6','#2563eb','#7c3aed'];
function catColor(slug){
  if(_catColors[slug])return _catColors[slug];
  var keys=Object.keys(_catColors);
  _catColors[slug]=_catPalette[keys.length%_catPalette.length];
  return _catColors[slug]
}

// -- Canvas state ---------------------------------------------
var ST={items:[],connections:[],viewX:0,viewY:0,zoom:1};
var _tool='select';
var _selected=null;
var _dragging=null;
var _dragOff={x:0,y:0};
var _panning=false;
var _panStart={x:0,y:0};
var _lineStart=null;
var _groupStart=null;
var _groupEl=null;
var _dirty=false;
var _noteColors=['#fef08a','#fda4af','#93c5fd','#86efac','#c4b5fd'];
var _noteIdx=0;
var _resizing=null;
var _resizeStart={x:0,y:0,w:0,h:0};

// -- Persistence ----------------------------------------------
function saveState(){
  try{localStorage.setItem('condo-mesh-state',JSON.stringify(ST))}catch(e){}
  _dirty=false
}

function loadState(){
  try{
    var raw=localStorage.getItem('condo-mesh-state');
    if(raw){
      var s=JSON.parse(raw);
      ST.items=s.items||[];
      ST.connections=s.connections||[];
      ST.viewX=s.viewX||0;
      ST.viewY=s.viewY||0;
      ST.zoom=s.zoom||1;
    }
  }catch(e){}
}

// Auto-save every 5s when dirty
setInterval(function(){if(_dirty)saveState()},5000);

// -- Viewport -------------------------------------------------
var _canvas,_ctx,_world;

function applyTransform(){
  _world.style.transform='translate('+ST.viewX+'px,'+ST.viewY+'px) scale('+ST.zoom+')';
  document.getElementById('mesh-zoom-label').textContent=Math.round(ST.zoom*100)+'%';
  drawCanvas()
}

function meshZoom(delta){
  var old=ST.zoom;
  ST.zoom=Math.max(0.1,Math.min(4,ST.zoom+delta));
  var cx=window.innerWidth/2;
  var cy=window.innerHeight/2;
  ST.viewX=cx-(cx-ST.viewX)*(ST.zoom/old);
  ST.viewY=cy-(cy-ST.viewY)*(ST.zoom/old);
  applyTransform();
  _dirty=true
}

function meshResetView(){
  ST.zoom=1;ST.viewX=window.innerWidth/2-400;ST.viewY=window.innerHeight/2-300;
  applyTransform();
  _dirty=true
}

// Screen coords to world coords
function s2w(sx,sy){
  return{x:(sx-ST.viewX)/ST.zoom,y:(sy-ST.viewY)/ST.zoom}
}

// -- Grid drawing ---------------------------------------------
function drawCanvas(){
  var W=_canvas.width=window.innerWidth;
  var H=_canvas.height=window.innerHeight;
  _ctx.clearRect(0,0,W,H);

  // Background
  _ctx.fillStyle='#f0f0f0';
  _ctx.fillRect(0,0,W,H);

  // Dot grid
  var spacing=40*ST.zoom;
  if(spacing>6){
    var offX=ST.viewX%spacing;
    var offY=ST.viewY%spacing;
    _ctx.fillStyle='rgba(0,0,0,0.08)';
    for(var x=offX;x<W;x+=spacing){
      for(var y=offY;y<H;y+=spacing){
        _ctx.beginPath();
        _ctx.arc(x,y,1,0,Math.PI*2);
        _ctx.fill()
      }
    }
  }

  // Draw connection lines
  ST.connections.forEach(function(conn){
    var a=findItem(conn.from);
    var b=findItem(conn.to);
    if(!a||!b)return;
    var ac=itemCenter(a);
    var bc=itemCenter(b);
    // Transform to screen
    var ax=ac.x*ST.zoom+ST.viewX;
    var ay=ac.y*ST.zoom+ST.viewY;
    var bx=bc.x*ST.zoom+ST.viewX;
    var by=bc.y*ST.zoom+ST.viewY;
    // Bezier
    var mx=(ax+bx)/2;
    var my=(ay+by)/2;
    var dx=bx-ax;
    var cx1=ax+dx*0.3;
    var cy1=ay-Math.abs(dx)*0.15;
    var cx2=bx-dx*0.3;
    var cy2=by-Math.abs(dx)*0.15;
    // Color from source item
    var col=a.color||'#999';
    _ctx.strokeStyle=col;
    _ctx.lineWidth=2*ST.zoom;
    _ctx.globalAlpha=0.6;
    _ctx.beginPath();
    _ctx.moveTo(ax,ay);
    _ctx.bezierCurveTo(cx1,cy1,cx2,cy2,bx,by);
    _ctx.stroke();
    _ctx.globalAlpha=1;

    // Position label div
    var lbl=document.getElementById('conn-'+conn.id);
    if(lbl){
      lbl.style.left=(mx-30)+'px';
      lbl.style.top=(my-10)+'px'
    }
  })
}

function findItem(id){return ST.items.find(function(i){return i.id===id})}

function itemCenter(item){
  var w=item.w||200;
  var h=item.h||120;
  return{x:item.x+w/2,y:item.y+h/2}
}

// -- Tool switching -------------------------------------------
document.querySelectorAll('.m-tool[data-tool]').forEach(function(btn){
  btn.addEventListener('click',function(){
    setTool(btn.dataset.tool)
  })
});

function setTool(t){
  _tool=t;
  _lineStart=null;
  document.querySelectorAll('.m-tool[data-tool]').forEach(function(b){b.classList.toggle('active',b.dataset.tool===t)});
  document.body.style.cursor=t==='eraser'?'crosshair':t==='note'?'crosshair':t==='group'?'crosshair':t==='line'?'crosshair':'default';
  if(t==='site'){meshOpenSearch()}
}

// -- Keyboard shortcuts ---------------------------------------
document.addEventListener('keydown',function(e){
  if(e.target.tagName==='INPUT'||e.target.isContentEditable)return;
  if(e.key==='v'||e.key==='V')setTool('select');
  else if(e.key==='s'||e.key==='S')setTool('site');
  else if(e.key==='n'||e.key==='N')setTool('note');
  else if(e.key==='l'||e.key==='L')setTool('line');
  else if(e.key==='g'||e.key==='G')setTool('group');
  else if(e.key==='e'||e.key==='E')setTool('eraser');
  else if(e.key==='Delete'||e.key==='Backspace'){
    if(_selected){removeItem(_selected);_selected=null}
  }
  else if(e.key==='a'&&(e.ctrlKey||e.metaKey)){
    e.preventDefault();
    ST.items.forEach(function(i){selectItem(i.id)})
  }
  else if(e.key==='Escape'){
    _selected=null;
    _lineStart=null;
    meshCloseSearch();
    deselectAll()
  }
});

// -- Mouse interaction on canvas background -------------------
document.addEventListener('mousedown',function(e){
  if(e.target.closest('.m-toolbar,.condo-nav,.m-panel,.m-zoom,.m-search-overlay,.m-conn-label'))return;
  var w=s2w(e.clientX,e.clientY);

  // Middle click always pans
  if(e.button===1){
    _panning=true;
    _panStart={x:e.clientX-ST.viewX,y:e.clientY-ST.viewY};
    e.preventDefault();
    return
  }

  // Check if clicking on an item
  var hitItem=itemAtScreen(e.clientX,e.clientY);

  if(_tool==='eraser'){
    if(hitItem){removeItem(hitItem.id);_dirty=true}
    return
  }

  if(_tool==='line'){
    if(hitItem){
      if(!_lineStart){
        _lineStart=hitItem.id;
        selectItem(hitItem.id)
      }else if(_lineStart!==hitItem.id){
        addConnection(_lineStart,hitItem.id);
        _lineStart=null;
        deselectAll();
        _dirty=true
      }
    }
    return
  }

  if(_tool==='note'&&!hitItem){
    addNote(w.x,w.y);
    _dirty=true;
    return
  }

  if(_tool==='group'&&!hitItem){
    _groupStart={x:w.x,y:w.y};
    var grp=document.createElement('div');
    grp.className='m-group';
    grp.style.left=w.x+'px';
    grp.style.top=w.y+'px';
    grp.style.width='1px';
    grp.style.height='1px';
    grp.style.borderColor='#ff8c00';
    _world.appendChild(grp);
    _groupEl=grp;
    return
  }

  if(hitItem){
    if(_tool==='select'){
      selectItem(hitItem.id);
      _dragging=hitItem;
      _dragOff={x:w.x-hitItem.x,y:w.y-hitItem.y};
    }
    return
  }

  // Click on empty space -> pan
  _panning=true;
  _panStart={x:e.clientX-ST.viewX,y:e.clientY-ST.viewY};
  deselectAll()
});

document.addEventListener('mousemove',function(e){
  if(_panning){
    ST.viewX=e.clientX-_panStart.x;
    ST.viewY=e.clientY-_panStart.y;
    applyTransform();
    _dirty=true;
    return
  }
  if(_dragging){
    var w=s2w(e.clientX,e.clientY);
    var dx=w.x-_dragOff.x-_dragging.x;
    var dy=w.y-_dragOff.y-_dragging.y;
    _dragging.x=w.x-_dragOff.x;
    _dragging.y=w.y-_dragOff.y;
    if(_dragging.type==='group'){
      ST.items.forEach(function(child){
        if(child.groupId===_dragging.id){
          child.x+=dx;child.y+=dy;
          positionEl(child)
        }
      })
    }
    positionEl(_dragging);
    drawCanvas();
    _dirty=true;
    return
  }
  if(_groupEl&&_groupStart){
    var w=s2w(e.clientX,e.clientY);
    var x=Math.min(_groupStart.x,w.x);
    var y=Math.min(_groupStart.y,w.y);
    var gw=Math.abs(w.x-_groupStart.x);
    var gh=Math.abs(w.y-_groupStart.y);
    _groupEl.style.left=x+'px';
    _groupEl.style.top=y+'px';
    _groupEl.style.width=gw+'px';
    _groupEl.style.height=gh+'px';
    return
  }
  if(_resizing){
    var dx=e.clientX-_resizeStart.x;
    var dy=e.clientY-_resizeStart.y;
    var nw=Math.max(100,_resizeStart.w+dx/ST.zoom);
    var nh=Math.max(60,_resizeStart.h+dy/ST.zoom);
    _resizing.w=nw;
    _resizing.h=nh;
    var el=document.getElementById('item-'+_resizing.id);
    if(el){el.style.width=nw+'px';el.style.minHeight=nh+'px'}
    _dirty=true;
    return
  }
});

document.addEventListener('mouseup',function(e){
  if(_panning){_panning=false;return}
  if(_dragging){
    var el=document.getElementById('item-'+_dragging.id);
    if(el)el.classList.remove('dragging');
    assignToGroup(_dragging);
    _dragging=null;
    _dirty=true;
    return
  }
  if(_groupEl&&_groupStart){
    var w=s2w(e.clientX,e.clientY);
    var x=Math.min(_groupStart.x,w.x);
    var y=Math.min(_groupStart.y,w.y);
    var gw=Math.abs(w.x-_groupStart.x);
    var gh=Math.abs(w.y-_groupStart.y);
    _world.removeChild(_groupEl);
    _groupEl=null;
    if(gw>40&&gh>40){
      addGroup(x,y,gw,gh);
      _dirty=true
    }
    _groupStart=null;
    return
  }
  if(_resizing){_resizing=null;return}
});

// Scroll wheel zoom
document.addEventListener('wheel',function(e){
  if(e.target.closest('.m-panel,.m-search-overlay'))return;
  e.preventDefault();
  var old=ST.zoom;
  var delta=e.deltaY>0?-0.08:0.08;
  ST.zoom=Math.max(0.1,Math.min(4,ST.zoom+delta));
  ST.viewX=e.clientX-(e.clientX-ST.viewX)*(ST.zoom/old);
  ST.viewY=e.clientY-(e.clientY-ST.viewY)*(ST.zoom/old);
  applyTransform();
  _dirty=true
},{passive:false});

// Double-click on empty space -> add note
document.addEventListener('dblclick',function(e){
  if(e.target.closest('.m-toolbar,.condo-nav,.m-panel,.m-zoom,.m-search-overlay,.m-conn-label,.m-note,.m-card,.m-group'))return;
  var w=s2w(e.clientX,e.clientY);
  addNote(w.x,w.y);
  _dirty=true
});

// -- Hit testing ----------------------------------------------
function itemAtScreen(sx,sy){
  var w=s2w(sx,sy);
  for(var i=ST.items.length-1;i>=0;i--){
    var it=ST.items[i];
    var iw=it.w||(it.type==='site'?240:it.type==='note'?180:it.w||200);
    var ih=it.h||(it.type==='site'?120:it.type==='note'?120:it.h||100);
    if(w.x>=it.x&&w.x<=it.x+iw&&w.y>=it.y&&w.y<=it.y+ih){
      return it
    }
  }
  return null
}

// -- Item management ------------------------------------------
var _idCounter=Date.now();
function genId(){return 'm'+(_idCounter++)}

function addSiteToCanvas(siteData,x,y){
  if(ST.items.find(function(i){return i.type==='site'&&i.hostname===siteData.hostname}))return;
  var cats=siteData.categories||[];
  var color=cats.length?catColor(cats[0]):'#999';
  var item={
    id:genId(),type:'site',x:x,y:y,w:240,h:0,
    hostname:siteData.hostname,
    title:siteData.title||siteData.hostname,
    url:siteData.url,
    rating:siteData.rating||0,
    categories:cats,
    keywords:(siteData.keywords||[]).slice(0,8),
    keywords_ja:siteData.keywords_ja||{},
    keywords_zh:siteData.keywords_zh||{},
    categories_ja:siteData.categories_ja||{},
    categories_zh:siteData.categories_zh||{},
    categories_fr:siteData.categories_fr||{},
    categories_it:siteData.categories_it||{},
    categories_de:siteData.categories_de||{},
    color:color
  };
  ST.items.push(item);
  renderItem(item);
  updatePanelMarkers();
  _dirty=true
}

function addNote(x,y){
  var color=_noteColors[_noteIdx%_noteColors.length];
  _noteIdx++;
  var angle=Math.round((Math.random()*6-3)*10)/10;
  var item={
    id:genId(),type:'note',x:x,y:y,w:180,h:120,
    text:'',color:color,angle:angle
  };
  ST.items.push(item);
  renderItem(item);
  _dirty=true;
  setTimeout(function(){
    var el=document.querySelector('#item-'+item.id+' .m-note-text');
    if(el)el.focus()
  },50)
}

function addGroup(x,y,w,h){
  var item={
    id:genId(),type:'group',x:x,y:y,w:w,h:h,
    title:'Group',color:'#999'
  };
  ST.items.push(item);
  renderItem(item);
  ST.items.forEach(function(child){
    if(child.id!==item.id&&child.type!=='group'){
      assignToGroup(child)
    }
  });
  _dirty=true
}

function addConnection(fromId,toId){
  if(ST.connections.find(function(c){return(c.from===fromId&&c.to===toId)||(c.from===toId&&c.to===fromId)}))return;
  var conn={id:genId(),from:fromId,to:toId,label:''};
  ST.connections.push(conn);
  renderConnLabel(conn);
  drawCanvas()
}

function removeItem(id){
  ST.items=ST.items.filter(function(i){return i.id!==id});
  ST.connections=ST.connections.filter(function(c){
    if(c.from===id||c.to===id){
      var lbl=document.getElementById('conn-'+c.id);
      if(lbl)lbl.remove();
      return false
    }
    return true
  });
  ST.items.forEach(function(i){if(i.groupId===id)delete i.groupId});
  var el=document.getElementById('item-'+id);
  if(el)el.remove();
  updatePanelMarkers();
  drawCanvas();
  _dirty=true
}

function removeConnection(connId){
  ST.connections=ST.connections.filter(function(c){return c.id!==connId});
  var lbl=document.getElementById('conn-'+connId);
  if(lbl)lbl.remove();
  drawCanvas();
  _dirty=true
}

function selectItem(id){
  deselectAll();
  _selected=id;
  var el=document.getElementById('item-'+id);
  if(el)el.classList.add('selected')
}

function deselectAll(){
  _selected=null;
  document.querySelectorAll('.selected').forEach(function(e){e.classList.remove('selected')})
}

function assignToGroup(item){
  if(item.type==='group')return;
  var best=null;
  ST.items.forEach(function(g){
    if(g.type!=='group')return;
    if(item.x>=g.x&&item.y>=g.y&&item.x<g.x+(g.w||200)&&item.y<g.y+(g.h||200)){
      best=g
    }
  });
  if(best)item.groupId=best.id;
  else delete item.groupId
}

// -- Rendering ------------------------------------------------
function positionEl(item){
  var el=document.getElementById('item-'+item.id);
  if(!el)return;
  el.style.left=item.x+'px';
  el.style.top=item.y+'px'
}

function renderItem(item){
  var old=document.getElementById('item-'+item.id);
  if(old)old.remove();

  if(item.type==='site')renderSiteCard(item);
  else if(item.type==='note')renderNote(item);
  else if(item.type==='group')renderGroup(item)
}

function renderSiteCard(item){
  var el=document.createElement('div');
  el.className='m-card';
  el.id='item-'+item.id;
  el.style.left=item.x+'px';
  el.style.top=item.y+'px';
  el.style.borderColor=item.color||'#e0e0e0';

  var ratingColor=item.rating>7?'#22c55e':item.rating>4?'#eab308':'#999';
  var catsHtml=(item.categories||[]).map(function(c){
    var col=catColor(c);
    return '<span class="m-card-cat" style="background:'+col+'22;color:'+col+'">'+esc(_catName(c))+'</span>'
  }).join('');

  var safeUrl=esc(item.url||'');
  var safeHost=esc(item.hostname||'');
  el.innerHTML=
    '<div class="m-card-actions">'+
      '<button class="m-card-act" title="Open" onclick="event.stopPropagation();window.open(\''+safeUrl+'\',\'_blank&apos;)">&#8599;</button>'+
      '<button class="m-card-act" title="Terminal" onclick="event.stopPropagation();window.open(\'/terminal\',\'_blank&apos;)">&#9641;</button>'+
      '<button class="m-card-act" title="X-Ray" onclick="event.stopPropagation();window.open(\'/xray?host='+safeHost+'\',\'_blank&apos;)">&#128269;</button>'+
      '<button class="m-card-act" title="Remove" onclick="event.stopPropagation();removeItem(\''+item.id+'&apos;)">&#10005;</button>'+
    '</div>'+
    '<div class="m-card-head">'+
      '<div class="m-card-host">'+esc(item.hostname)+'</div>'+
      '<div class="m-card-title">'+esc(item.title)+'</div>'+
    '</div>'+
    '<div class="m-card-body">'+
      '<div class="m-card-rating" style="color:'+ratingColor+'">&#9733; '+item.rating.toFixed(1)+'</div>'+
      '<div class="m-card-cats">'+catsHtml+'</div>'+
    '</div>';

  el.addEventListener('mousedown',function(e){
    if(e.target.closest('.m-card-act,.m-card-cat'))return;
    e.stopPropagation();
    if(_tool==='eraser'){removeItem(item.id);_dirty=true;return}
    if(_tool==='line'){
      if(!_lineStart){_lineStart=item.id;selectItem(item.id)}
      else if(_lineStart!==item.id){addConnection(_lineStart,item.id);_lineStart=null;deselectAll();_dirty=true}
      return
    }
    selectItem(item.id);
    _dragging=item;
    var w=s2w(e.clientX,e.clientY);
    _dragOff={x:w.x-item.x,y:w.y-item.y};
    el.classList.add('dragging')
  });

  _world.appendChild(el);
  item.h=el.offsetHeight||120
}

function renderNote(item){
  var el=document.createElement('div');
  el.className='m-note';
  el.id='item-'+item.id;
  el.style.left=item.x+'px';
  el.style.top=item.y+'px';
  el.style.width=(item.w||180)+'px';
  el.style.minHeight=(item.h||120)+'px';
  el.style.background=item.color||'#fef08a';
  el.style.transform='rotate('+(item.angle||0)+'deg)';

  el.innerHTML=
    '<button class="m-note-del" onclick="event.stopPropagation();removeItem(\''+item.id+'&apos;)">&times;</button>'+
    '<div class="m-note-text" contenteditable="true">'+esc(item.text||'')+'</div>'+
    '<div class="m-note-resize">&#8690;</div>';

  el.querySelector('.m-note-text').addEventListener('input',function(){
    item.text=this.textContent;
    _dirty=true
  });

  el.querySelector('.m-note-resize').addEventListener('mousedown',function(e){
    e.stopPropagation();
    _resizing=item;
    _resizeStart={x:e.clientX,y:e.clientY,w:item.w||180,h:item.h||120}
  });

  el.addEventListener('mousedown',function(e){
    if(e.target.closest('.m-note-text,.m-note-del,.m-note-resize'))return;
    e.stopPropagation();
    if(_tool==='eraser'){removeItem(item.id);_dirty=true;return}
    if(_tool==='line'){
      if(!_lineStart){_lineStart=item.id;selectItem(item.id)}
      else if(_lineStart!==item.id){addConnection(_lineStart,item.id);_lineStart=null;deselectAll();_dirty=true}
      return
    }
    selectItem(item.id);
    _dragging=item;
    var w=s2w(e.clientX,e.clientY);
    _dragOff={x:w.x-item.x,y:w.y-item.y};
    el.classList.add('dragging')
  });

  _world.appendChild(el)
}

function renderGroup(item){
  var el=document.createElement('div');
  el.className='m-group';
  el.id='item-'+item.id;
  el.style.left=item.x+'px';
  el.style.top=item.y+'px';
  el.style.width=(item.w||200)+'px';
  el.style.height=(item.h||200)+'px';

  el.innerHTML=
    '<input class="m-group-title" value="'+esc(item.title||'Group')+'" onclick="event.stopPropagation()" oninput="meshUpdateGroupTitle(\''+item.id+'\',this.value)">'+
    '<button class="m-group-del" onclick="event.stopPropagation();removeItem(\''+item.id+'&apos;)">&times;</button>';

  el.addEventListener('mousedown',function(e){
    if(e.target.closest('.m-group-title,.m-group-del'))return;
    e.stopPropagation();
    if(_tool==='eraser'){removeItem(item.id);_dirty=true;return}
    selectItem(item.id);
    _dragging=item;
    var w=s2w(e.clientX,e.clientY);
    _dragOff={x:w.x-item.x,y:w.y-item.y};
    el.classList.add('dragging')
  });

  _world.appendChild(el)
}

function meshUpdateGroupTitle(id,val){
  var item=findItem(id);
  if(item){item.title=val;_dirty=true}
}

function renderConnLabel(conn){
  var old=document.getElementById('conn-'+conn.id);
  if(old)old.remove();
  var lbl=document.createElement('div');
  lbl.className='m-conn-label';
  lbl.id='conn-'+conn.id;
  lbl.contentEditable='true';
  lbl.textContent=conn.label||'';
  lbl.setAttribute('placeholder','label');
  lbl.addEventListener('input',function(){
    conn.label=this.textContent;
    _dirty=true
  });
  lbl.addEventListener('mousedown',function(e){e.stopPropagation()});
  var del=document.createElement('button');
  del.className='m-conn-label-del';
  del.textContent='x';
  del.addEventListener('click',function(e){e.stopPropagation();removeConnection(conn.id)});
  lbl.appendChild(del);
  document.body.appendChild(lbl)
}

// -- Full re-render -------------------------------------------
function meshRenderAll(){
  _world.innerHTML='';
  document.querySelectorAll('.m-conn-label').forEach(function(e){e.remove()});
  ST.items.filter(function(i){return i.type==='group'}).forEach(renderItem);
  ST.items.filter(function(i){return i.type!=='group'}).forEach(renderItem);
  ST.connections.forEach(renderConnLabel);
  drawCanvas();
  meshRenderPanel()
}

// -- Panel (directory browser) --------------------------------
var _panelOpen=false;
var _panelCatFilter='';

function meshTogglePanel(){
  _panelOpen=!_panelOpen;
  document.getElementById('mesh-panel').classList.toggle('open',_panelOpen);
  var btn=document.getElementById('mesh-panel-toggle');
  btn.classList.toggle('shifted',_panelOpen);
  btn.innerHTML=_panelOpen?'&#9654;':'&#9664;';
  if(_panelOpen)meshFilterPanel()
}

function meshRenderPanel(){
  var catsEl=document.getElementById('mesh-panel-cats');
  var slugs=Object.keys(_mCats).sort();
  var btns='<button class="m-panel-cat-btn'+(!_panelCatFilter?' active':'')+'" onclick="meshPanelCat(\\'\&apos;)">All</button>';
  slugs.slice(0,12).forEach(function(s){
    btns+='<button class="m-panel-cat-btn'+(_panelCatFilter===s?' active':'')+'" onclick="meshPanelCat(\''+s+'&apos;)">'+esc(_catName(s))+'</button>'
  });
  catsEl.innerHTML=btns;
  meshFilterPanel()
}

function meshPanelCat(slug){
  _panelCatFilter=slug;
  meshRenderPanel()
}

function meshFilterPanel(){
  var q=(document.getElementById('mesh-panel-search').value||'').toLowerCase();
  var list=document.getElementById('mesh-panel-list');
  list.innerHTML='';

  var onCanvas={};
  ST.items.forEach(function(i){if(i.type==='site')onCanvas[i.hostname]=true});

  var filtered=_mDir.filter(function(s){
    if(_panelCatFilter&&(s.categories||[]).indexOf(_panelCatFilter)<0)return false;
    if(q&&s.hostname.toLowerCase().indexOf(q)<0&&(s.title||'').toLowerCase().indexOf(q)<0)return false;
    return true
  });

  filtered.slice(0,100).forEach(function(s){
    var el=document.createElement('div');
    el.className='m-panel-item'+(onCanvas[s.hostname]?' on-canvas':'');
    el.draggable=true;
    el.innerHTML=
      '<div class="m-panel-item-host">'+esc(s.hostname)+'</div>'+
      '<div class="m-panel-item-title">'+esc(s.title||s.hostname)+'</div>'+
      '<div class="m-panel-item-meta"><span>&#9733; '+(s.rating||0).toFixed(1)+'</span><span>'+(s.categories||[]).length+' cats</span></div>';

    el.addEventListener('click',function(){
      if(!onCanvas[s.hostname]){
        var cx=(window.innerWidth/2-ST.viewX)/ST.zoom;
        var cy=(window.innerHeight/2-ST.viewY)/ST.zoom;
        addSiteToCanvas(s,cx-120+Math.random()*60,cy-60+Math.random()*60);
        meshFilterPanel()
      }
    });

    el.addEventListener('dragstart',function(e){
      e.dataTransfer.setData('text/plain',JSON.stringify(s));
      e.dataTransfer.effectAllowed='copy'
    });

    list.appendChild(el)
  })
}

function updatePanelMarkers(){
  if(_panelOpen)meshFilterPanel()
}

// Drop onto canvas
document.addEventListener('dragover',function(e){e.preventDefault();e.dataTransfer.dropEffect='copy'});
document.addEventListener('drop',function(e){
  e.preventDefault();
  if(e.target.closest('.m-panel'))return;
  try{
    var data=JSON.parse(e.dataTransfer.getData('text/plain'));
    if(data.hostname){
      var w=s2w(e.clientX,e.clientY);
      addSiteToCanvas(data,w.x-120,w.y-40)
    }
  }catch(ex){}
});

// -- Search overlay -------------------------------------------
function meshOpenSearch(){
  document.getElementById('mesh-search-overlay').classList.add('open');
  var inp=document.getElementById('mesh-search-input');
  inp.value='';
  inp.focus();
  meshSearchSites()
}

function meshCloseSearch(){
  document.getElementById('mesh-search-overlay').classList.remove('open');
  if(_tool==='site')setTool('select')
}

function meshSearchSites(){
  var q=(document.getElementById('mesh-search-input').value||'').toLowerCase();
  var container=document.getElementById('mesh-search-results');
  container.innerHTML='';

  var onCanvas={};
  ST.items.forEach(function(i){if(i.type==='site')onCanvas[i.hostname]=true});

  var results=_mDir.filter(function(s){
    if(onCanvas[s.hostname])return false;
    if(!q)return true;
    return s.hostname.toLowerCase().indexOf(q)>=0||(s.title||'').toLowerCase().indexOf(q)>=0||
      (s.keywords||[]).some(function(k){return k.toLowerCase().indexOf(q)>=0})
  });

  results.slice(0,20).forEach(function(s){
    var row=document.createElement('div');
    row.className='m-search-row';
    row.innerHTML='<div class="m-search-row-host">'+esc(s.hostname)+'</div>'+
      '<div class="m-search-row-title">'+esc(s.title||s.hostname)+'</div>';
    row.addEventListener('click',function(){
      var cx=(window.innerWidth/2-ST.viewX)/ST.zoom;
      var cy=(window.innerHeight/2-ST.viewY)/ST.zoom;
      addSiteToCanvas(s,cx-120+Math.random()*80-40,cy-60+Math.random()*80-40);
      meshCloseSearch()
    });
    container.appendChild(row)
  })
}

// -- Actions --------------------------------------------------
function meshClearCanvas(){
  if(!confirm('Clear the entire canvas? This cannot be undone.'))return;
  ST.items=[];
  ST.connections=[];
  _world.innerHTML='';
  document.querySelectorAll('.m-conn-label').forEach(function(e){e.remove()});
  updatePanelMarkers();
  drawCanvas();
  saveState()
}

function meshExportImage(){
  var margin=40;
  if(!ST.items.length){alert('Nothing to export');return}
  var minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;
  ST.items.forEach(function(it){
    var w=it.w||240;var h=it.h||120;
    if(it.x<minX)minX=it.x;
    if(it.y<minY)minY=it.y;
    if(it.x+w>maxX)maxX=it.x+w;
    if(it.y+h>maxY)maxY=it.y+h
  });
  var cw=maxX-minX+margin*2;
  var ch=maxY-minY+margin*2;
  var c=document.createElement('canvas');
  c.width=Math.min(cw,4000);c.height=Math.min(ch,4000);
  var cx=c.getContext('2d');
  cx.fillStyle='#f0f0f0';
  cx.fillRect(0,0,c.width,c.height);
  cx.fillStyle='rgba(0,0,0,0.06)';
  for(var x=0;x<c.width;x+=40)for(var y=0;y<c.height;y+=40){cx.beginPath();cx.arc(x,y,1,0,Math.PI*2);cx.fill()}
  ST.items.forEach(function(it){
    var ix=it.x-minX+margin;
    var iy=it.y-minY+margin;
    var iw=it.w||240;
    var ih=it.h||120;
    if(it.type==='site'){
      cx.fillStyle='#fff';
      cx.strokeStyle=it.color||'#ddd';
      cx.lineWidth=2;
      cx.beginPath();cx.roundRect(ix,iy,iw,ih,8);cx.fill();cx.stroke();
      cx.fillStyle='#1a1a24';cx.font='bold 12px Inter,sans-serif';
      cx.fillText(it.title||it.hostname,ix+12,iy+28,iw-24);
      cx.fillStyle='#888';cx.font='10px Inter,sans-serif';
      cx.fillText(it.hostname,ix+12,iy+44,iw-24)
    }else if(it.type==='note'){
      cx.fillStyle=it.color||'#fef08a';
      cx.beginPath();cx.roundRect(ix,iy,iw,ih,4);cx.fill();
      cx.fillStyle='rgba(0,0,0,0.6)';cx.font='11px Inter,sans-serif';
      var lines=(it.text||'').split('\\n');
      lines.forEach(function(l,li){cx.fillText(l,ix+10,iy+20+li*16,iw-20)})
    }else if(it.type==='group'){
      cx.strokeStyle='#bbb';cx.lineWidth=2;cx.setLineDash([6,4]);
      cx.beginPath();cx.roundRect(ix,iy,iw,ih,8);cx.stroke();
      cx.setLineDash([]);
      cx.fillStyle='#666';cx.font='bold 11px Inter,sans-serif';
      cx.fillText(it.title||'Group',ix+16,iy-4)
    }
  });
  ST.connections.forEach(function(conn){
    var a=findItem(conn.from);var b=findItem(conn.to);
    if(!a||!b)return;
    var ac=itemCenter(a);var bc=itemCenter(b);
    var ax=ac.x-minX+margin;var ay=ac.y-minY+margin;
    var bx=bc.x-minX+margin;var by=bc.y-minY+margin;
    cx.strokeStyle=a.color||'#999';cx.lineWidth=2;cx.globalAlpha=0.5;
    var dx=bx-ax;
    cx.beginPath();cx.moveTo(ax,ay);
    cx.bezierCurveTo(ax+dx*0.3,ay-Math.abs(dx)*0.15,bx-dx*0.3,by-Math.abs(dx)*0.15,bx,by);
    cx.stroke();cx.globalAlpha=1
  });
  var link=document.createElement('a');
  link.download='condo-mesh.png';
  link.href=c.toDataURL('image/png');
  link.click()
}

// -- Init -----------------------------------------------------
(async function(){
  _canvas=document.getElementById('mesh-canvas');
  _ctx=_canvas.getContext('2d');
  _world=document.getElementById('mesh-world');

  var [dirResp,catResp]=await Promise.all([fetch('/api/directory'),fetch('/api/categories')]);
  var dirData=await dirResp.json();
  _mDir=dirData.directory||dirData||[];
  _mCats=await catResp.json();

  Object.keys(_mCats).forEach(function(s){catColor(s)});

  loadState();

  if(!ST.items.length&&ST.viewX===0&&ST.viewY===0){
    ST.viewX=window.innerWidth/2-400;
    ST.viewY=window.innerHeight/2-300
  }

  applyTransform();
  meshRenderAll();

  window.addEventListener('resize',function(){drawCanvas()})
})();
</script>
</body>
</html>'''

DISPATCH_PAGE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>.condo Dispatch</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Noto+Sans+Mono:wght@700;900&display=swap');
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:Inter,sans-serif;background:#f3f3f3;color:#333;min-height:100vh;display:flex;flex-direction:column}

''' + navbar_css() + '''

.dispatch-layout{display:flex;flex:1;overflow:hidden}

.builder{width:30%;min-width:320px;max-width:420px;background:#1e1e2a;color:#c8c8d4;padding:0;display:flex;flex-direction:column;overflow-y:auto;flex-shrink:0}
.builder::-webkit-scrollbar{width:6px}
.builder::-webkit-scrollbar-track{background:transparent}
.builder::-webkit-scrollbar-thumb{background:#3a3a50;border-radius:3px}

.builder-header{padding:24px 24px 16px;border-bottom:1px solid #2e2e40}
.builder-header h2{font-family:'Noto Sans Mono',monospace;font-size:18px;font-weight:900;color:#fff;letter-spacing:-0.03em;margin-bottom:4px}
.builder-header small{font-size:11px;color:#6b6b80}

.builder-section{padding:18px 24px;border-bottom:1px solid #2e2e40}
.builder-section-title{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#8b8ba0;margin-bottom:12px}

.toggle-row{display:flex;align-items:center;justify-content:space-between;padding:8px 0}
.toggle-label{font-size:13px;color:#c8c8d4;font-weight:500}
.toggle-sub{font-size:10px;color:#6b6b80;margin-top:2px}
.toggle-switch{position:relative;width:44px;height:24px;flex-shrink:0}
.toggle-switch input{opacity:0;width:0;height:0}
.toggle-slider{position:absolute;cursor:pointer;inset:0;background:#3a3a50;border-radius:24px;transition:background .25s}
.toggle-slider:before{content:'';position:absolute;width:18px;height:18px;border-radius:50%;background:#888;left:3px;bottom:3px;transition:transform .25s,background .25s}
.toggle-switch input:checked+.toggle-slider{background:#6d28d9}
.toggle-switch input:checked+.toggle-slider:before{transform:translateX(20px);background:#fff}

.cat-filter{display:flex;flex-wrap:wrap;gap:6px;max-height:150px;overflow-y:auto;padding:4px 0}
.cat-pill{display:inline-block;padding:5px 12px;border-radius:16px;font-size:11px;font-weight:600;cursor:pointer;transition:all .2s;border:1.5px solid #3a3a50;color:#8b8ba0;background:transparent;user-select:none}
.cat-pill.active{border-color:#6d28d9;background:rgba(109,40,217,0.15);color:#b794f4}
.cat-pill:hover{border-color:#555}

.symbols-list{display:flex;flex-wrap:wrap;gap:4px}
.sym-chip{display:inline-flex;align-items:center;gap:4px;padding:4px 10px;border-radius:12px;font-family:'Noto Sans Mono',monospace;font-size:11px;font-weight:700;background:#2a2a3c;color:#ff8c00}
.sym-chip .sym-x{cursor:pointer;color:#666;font-size:12px;font-weight:900}
.sym-chip .sym-x:hover{color:#ff3b3b}

.opt-row{display:flex;gap:0;background:#2a2a3c;border-radius:10px;padding:3px;margin-bottom:8px}
.opt-btn{flex:1;padding:8px 10px;border-radius:8px;font-size:11px;font-weight:600;cursor:pointer;color:#6b6b80;text-align:center;transition:all .2s;border:none;background:transparent}
.opt-btn.active{background:#6d28d9;color:#fff}
.opt-btn:hover:not(.active){color:#c8c8d4}

.notes-area{width:100%;background:#2a2a3c;border:1px solid #3a3a50;border-radius:8px;color:#c8c8d4;font-family:Inter,sans-serif;font-size:12px;padding:10px;resize:vertical;min-height:60px;outline:none;transition:border-color .2s}
.notes-area:focus{border-color:#6d28d9}
.notes-area::placeholder{color:#555}

.gen-btn{width:100%;padding:14px;background:#6d28d9;color:#fff;border:none;border-radius:10px;font-size:14px;font-weight:700;cursor:pointer;transition:all .25s;letter-spacing:-0.01em;position:relative;overflow:hidden}
.gen-btn:hover{background:#7c3aed;transform:translateY(-1px);box-shadow:0 4px 16px rgba(109,40,217,0.3)}
.gen-btn:active{transform:translateY(0)}
.gen-btn:disabled{opacity:0.6;cursor:not-allowed;transform:none}
.gen-btn .spinner{display:none;width:18px;height:18px;border:2.5px solid rgba(255,255,255,0.3);border-top-color:#fff;border-radius:50%;animation:spin .7s linear infinite;margin:0 auto}
.gen-btn.loading .btn-text{display:none}
.gen-btn.loading .spinner{display:inline-block}
@keyframes spin{to{transform:rotate(360deg)}}

.preview{flex:1;background:#eaeaea;display:flex;flex-direction:column;overflow:hidden}
.preview-bar{padding:12px 24px;background:#fff;border-bottom:1px solid #ddd;display:flex;align-items:center;gap:12px;flex-shrink:0}
.preview-bar-title{font-size:13px;font-weight:700;color:#555;flex:1}
.preview-bar .action-btn{padding:7px 14px;border-radius:8px;font-size:11px;font-weight:600;cursor:pointer;border:1.5px solid #ddd;background:white;color:#555;transition:all .15s}
.preview-bar .action-btn:hover{border-color:#6d28d9;color:#6d28d9;background:#f5f3ff}
.preview-bar .action-btn.copied{border-color:#16a34a;color:#16a34a;background:#f0fdf4}
.preview-content{flex:1;overflow-y:auto;padding:32px;display:flex;justify-content:center}

.empty-state{display:flex;flex-direction:column;align-items:center;justify-content:center;height:100%;color:#aaa;text-align:center;padding:40px}
.empty-state .es-icon{font-size:48px;margin-bottom:16px;opacity:0.4}
.empty-state h3{font-size:16px;font-weight:700;color:#888;margin-bottom:8px}
.empty-state p{font-size:13px;max-width:300px;line-height:1.6}

.newsletter-frame{width:100%;max-width:640px;background:#fff;border-radius:8px;box-shadow:0 2px 20px rgba(0,0,0,0.08);overflow:hidden;min-height:200px}
.newsletter-inner{padding:0}
.newsletter-inner *{max-width:100%}

.toast{position:fixed;bottom:24px;left:50%;transform:translateX(-50%) translateY(60px);background:#171717;color:white;padding:10px 24px;border-radius:10px;font-size:13px;font-weight:600;transition:transform .3s cubic-bezier(.34,1.56,.64,1);z-index:100;pointer-events:none}
.toast.show{transform:translateX(-50%) translateY(0)}

@media(max-width:900px){
  .dispatch-layout{flex-direction:column}
  .builder{width:100%;max-width:none;max-height:50vh;border-right:none;border-bottom:1px solid #2e2e40}
  .preview-content{padding:16px}
}
</style>
</head>
<body>
''' + navbar_html('dispatch', 'd-lang-sel', 'dSetLang(this.value)') + '''

<div class="dispatch-layout">
  <div class="builder">
    <div class="builder-header">
      <h2 id="d-title">Dispatch</h2>
      <small id="d-subtitle">Compose your directory digest</small>
    </div>
    <div class="builder-section">
      <div class="builder-section-title" id="d-lbl-sources">Content Sources</div>
      <div class="toggle-row"><div><div class="toggle-label" id="d-lbl-directory">Directory Updates</div><div class="toggle-sub" id="d-sub-directory">New sites, rating changes</div></div><label class="toggle-switch"><input type="checkbox" id="src-directory" checked><span class="toggle-slider"></span></label></div>
      <div class="toggle-row"><div><div class="toggle-label" id="d-lbl-market">Market Movers</div><div class="toggle-sub" id="d-sub-market">From your watchlist</div></div><label class="toggle-switch"><input type="checkbox" id="src-market"><span class="toggle-slider"></span></label></div>
      <div class="toggle-row"><div><div class="toggle-label" id="d-lbl-trends">Category Trends</div><div class="toggle-sub" id="d-sub-trends">Keyword activity, growing categories</div></div><label class="toggle-switch"><input type="checkbox" id="src-trends" checked><span class="toggle-slider"></span></label></div>
      <div class="toggle-row"><div><div class="toggle-label" id="d-lbl-comparisons">Comparison Snapshots</div><div class="toggle-sub" id="d-sub-comparisons">Updates on tracked site groups</div></div><label class="toggle-switch"><input type="checkbox" id="src-comparisons"><span class="toggle-slider"></span></label></div>
      <div class="toggle-row"><div><div class="toggle-label" id="d-lbl-notes">Custom Notes</div><div class="toggle-sub" id="d-sub-notes">Add your own commentary</div></div><label class="toggle-switch"><input type="checkbox" id="src-notes" onchange="document.getElementById('notes-box').style.display=this.checked?'block':'none'"><span class="toggle-slider"></span></label></div>
      <div id="notes-box" style="display:none;margin-top:8px;"><textarea class="notes-area" id="custom-notes" placeholder="Add notes to include in the digest..." rows="3"></textarea></div>
    </div>
    <div class="builder-section">
      <div class="builder-section-title" id="d-lbl-catfilter">Category Filter</div>
      <div class="cat-filter" id="cat-filter-list"><span style="color:#6b6b80;font-size:12px;" id="d-cats-loading">Loading categories...</span></div>
    </div>
    <div class="builder-section">
      <div class="builder-section-title" id="d-lbl-companies">Companies (Watchlist)</div>
      <div class="symbols-list" id="symbols-list"><span style="color:#6b6b80;font-size:12px;" id="d-no-watchlist">No watchlist items</span></div>
    </div>
    <div class="builder-section">
      <div class="builder-section-title" id="d-lbl-style">Style</div>
      <div class="opt-row" id="style-row"><button class="opt-btn" data-val="brief" id="d-style-brief">Brief</button><button class="opt-btn active" data-val="standard" id="d-style-standard">Standard</button><button class="opt-btn" data-val="detailed" id="d-style-detailed">Detailed</button></div>
      <div class="builder-section-title" style="margin-top:12px" id="d-lbl-tone">Tone</div>
      <div class="opt-row" id="tone-row"><button class="opt-btn active" data-val="professional" id="d-tone-prof">Professional</button><button class="opt-btn" data-val="casual" id="d-tone-casual">Casual</button><button class="opt-btn" data-val="executive" id="d-tone-exec">Executive</button></div>
    </div>
    <div class="builder-section" style="border-bottom:none">
      <button class="gen-btn" id="gen-btn" onclick="generateDispatch()"><span class="btn-text" id="d-btn-generate">Generate Dispatch</span><span class="spinner"></span></button>
    </div>
  </div>
  <div class="preview">
    <div class="preview-bar">
      <div class="preview-bar-title" id="d-preview-title">Preview</div>
      <button class="action-btn" onclick="copyHTML()" id="d-btn-html">Copy HTML</button>
      <button class="action-btn" onclick="copyText()" id="d-btn-text">Copy Text</button>
      <button class="action-btn" onclick="saveDraft()" id="d-btn-draft">Save Draft</button>
    </div>
    <div class="preview-content" id="preview-area">
      <div class="empty-state" id="empty-state">
        <div class="es-icon">&#x1f4e8;</div>
        <h3 id="d-empty-title">No dispatch yet</h3>
        <p id="d-empty-desc">Configure your sources in the left panel and click Generate to compose your digest.</p>
      </div>
    </div>
  </div>
</div>
<div class="toast" id="toast"></div>
<script>
function _gc(){var m=document.cookie.match(/(?:^|; )condo-lang=([^;]*)/);return m?m[1]:null;}
function _sc(l){document.cookie='condo-lang='+l+';path=/;max-age=31536000;SameSite=Lax';}
var _dCk=_gc();
var _dLang=_dCk||localStorage.getItem('condo-lang')||(navigator.language.startsWith('ja')?'ja':navigator.language.startsWith('zh')?'zh':navigator.language.startsWith('fr')?'fr':navigator.language.startsWith('it')?'it':navigator.language.startsWith('de')?'de':navigator.language.startsWith('ko')?'ko':navigator.language.startsWith('es')?'es':'en');
if(_dCk)localStorage.setItem('condo-lang',_dCk);
var _dLocales=null;
var _dCats={};
fetch('/api/locales').then(function(r){return r.json();}).then(function(d){_dLocales=d;_applyLang();}).catch(function(){});
function _t(key){if(!_dLocales)return '';var l=_dLocales[_dLang]||_dLocales['en']||{};var f=_dLocales['en']||{};return l[key]||f[key]||'';}
function _catName(slug){
  if(!slug)return '';
  var cat=_dCats[slug];
  if(cat){var _s=cat['slug_'+_dLang];if(_s)return _s;}
  return slug.replace(/_/g,' ').replace(/-/g,' ');
}
function dSetLang(l){_dLang=l;localStorage.setItem('condo-lang',l);_sc(l);var s=document.getElementById('d-lang-sel');if(s)s.value=l;_applyLang();renderCatPills();}
function _applyLang(){
  if(!_dLocales)return;
  var s=document.getElementById('d-lang-sel');if(s)s.value=_dLang;
  var map={
    'nav-home':_t('landing_search')||'Home','nav-terminal':_t('landing_terminal')||'Terminal',
    'nav-profile':_t('landing_profile')||'Profile','nav-logout':_t('sign_out')||'Logout',
    'd-title':_t('dispatch_title')||'Dispatch','d-subtitle':_t('dispatch_subtitle')||'Compose your directory digest',
    'd-lbl-sources':_t('dispatch_sources')||'Content Sources',
    'd-lbl-directory':_t('dispatch_directory')||'Directory Updates','d-sub-directory':_t('dispatch_directory_sub')||'New sites, rating changes',
    'd-lbl-market':_t('dispatch_market')||'Market Movers','d-sub-market':_t('dispatch_market_sub')||'From your watchlist',
    'd-lbl-trends':_t('dispatch_trends')||'Category Trends','d-sub-trends':_t('dispatch_trends_sub')||'Keyword activity, growing categories',
    'd-lbl-comparisons':_t('dispatch_comparisons')||'Comparison Snapshots','d-sub-comparisons':_t('dispatch_comparisons_sub')||'Updates on tracked site groups',
    'd-lbl-notes':_t('dispatch_notes')||'Custom Notes','d-sub-notes':_t('dispatch_notes_sub')||'Add your own commentary',
    'd-lbl-catfilter':_t('dispatch_catfilter')||'Category Filter','d-lbl-companies':_t('dispatch_companies')||'Companies (Watchlist)',
    'd-lbl-style':_t('dispatch_style')||'Style','d-lbl-tone':_t('dispatch_tone')||'Tone',
    'd-style-brief':_t('dispatch_brief')||'Brief','d-style-standard':_t('dispatch_standard')||'Standard','d-style-detailed':_t('dispatch_detailed')||'Detailed',
    'd-tone-prof':_t('dispatch_professional')||'Professional','d-tone-casual':_t('dispatch_casual')||'Casual','d-tone-exec':_t('dispatch_executive')||'Executive',
    'd-btn-generate':_t('dispatch_generate')||'Generate Dispatch','d-preview-title':_t('dispatch_preview')||'Preview',
    'd-btn-html':_t('dispatch_copy_html')||'Copy HTML','d-btn-text':_t('dispatch_copy_text')||'Copy Text','d-btn-draft':_t('dispatch_save_draft')||'Save Draft',
    'd-empty-title':_t('dispatch_empty_title')||'No dispatch yet',
    'd-empty-desc':_t('dispatch_empty_desc')||'Configure your sources in the left panel and click Generate to compose your digest.'
  };
  for(var id in map){var el=document.getElementById(id);if(el)el.textContent=map[id];}
  var ph=document.getElementById('custom-notes');
  if(ph)ph.placeholder=_t('dispatch_notes_ph')||'Add notes to include in the digest...';
}
window._logout=function(){fetch('/api/auth/logout',{method:'POST',credentials:'include'}).then(function(){window.location='/login';});};
var _selectedCats=[];
var _selectedStyle='standard';
var _selectedTone='professional';
var _generatedHTML='';
var _generatedText='';
document.querySelectorAll('#style-row .opt-btn').forEach(function(btn){
  btn.addEventListener('click',function(){document.querySelectorAll('#style-row .opt-btn').forEach(function(b){b.classList.remove('active');});btn.classList.add('active');_selectedStyle=btn.dataset.val;});
});
document.querySelectorAll('#tone-row .opt-btn').forEach(function(btn){
  btn.addEventListener('click',function(){document.querySelectorAll('#tone-row .opt-btn').forEach(function(b){b.classList.remove('active');});btn.classList.add('active');_selectedTone=btn.dataset.val;});
});
async function loadCategories(){
  try{var resp=await fetch('/api/categories');_dCats=await resp.json();renderCatPills();}
  catch(e){document.getElementById('cat-filter-list').innerHTML='<span style="color:#ff3b3b;font-size:12px;">Failed to load</span>';}
}
function renderCatPills(){
  var el=document.getElementById('cat-filter-list');
  var slugs=Object.keys(_dCats).sort();
  if(!slugs.length){el.innerHTML='<span style="color:#6b6b80;font-size:12px;">'+(_t('dispatch_no_cats')||'No categories')+'</span>';return;}
  el.innerHTML='';
  slugs.forEach(function(slug){
    var pill=document.createElement('span');
    pill.className='cat-pill'+(_selectedCats.indexOf(slug)>=0?' active':'');
    pill.textContent=_catName(slug);
    pill.onclick=function(){var idx=_selectedCats.indexOf(slug);if(idx>=0){_selectedCats.splice(idx,1);pill.classList.remove('active');}else{_selectedCats.push(slug);pill.classList.add('active');}};
    el.appendChild(pill);
  });
}
function loadWatchlist(){
  var el=document.getElementById('symbols-list');
  var wl=[];try{wl=JSON.parse(localStorage.getItem('condo-watchlist')||'[]');}catch(e){}
  if(!wl.length){el.innerHTML='<span style="color:#6b6b80;font-size:12px;">'+(_t('dispatch_no_watchlist')||'No watchlist items. Add tickers in the Terminal.')+'</span>';return;}
  el.innerHTML='';
  wl.forEach(function(sym){
    var chip=document.createElement('span');chip.className='sym-chip';
    chip.innerHTML=sym+'<span class="sym-x" title="Remove">&times;</span>';
    chip.querySelector('.sym-x').onclick=function(){wl=wl.filter(function(s){return s!==sym;});localStorage.setItem('condo-watchlist',JSON.stringify(wl));loadWatchlist();};
    el.appendChild(chip);
  });
  var mktToggle=document.getElementById('src-market');
  if(mktToggle&&!mktToggle.checked)mktToggle.checked=true;
}
async function generateDispatch(){
  var btn=document.getElementById('gen-btn');btn.classList.add('loading');btn.disabled=true;
  var sources=[];
  if(document.getElementById('src-directory').checked)sources.push('directory');
  if(document.getElementById('src-market').checked)sources.push('market');
  if(document.getElementById('src-trends').checked)sources.push('trends');
  if(document.getElementById('src-comparisons').checked)sources.push('comparisons');
  var symbols=[];try{symbols=JSON.parse(localStorage.getItem('condo-watchlist')||'[]');}catch(e){}
  var customNotes='';
  if(document.getElementById('src-notes').checked){customNotes=document.getElementById('custom-notes').value.trim();}
  var payload={sources:sources,categories:_selectedCats,symbols:symbols,style:_selectedStyle,tone:_selectedTone,custom_notes:customNotes};
  try{
    var resp=await fetch('/api/dispatch/generate',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify(payload)});
    var data=await resp.json();
    if(data.error){showToast(data.error);btn.classList.remove('loading');btn.disabled=false;return;}
    _generatedHTML=data.html||'';_generatedText=data.text||'';
    renderPreview(_generatedHTML);
  }catch(e){showToast('Generation failed: '+e.message);}
  btn.classList.remove('loading');btn.disabled=false;
}
function renderPreview(html){document.getElementById('preview-area').innerHTML='<div class="newsletter-frame"><div class="newsletter-inner" id="newsletter-body">'+html+'</div></div>';}
function copyHTML(){
  if(!_generatedHTML){showToast(_t('dispatch_nothing')||'Nothing to copy');return;}
  navigator.clipboard.writeText(_generatedHTML).then(function(){var b=document.getElementById('d-btn-html');b.classList.add('copied');b.textContent=_t('dispatch_copied')||'Copied!';setTimeout(function(){b.classList.remove('copied');b.textContent=_t('dispatch_copy_html')||'Copy HTML';},2000);});
}
function copyText(){
  if(!_generatedText){showToast(_t('dispatch_nothing')||'Nothing to copy');return;}
  navigator.clipboard.writeText(_generatedText).then(function(){var b=document.getElementById('d-btn-text');b.classList.add('copied');b.textContent=_t('dispatch_copied')||'Copied!';setTimeout(function(){b.classList.remove('copied');b.textContent=_t('dispatch_copy_text')||'Copy Text';},2000);});
}
function saveDraft(){
  if(!_generatedHTML){showToast(_t('dispatch_nothing')||'Nothing to save');return;}
  var drafts=[];try{drafts=JSON.parse(localStorage.getItem('condo-dispatch-drafts')||'[]');}catch(e){}
  drafts.unshift({html:_generatedHTML,text:_generatedText,saved:new Date().toISOString(),style:_selectedStyle,tone:_selectedTone});
  if(drafts.length>10)drafts=drafts.slice(0,10);
  localStorage.setItem('condo-dispatch-drafts',JSON.stringify(drafts));
  showToast(_t('dispatch_draft_saved')||'Draft saved');
}
function showToast(msg){var t=document.getElementById('toast');t.textContent=msg;t.classList.add('show');setTimeout(function(){t.classList.remove('show');},2500);}
loadCategories();
loadWatchlist();
</script>
</body>
</html>'''


HTML_PAGE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>.condo</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:'Noto Sans',Arial,sans-serif;background:#fafafa;color:#1e1e1e;font-size:13px}
.container{max-width:900px;margin:0 auto}

.header{background:#000;padding:10px 20px;color:white;display:flex;align-items:center;gap:12px}
.header h1{font-size:20px;font-weight:800;letter-spacing:-0.04em;font-family:'Noto Sans Mono',Consolas,monospace}
.header .tagline{font-size:11px;color:#999}

.tabs{background:#1a1a1a;display:flex;gap:0;padding:0}
.tab{padding:8px 16px;cursor:pointer;color:#999;font-size:12px;font-weight:bold}
.tab:hover{background:#333;color:white}
.tab.active{background:#fafafa;color:#1e1e1e}
.panel{display:none;padding:16px 20px}.panel.active{display:block}

input[type=text],input[type=url],input[type=number],select{padding:6px 8px;border:1px solid #ccc;border-radius:3px;font-size:13px;width:100%;background:white;color:#1e1e1e}
input:focus{outline:none;border-color:#000;box-shadow:0 0 3px rgba(0,0,0,0.15)}
.btn{padding:6px 14px;background:#000;color:white;border:none;border-radius:3px;cursor:pointer;font-size:12px}
.btn:hover{background:#333}
.btn.sm{padding:3px 10px;font-size:11px}
.btn.secondary{background:#f0f0f0;color:#1e1e1e;border:1px solid #ddd}
.btn.secondary:hover{background:#e0e0e0}
.btn.danger{background:#ef4444;color:white}
.btn.danger:hover{background:#dc2626}

.search-box{background:#f5f5f5;border:1px solid #ddd;border-radius:4px;padding:14px;margin-bottom:12px}
.search-bar{display:flex;gap:8px}
.search-bar input{flex:1;font-size:15px;padding:8px 12px}
.categories{display:flex;flex-wrap:wrap;gap:4px;margin-top:8px}
.cat-tag{padding:3px 10px;background:#000;color:white;cursor:pointer;font-size:11px;border-radius:3px}
.cat-tag:hover,.cat-tag.active{background:#555}

.result{padding:8px 0;border-bottom:1px solid #e8e8e8}
.result a{color:#1e1e1e;text-decoration:none;font-size:13px;font-weight:bold}
.result a:hover{color:#555;text-decoration:underline}
.result .url{color:#888;font-size:11px;margin-top:1px}
.result .desc{color:#5c5c5c;font-size:12px;margin-top:3px}
.result .meta{margin-top:3px}
.result .cat{font-size:10px;padding:1px 6px;background:#f0f0f0;border-radius:2px;color:#333;margin-right:3px}
.result .score{font-size:10px;color:#aaa}

table{width:100%;border-collapse:collapse;font-size:12px;margin:10px 0;border:1px solid #e0e0e0;border-radius:8px;overflow:hidden}
th{text-align:left;padding:6px 8px;background:#f5f5f5;color:#000;font-size:11px;font-weight:600}
td{padding:6px 8px;border-bottom:1px solid #e8e8e8;vertical-align:top}
tr:hover td{background:#f8f8f8}

.form-row{display:flex;gap:8px;margin-bottom:8px;align-items:flex-end}
.form-group{flex:1}
.form-group label{display:block;font-size:11px;color:#5c5c5c;font-weight:bold;margin-bottom:3px}
.form-group.sm{flex:0 0 80px}

fieldset{border:1px solid #e0e0e0;border-radius:4px;padding:12px 14px;margin-bottom:14px;background:#f8f8f8}
legend{font-weight:bold;color:#000;font-size:12px;padding:0 6px}

.tag-input{display:flex;flex-wrap:wrap;gap:6px;padding:10px;border:1px solid #e8e0f0;border-radius:16px;background:#faf8ff;min-height:40px;cursor:text;transition:border-color .3s,box-shadow .3s}
.tag-input:focus-within{border-color:#8b5cf6;box-shadow:0 0 0 3px rgba(139,92,246,0.12)}
.tag-input .tag{padding:5px 8px 5px 14px;border-radius:20px;font-size:12px;font-weight:600;display:inline-flex;align-items:center;gap:6px;animation:bubblePop .35s cubic-bezier(.34,1.56,.64,1);cursor:default;transition:transform .2s,box-shadow .2s}
.tag-input .tag:hover{transform:scale(1.06);box-shadow:0 3px 12px rgba(0,0,0,0.1)}
.tag-input .tag .x{cursor:pointer;font-weight:bold;width:16px;height:16px;display:flex;align-items:center;justify-content:center;border-radius:50%;font-size:10px;transition:background .2s,transform .15s}
.tag-input .tag .x:hover{transform:scale(1.2)}
.tag-input input{border:none;background:none;font-size:12px;flex:1;min-width:90px;outline:none;padding:4px 2px;color:#333}
.tag-input input::placeholder{color:#bbb;font-style:italic}
@keyframes bubblePop{0%{transform:scale(0) rotate(-8deg);opacity:0}60%{transform:scale(1.12) rotate(2deg);opacity:1}100%{transform:scale(1) rotate(0)}}

/* -- Category Bubble Map -- */
#cat-group-bar .cg-btn{
  padding:5px 12px;border-radius:20px;font-size:11px;font-weight:600;
  border:1.5px solid #e0e0e0;background:white;cursor:pointer;
  transition:all .2s;color:#555;white-space:nowrap;
}
#cat-group-bar .cg-btn:hover{border-color:#8b5cf6;color:#5b21b6;}
#cat-group-bar .cg-btn.active{background:#5b21b6;color:white;border-color:#5b21b6;}
#cat-group-bar .cg-count{font-size:9px;opacity:0.7;margin-left:2px;}
#cat-map{position:relative;width:100%;min-height:520px;overflow:hidden;border-radius:20px;}
#cat-map canvas{position:absolute;top:0;left:0;width:100%;height:100%;z-index:0;}
#cat-map .cat-node{
  position:absolute;border-radius:50%;display:flex;flex-direction:column;align-items:center;justify-content:center;
  cursor:pointer;user-select:none;z-index:2;text-align:center;
  transition:transform .25s ease,box-shadow .25s ease,z-index 0s;
  will-change:transform;
}
#cat-map .cat-node:hover{transform:scale(1.15);box-shadow:0 8px 28px rgba(0,0,0,0.2);z-index:10;}
@keyframes catPop{
  0%{transform:scale(1);opacity:1}
  20%{transform:scale(1.3);opacity:0.8}
  40%{transform:scale(0.4);opacity:0.5}
  60%{transform:scale(0.1);opacity:0.2}
  100%{transform:scale(0);opacity:0}
}
#cat-map .cat-node.popping{animation:catPop 0.5s ease-out forwards;pointer-events:none;}
@keyframes catCssFloat{0%{transform:translate(0,0)}33%{transform:translate(var(--dx,2px),var(--dy,3px))}66%{transform:translate(calc(var(--dx,2px)*-0.7),calc(var(--dy,3px)*0.5))}100%{transform:translate(calc(var(--dx,2px)*0.3),calc(var(--dy,3px)*-0.8))}}
#cat-map .cat-node .cn-icon{margin-bottom:3px;filter:drop-shadow(0 1px 3px rgba(0,0,0,0.12));line-height:0;}
#cat-map .cat-node .cn-name{font-weight:800;font-size:13px;position:relative;z-index:2;letter-spacing:-0.02em;}
#cat-map .cat-node .cn-meta{font-size:9px;opacity:0.6;position:relative;z-index:2;margin-top:1px;}

/* Detail panel (slides in on click) */
#cat-detail{
  position:absolute;right:-380px;top:0;width:360px;height:100%;
  background:rgba(255,255,255,0.95);backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);
  border-left:1px solid rgba(0,0,0,0.08);z-index:20;
  transition:right .4s cubic-bezier(.22,1,.36,1);overflow-y:auto;
  box-shadow:-8px 0 30px rgba(0,0,0,0.08);
}
#cat-detail.open{right:0;}
#cat-detail .cd-header{padding:20px 20px 14px;border-bottom:1px solid #eee;}
#cat-detail .cd-close{display:none;}
#cat-detail .cd-title{font-size:20px;font-weight:800;letter-spacing:-0.03em;}
#cat-detail .cd-desc{font-size:12px;color:#666;margin-top:4px;}
#cat-detail .cd-section{padding:14px 20px;border-bottom:1px solid #f3f3f3;}
#cat-detail .cd-section h4{font-size:11px;text-transform:uppercase;letter-spacing:0.06em;color:#999;margin-bottom:8px;font-weight:700;}
#cat-detail .cd-kw-list{display:flex;flex-wrap:wrap;gap:5px;}
#cat-detail .cd-kw{padding:4px 10px;border-radius:14px;font-size:11px;font-weight:600;transition:transform .15s;}
#cat-detail .cd-kw:hover{transform:scale(1.08);}
#cat-detail .cd-kw .cd-kw-tr{display:block;font-size:9px;font-weight:400;opacity:0.7;margin-top:1px;}
#cat-detail .cd-site{display:flex;align-items:center;gap:8px;padding:6px 0;border-bottom:1px solid #f8f8f8;}
#cat-detail .cd-site:last-child{border:none;}
#cat-detail .cd-site-host{font-weight:600;font-size:12px;color:#333;}
#cat-detail .cd-site-title{font-size:10px;color:#888;}
#cat-detail .cd-site-score{font-size:10px;font-weight:700;padding:2px 6px;border-radius:8px;margin-left:auto;}
#cat-detail .cd-actions{padding:16px 20px;display:flex;gap:8px;}
#cat-detail .cd-actions button{flex:1;padding:8px;border-radius:10px;font-size:12px;font-weight:600;cursor:pointer;border:none;transition:transform .15s,opacity .15s;}
#cat-detail .cd-actions button:hover{transform:translateY(-1px);}
#cat-detail .cd-actions .cd-edit{background:#5b21b6;color:white;}
#cat-detail .cd-actions .cd-del{background:#fef2f2;color:#ef4444;border:1px solid #fecaca;}

.disc-pstep{padding:6px 0;font-size:12px;color:#aaa;display:flex;align-items:center;gap:8px;transition:color .3s;}
.disc-pstep.active{color:#5b21b6;font-weight:600;}
.disc-pstep.done{color:#16a34a;}
.disc-pstep.error{color:#ef4444;}
.disc-picon{font-size:14px;width:18px;text-align:center;}

.checkbox-group{display:flex;flex-wrap:wrap;gap:8px}
.checkbox-group label{font-size:12px;display:flex;align-items:center;gap:3px;cursor:pointer}

.status{margin-top:8px;font-size:12px;min-height:14px;font-weight:bold}
.status.ok{color:#10b981}.status.err{color:#ef4444}

h3{color:#000;font-size:13px;margin:12px 0 6px}

.footer{text-align:center;padding:10px;font-size:10px;color:#5c5c5c;border-top:1px solid rgba(109,40,217,0.12);margin-top:16px}
</style>
</head>
<body>
<div class="container">
<div class="header">
  <h1 style="font-family:'Noto Sans Mono',Consolas,monospace;letter-spacing:-0.04em" id="app-title">.condo</h1>
  <span class="tagline" id="app-tagline">The Internet Business Directory</span>
  <select id="lang-sel" onchange="setLang(this.value)" style="margin-left:auto;background:rgba(255,255,255,0.12);border:none;border-radius:16px;color:#ddd;cursor:pointer;font-size:13px;padding:6px 12px;appearance:auto;font-weight:500;">
    <option value="en" style="color:#000">EN</option>
    <option value="ja" style="color:#000">JA</option>
    <option value="zh" style="color:#000">ZH</option>
    <option value="fr" style="color:#000">FR</option>
    <option value="it" style="color:#000">IT</option>
    <option value="de" style="color:#000">DE</option>
    <option value="ko" style="color:#000">KO</option>
    <option value="es" style="color:#000">ES</option>
  </select>
</div>
<div class="tabs">
  <div class="tab active" onclick="showTab('sites')" data-i18n="sites">Sites</div>
  <div class="tab" onclick="showTab('categories')" data-i18n="categories">Categories</div>
  <div class="tab" onclick="showTab('links')" data-i18n="links">Links</div>
  <div class="tab" onclick="showTab('discover')" data-i18n="discover">Discover</div>
  <div class="tab" onclick="showTab('users')" data-i18n="users_tab">Users</div>
  <div class="tab" onclick="showTab('invites')" data-i18n="invites">Invites</div>
</div>

<!-- SITES -->
<div class="panel active" id="panel-sites">
  <fieldset>
    <legend data-i18n="add_edit_site">Add / Edit Site</legend>
    <input type="hidden" id="s-edit-idx" value="-1">
    <div class="form-row">
      <div class="form-group"><label data-i18n="url">URL:</label><input type="url" id="s-url" placeholder="https://..."></div>
    </div>
    <div class="form-row">
      <div class="form-group"><label data-i18n="title">Title:</label><input type="text" id="s-title" data-ph-i18n="site_name_ph"></div>
      <div class="form-group sm"><label data-i18n="priority">Priority (1-10):</label><input type="number" id="s-priority" min="1" max="10" value="5"></div>
    </div>
    <div class="form-row">
      <div class="form-group">
        <label style="color:#888;font-size:11px" data-i18n="auto_categories">Categories are auto-assigned based on keyword matches using quadratic voting.</label>
      </div>
    </div>
    <div class="form-row">
      <div class="form-group">
        <label data-i18n="keywords_label">Keywords (press Enter to add each one):</label>
        <div class="tag-input" id="s-keywords" onclick="this.querySelector('input').focus()">
          <input type="text" data-ph-i18n="kw_ph" placeholder="type keyword, press Enter..." onkeydown="if(event.key==='Enter'){event.preventDefault();addTag('s-keywords',this.value);this.value='';}">
        </div>
      </div>
    </div>
    <button class="btn primary" onclick="saveSite()" data-i18n="save_site">Save Site</button>
    <button class="btn" onclick="clearSiteForm()" data-i18n="clear">Clear</button>
    <button class="btn" onclick="crawlAll()" data-i18n="crawl_all">Crawl All Sites in YaCy</button>
    <button class="btn secondary" onclick="exportCSV()" data-i18n="export_csv">Export CSV</button>
    <button class="btn secondary" onclick="document.getElementById('csv-upload').click()" data-i18n="import_csv">Import CSV</button>
    <input type="file" id="csv-upload" accept=".csv" style="display:none" onchange="importCSV(this)">
    <div id="site-status" class="status"></div>
  </fieldset>

  <h3 data-i18n="all_sites">All Sites</h3>
  <table>
    <thead><tr><th data-i18n="title">Title</th><th>URL</th><th data-i18n="rating">Rating</th><th data-i18n="categories">Categories</th><th data-i18n="keywords_head">Keywords</th><th data-i18n="pri">Pri</th><th data-i18n="actions">Actions</th></tr></thead>
    <tbody id="sites-table"></tbody>
  </table>
</div>

<!-- CATEGORIES -->
<div class="panel" id="panel-categories">
  <fieldset>
    <legend data-i18n="add_category">Add Category</legend>
    <div class="form-row">
      <div class="form-group"><label data-i18n="slug">Slug:</label><input type="text" id="c-slug" placeholder="category-slug"></div>
      <div class="form-group"><label data-i18n="description">Description:</label><input type="text" id="c-desc" data-ph-i18n="desc_ph"></div>
    </div>
    <div class="form-row">
      <div class="form-group">
        <label data-i18n="keywords_label">Keywords (press Enter to add each one):</label>
        <div class="tag-input" id="c-keywords" onclick="this.querySelector('input').focus()">
          <input type="text" data-ph-i18n="kw_ph" placeholder="type keyword, press Enter..." onkeydown="if(event.key==='Enter'){event.preventDefault();addTag('c-keywords',this.value);this.value='';}">
        </div>
      </div>
    </div>
    <button class="btn primary" onclick="addCategory()" data-i18n="add_category">Add Category</button>
    <div id="cat-status" class="status"></div>
  </fieldset>

  <h3 data-i18n="all_categories">All Categories</h3>
  <div id="cat-group-bar" style="display:flex;flex-wrap:wrap;gap:4px;margin-bottom:10px;"></div>
  <div id="cat-map" style="border:1px solid #e8e0f0;border-radius:20px;background:linear-gradient(135deg,#faf8ff 0%,#f0ecfa 50%,#faf8ff 100%);">
    <canvas id="cat-canvas"></canvas>
    <div id="cat-detail">
      <button class="cd-close" onclick="closeCatDetail()">&times;</button>
      <div class="cd-header">
        <div class="cd-title" id="cd-title"></div>
        <div class="cd-desc" id="cd-desc"></div>
      </div>
      <div class="cd-section" id="cd-kw-section">
        <h4>Keywords &amp; Translations</h4>
        <div class="cd-kw-list" id="cd-keywords"></div>
      </div>
      <div class="cd-section" id="cd-sites-section">
        <h4>Sites in this category</h4>
        <div id="cd-sites"></div>
      </div>
      <div class="cd-section" id="cd-scoring-section">
        <h4>Scoring breakdown</h4>
        <div id="cd-scoring" style="font-size:11px;color:#555;"></div>
      </div>
      <div class="cd-actions">
        <button class="cd-edit" id="cd-edit-btn">Edit Category</button>
        <button class="cd-del" id="cd-del-btn">Delete</button>
        <button onclick="closeCatDetail()" style="flex:1;padding:8px;border-radius:10px;font-size:12px;font-weight:600;cursor:pointer;border:1px solid #ddd;background:#f5f5f5;color:#555;transition:transform .15s;" onmouseenter="this.style.transform='translateY(-1px)'" onmouseleave="this.style.transform=''">Close</button>
      </div>
    </div>
  </div>
  <table style="display:none"><tbody id="cats-table"></tbody></table>
</div>
<!-- LINKS -->
<div class="panel" id="panel-links">
  <h3 data-i18n="search">Search</h3>
  <table>
    <thead><tr><th data-i18n="link">Link</th><th data-i18n="description">Description</th></tr></thead>
    <tbody>
      <tr><td><a href="/" style="color:#000">Landing Page</a></td><td>Public landing page with search</td></tr>
      <tr><td><a href="/terminal" style="color:#000">Terminal</a></td><td>Bloomberg-style financial data terminal</td></tr>
      <tr><td><a href="/profile" style="color:#000">User Profile</a></td><td>User interests, recommendations, email settings</td></tr>
      <tr><td><a href="/register" style="color:#000">Register</a></td><td>User registration with category interests</td></tr>
      <tr><td><a href="http://localhost:8090/yacysearch.html" style="color:#000" data-i18n="search_page">Search Page</a></td><td data-i18n="search_page_desc">Main search page with domain directory</td></tr>
      <tr><td><a href="http://localhost:8090/" style="color:#000" data-i18n="home_page">Home Page</a></td><td data-i18n="home_page_desc">Home page with directory overview</td></tr>
    </tbody>
  </table>
  <h3 data-i18n="yacy_admin">YaCy Administration</h3>
  <table>
    <thead><tr><th data-i18n="link">Link</th><th data-i18n="description">Description</th></tr></thead>
    <tbody>
      <tr><td><a href="http://localhost:8090/condo-admin.html" style="color:#000" data-i18n="yacy_admin">YaCy Admin</a></td><td data-i18n="start_crawl">Crawl sites, manage index, export data</td></tr>
    </tbody>
  </table>
  <h3 data-i18n="docs">Documentation</h3>
  <table>
    <thead><tr><th data-i18n="link">Link</th><th data-i18n="description">Description</th></tr></thead>
    <tbody>
      <tr><td><a href="/docs" style="color:#000" data-i18n="docs">.condo Docs</a></td><td data-i18n="local_docs">Local documentation (scoring, categories, architecture)</td></tr>
    </tbody>
  </table>
</div>

<!-- CRAWL -->
<div class="panel" id="panel-crawl">
  <fieldset>
    <legend>YaCy Crawler</legend>
    <div style="display:flex;gap:8px;margin-bottom:10px;">
      <button class="btn" onclick="crawlAll()" style="background:#171717;">Crawl All Sites</button>
      <button class="btn" onclick="stopCrawl()" style="background:#ef4444;">Stop All Crawls</button>
      <a href="http://localhost:8090/CrawlStartSite.html" target="_blank" class="btn secondary" style="text-decoration:none;text-align:center;">Open in YaCy</a>
    </div>
    <div style="position:relative;border:1px solid #e0e0e0;border-radius:6px;overflow:hidden;background:#fff;">
      <iframe id="yacy-crawler-frame" src="http://localhost:8090/CrawlStartSite.html" style="width:100%;height:600px;border:none;"></iframe>
      <style>
        #yacy-crawler-frame{filter:grayscale(0.3) contrast(1.05);}
      </style>
    </div>
  </fieldset>
  <fieldset>
    <legend>Crawl a Site</legend>
    <div class="form-row">
      <div class="form-group"><label>URL:</label><input type="url" id="crawl-url" placeholder="https://..."></div>
    </div>
    <div class="form-row">
      <div class="form-group sm" style="flex:0 0 auto"><button class="btn" onclick="crawlLocal()" style="background:#000">Local Search</button></div>
      <div class="form-group sm" style="flex:0 0 auto"><button class="btn" onclick="crawlDeep()" style="background:#555">Deep Search</button></div>
    </div>
    <p style="font-size:11px;color:#888;margin-top:4px"><b>Local Search:</b> Depth 1, stays within the domain. <b>Deep Search:</b> Depth 3, follows links for up to 15 minutes.</p>
    <div id="crawl-status" class="status"></div>
  </fieldset>
  <fieldset>
    <legend data-i18n="batch_crawl">Batch Crawl from File</legend>
    <div class="form-row">
      <div class="form-group">
        <label data-i18n="upload_file">Upload CSV or JSON file:</label>
        <input type="file" id="batch-file" accept=".csv,.json,.txt" style="font-size:12px">
      </div>
      <div class="form-group sm" style="flex:0 0 auto"><label>&nbsp;</label><button class="btn" onclick="batchCrawl()" data-i18n="crawl_all_btn">Crawl All</button></div>
    </div>
    <div style="background:#f5f5f5;border:1px solid #e0e0e0;border-radius:4px;padding:10px;font-size:11px;margin:8px 0;font-family:monospace;white-space:pre-wrap">CSV: url,depth
https://example.com,2

JSON: [{"url":"https://example.com","depth":2}]</div>
    <div id="batch-status" class="status"></div>
  </fieldset>
  <fieldset>
    <legend data-i18n="crawl_schedule">Crawl Schedule</legend>
    <div class="form-row">
      <div class="form-group">
        <label data-i18n="frequency">Frequency:</label>
        <select id="crawl-freq" style="padding:6px 8px;border:1px solid #ccc;border-radius:3px;font-size:13px;width:100%">
          <option value="0">Disabled</option>
          <option value="3600">Every hour</option>
          <option value="21600">Every 6 hours</option>
          <option value="43200">Every 12 hours</option>
          <option value="86400">Daily</option>
          <option value="604800">Weekly</option>
          <option value="2592000">Monthly</option>
        </select>
      </div>
      <div class="form-group sm" style="flex:0 0 auto"><label>&nbsp;</label><button class="btn" onclick="saveSchedule()">Save</button></div>
    </div>
    <div id="schedule-info" style="font-size:12px;color:#666;margin-top:6px"></div>
    <div id="schedule-status" class="status"></div>
  </fieldset>
</div>

<!-- INDEXED -->
<div class="panel" id="panel-indexed">
  <div class="form-row" style="align-items:center">
    <input type="text" id="index-filter" placeholder="Filter sites..." oninput="filterIndexed()" style="width:300px">
    <div style="margin-left:auto;display:flex;gap:6px">
      <button class="btn secondary" onclick="exportIndexed('csv')">Export CSV</button>
      <button class="btn secondary" onclick="exportIndexed('json')">Export JSON</button>
      <button class="btn" onclick="loadIndexed()">Refresh</button>
    </div>
  </div>
  <table>
    <thead><tr><th>URL</th><th>Title</th><th>Host</th><th data-i18n="scores">Scores</th><th data-i18n="keywords_head">Keywords</th><th>Indexed</th></tr></thead>
    <tbody id="indexed-table"></tbody>
  </table>
  <div id="indexed-count" style="font-size:11px;color:#888;margin-top:4px"></div>
  <fieldset style="margin-top:14px">
    <legend data-i18n="index_stats">Index Statistics</legend>
    <div id="index-stats" style="font-size:13px">Loading...</div>
    <button class="btn" onclick="loadStats()" style="margin-top:8px">Refresh</button>
    <button class="btn danger" onclick="clearIndex()" style="margin-top:8px;margin-left:8px">Clear All Index</button>
    <div id="clear-status" class="status"></div>
  </fieldset>
</div>

<!-- USERS -->
<!-- STAGING -->
<div class="panel" id="panel-staging">
  <fieldset>
    <legend>Add to Staging</legend>
    <div class="form-row">
      <div class="form-group"><label>URL:</label><input type="url" id="stage-url" placeholder="https://example.com"></div>
      <div class="form-group sm" style="flex:0 0 auto"><label>&nbsp;</label><button class="btn primary" onclick="stageUrl()">Crawl &amp; Analyze</button></div>
    </div>
    <p style="font-size:11px;color:#888;margin-top:4px;">Submits the URL to YaCy for crawling, extracts content via Solr, then uses AI to identify keywords, categories, and translations (JA/ZH).</p>
    <div id="stage-status" class="status"></div>
  </fieldset>

  <h3>Staged Sites</h3>
  <p style="font-size:11px;color:#888;margin-bottom:8px;">Sites waiting for review. Approve to add to the main directory, or reject to discard.</p>
  <div id="staging-list"></div>
  <div style="margin-top:8px;"><button class="btn secondary" onclick="loadStaging()">Refresh</button></div>
</div>

<!-- DISCOVER -->
<div class="panel" id="panel-discover">
  <div style="text-align:center;padding:20px 0 10px;">
    <span style="font-family:'Noto Sans Mono',Consolas,monospace;font-size:24px;font-weight:900;letter-spacing:-0.04em;color:#171717;">.discover</span>
    <div style="font-size:12px;color:#888;margin-top:4px;">Find sites from the YaCy P2P network by category</div>
    <div style="margin-top:8px;"><a href="/topology" style="font-size:12px;font-weight:600;color:#0d9488;text-decoration:none;padding:4px 14px;border:1px solid #0d9488;border-radius:16px;transition:all .15s;" onmouseover="this.style.background='#0d9488';this.style.color='#fff'" onmouseout="this.style.background='transparent';this.style.color='#0d9488'">Network Topology</a></div>
  </div>

  <!-- Status Dashboard -->
  <div style="display:flex;gap:10px;padding:0 14px 10px;flex-wrap:wrap;" id="disc-dashboard">
    <div style="flex:1;min-width:140px;background:#f8f8f8;border-radius:8px;padding:12px;text-align:center;">
      <div style="font-size:22px;font-weight:800;color:#171717;" id="disc-stat-local">-</div>
      <div style="font-size:10px;color:#888;margin-top:2px;">Local Index</div>
    </div>
    <div style="flex:1;min-width:140px;background:#f8f8f8;border-radius:8px;padding:12px;text-align:center;">
      <div style="font-size:22px;font-weight:800;color:#171717;" id="disc-stat-sites">-</div>
      <div style="font-size:10px;color:#888;margin-top:2px;">Directory Sites</div>
    </div>
    <div style="flex:1;min-width:140px;background:#f8f8f8;border-radius:8px;padding:12px;text-align:center;">
      <div style="font-size:22px;font-weight:800;color:#171717;" id="disc-stat-cats">-</div>
      <div style="font-size:10px;color:#888;margin-top:2px;">Categories</div>
    </div>
    <div style="flex:1;min-width:140px;background:#f8f8f8;border-radius:8px;padding:12px;text-align:center;">
      <div style="font-size:22px;font-weight:800;color:#171717;" id="disc-stat-dormant">-</div>
      <div style="font-size:10px;color:#888;margin-top:2px;">Dormant</div>
    </div>
    <div style="flex:1;min-width:140px;border-radius:8px;padding:12px;text-align:center;" id="disc-stat-yacy-box" style="background:#f8f8f8;">
      <div style="font-size:22px;font-weight:800;" id="disc-stat-yacy">-</div>
      <div style="font-size:10px;color:#888;margin-top:2px;">YaCy Status</div>
    </div>
  </div>

  <!-- Per-category breakdown -->
  <div style="padding:0 14px 8px;">
    <details id="disc-cat-breakdown" style="font-size:12px;">
      <summary style="cursor:pointer;font-weight:700;color:#555;padding:6px 0;">Per-category site counts</summary>
      <div id="disc-cat-bars" style="padding:8px 0;max-height:200px;overflow-y:auto;"></div>
    </details>
  </div>

  <!-- Step 1: Category + Keywords -->
  <div id="disc-step1" style="padding:0 14px;">
    <fieldset style="border-color:#e8e0f0;background:#faf8ff;">
      <legend style="color:#5b21b6;">1. Choose Category &amp; Keywords</legend>
      <div class="form-row">
        <div class="form-group">
          <label style="color:#5b21b6;font-weight:700;">Category:</label>
          <input type="text" id="disc-category" placeholder="e.g. machine learning" style="border-color:#d4c8ef;" onchange="clearTags('disc-keywords');document.getElementById('disc-results').style.display='none';document.getElementById('disc-progress').style.display='none';">
        </div>
      </div>
      <details style="margin-top:6px;">
        <summary style="cursor:pointer;font-size:11px;color:#5b21b6;font-weight:600;">Pick from Real-estate DB categories</summary>
        <div id="disc-redb-cats" style="margin-top:8px;font-size:11px;color:#888;">Loading...</div>
      </details>
      <div class="form-row">
        <div class="form-group">
          <label style="color:#5b21b6;font-weight:700;">Search keywords:</label>
          <div class="tag-input" id="disc-keywords" onclick="this.querySelector('input').focus()" style="border-color:#d4c8ef;background:#faf8ff;">
            <input type="text" placeholder="type keyword, press Enter..." onkeydown="if(event.key==='Enter'){event.preventDefault();addTag('disc-keywords',this.value);this.value='';}">
          </div>
        </div>
      </div>
      <div style="display:flex;gap:8px;margin-top:8px;">
        <button class="btn" onclick="discAiSuggest()" style="background:#7c3aed;" id="disc-ai-btn">AI Suggest Keywords</button>
        <button class="btn secondary" onclick="discPrefillFromCategory()">Load from category</button>
      </div>
      <div id="disc-ai-status" class="status" style="margin-top:6px;"></div>
    </fieldset>

    <!-- Step 2: Data sources -->
    <fieldset style="border-color:#e8e0f0;background:#faf8ff;">
      <legend style="color:#5b21b6;">2. Data sources <span style="font-weight:400;color:#888;font-size:11px;">(combine any)</span></legend>
      <div style="display:flex;gap:10px;flex-wrap:wrap;padding:6px 0;">
        <label class="disc-src" style="display:flex;align-items:center;gap:6px;padding:8px 14px;border:2px solid #c4b5fd;border-radius:10px;background:#fff;cursor:pointer;font-size:12px;font-weight:600;color:#5b21b6;">
          <input type="checkbox" id="disc-src-wikidata" onchange="_discUpdateSrc()" style="accent-color:#5b21b6;">
          <span>Wikidata <span style="font-weight:400;color:#888;font-size:10px;">verified companies</span></span>
        </label>
        <label class="disc-src" style="display:flex;align-items:center;gap:6px;padding:8px 14px;border:2px solid #c4b5fd;border-radius:10px;background:#fff;cursor:pointer;font-size:12px;font-weight:600;color:#5b21b6;">
          <input type="checkbox" id="disc-src-realestate" onchange="_discUpdateSrc()" style="accent-color:#5b21b6;">
          <span>Real-estate DB <span style="font-weight:400;color:#888;font-size:10px;">5500 curated firms</span></span>
        </label>
        <label class="disc-src" style="display:flex;align-items:center;gap:6px;padding:8px 14px;border:2px solid #c4b5fd;border-radius:10px;background:#fff;cursor:pointer;font-size:12px;font-weight:600;color:#5b21b6;">
          <input type="checkbox" id="disc-src-yacy" onchange="_discUpdateSrc()" style="accent-color:#5b21b6;">
          <span>YaCy P2P <span style="font-weight:400;color:#888;font-size:10px;">peer index</span></span>
        </label>
      </div>
    </fieldset>

    <!-- Step 3: How many sites -->
    <fieldset style="border-color:#e8e0f0;background:#faf8ff;">
      <legend style="color:#5b21b6;">3. How many sites?</legend>
      <div id="disc-count-pills" style="display:flex;gap:8px;flex-wrap:wrap;padding:6px 0;">
      </div>
    </fieldset>

    <!-- Step 4: Go -->
    <div style="display:flex;justify-content:center;gap:10px;padding:10px 0;">
      <button class="btn" onclick="discAutoRun()" id="disc-auto-btn" style="background:#5b21b6;padding:12px 40px;font-size:15px;font-weight:700;border-radius:12px;letter-spacing:-0.02em;">Discover Sites</button>
    </div>
    <div style="text-align:center;font-size:10px;color:#aaa;margin-top:-4px;margin-bottom:6px;">AI expands keywords &rarr; searches P2P peers &rarr; imports &amp; indexes via peer cache</div>
    <div id="disc-search-status" class="status" style="text-align:center;"></div>
  </div>

  <!-- Progress steps -->
  <div id="disc-progress" style="display:none;padding:0 14px;">
    <div style="background:#f8f8f8;border-radius:12px;padding:16px;margin-bottom:12px;">
      <div style="font-weight:700;font-size:13px;margin-bottom:12px;">Pipeline Progress</div>
      <div id="disc-step-1" class="disc-pstep"><span class="disc-picon">&#9711;</span> Creating category</div>
      <div id="disc-step-2" class="disc-pstep"><span class="disc-picon">&#9711;</span> AI expanding keywords</div>
      <div id="disc-step-3" class="disc-pstep"><span class="disc-picon">&#9711;</span> Searching P2P network</div>
      <div id="disc-step-4" class="disc-pstep"><span class="disc-picon">&#9711;</span> Importing as dormant</div>
      <div id="disc-step-5" class="disc-pstep"><span class="disc-picon">&#9711;</span> Crawling for content (sites wake when keywords match)</div>
      <div id="disc-step-6" class="disc-pstep"><span class="disc-picon">&#9711;</span> Translating category &amp; keywords</div>
      <div id="disc-step-7" class="disc-pstep"><span class="disc-picon">&#9711;</span> Keyword scoring (quadratic formula)</div>
      <div id="disc-crawl-bar" style="display:none;margin-top:10px;">
        <div style="display:flex;justify-content:space-between;font-size:11px;color:#888;margin-bottom:4px;">
          <span id="disc-crawl-label">Crawled: 0 / 0</span>
          <span id="disc-crawl-pct">0%</span>
        </div>
        <div style="height:8px;background:#eee;border-radius:4px;overflow:hidden;">
          <div id="disc-crawl-fill" style="height:100%;width:0%;background:linear-gradient(90deg,#7c3aed,#a78bfa);border-radius:4px;transition:width 0.5s;"></div>
        </div>
        <div id="disc-crawl-scored" style="font-size:11px;color:#7c3aed;margin-top:4px;"></div>
      </div>
    </div>
    <div id="disc-progress-detail" style="font-size:12px;color:#555;padding:4px 0;"></div>
  </div>

  <!-- Translation review -->
  <div id="disc-translations" style="display:none;padding:0 14px;">
    <fieldset style="border-color:#c4b5fd;background:#faf8ff;">
      <legend style="color:#5b21b6;">Translations</legend>
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px;margin-bottom:12px;">
        <div>
          <label style="font-size:11px;font-weight:700;color:#999;">Category (EN)</label>
          <div id="disc-trans-slug-en" style="font-size:15px;font-weight:700;color:#171717;padding:4px 0;"></div>
        </div>
        <div>
          <label style="font-size:11px;font-weight:700;color:#999;">日本語</label>
          <input type="text" id="disc-trans-slug-ja" style="width:100%;font-size:14px;font-weight:600;border-color:#c4b5fd;">
        </div>
        <div>
          <label style="font-size:11px;font-weight:700;color:#999;">中文</label>
          <input type="text" id="disc-trans-slug-zh" style="width:100%;font-size:14px;font-weight:600;border-color:#c4b5fd;">
        </div>
      </div>
      <label style="font-size:11px;font-weight:700;color:#999;margin-bottom:6px;display:block;">Keyword Translations</label>
      <div id="disc-trans-keywords" style="max-height:250px;overflow-y:auto;border:1px solid #e8e0f0;border-radius:8px;background:white;"></div>
      <div style="display:flex;gap:8px;margin-top:12px;">
        <button class="btn" onclick="discSaveTranslations()" style="background:#5b21b6;">Save Translations</button>
        <button class="btn secondary" onclick="discRetranslate()">Re-translate with AI</button>
      </div>
      <div id="disc-trans-status" class="status" style="margin-top:6px;"></div>
    </fieldset>
  </div>

  <!-- Results -->
  <div id="disc-results" style="display:none;padding:0 14px;">
    <div style="display:flex;align-items:center;justify-content:space-between;margin:10px 0;">
      <span style="font-weight:700;font-size:14px;" id="disc-results-title"></span>
      <button class="btn secondary" onclick="discClearResults()">Clear</button>
    </div>
    <div id="disc-ai-kws" style="margin-bottom:10px;"></div>
    <div id="disc-results-list" style="max-height:300px;overflow-y:auto;"></div>
  </div>
</div>

<div class="panel" id="panel-users">
  <fieldset>
    <legend>Email Settings</legend>
    <div class="form-row">
      <div class="form-group"><label>SMTP Host:</label><input type="text" id="email-host" placeholder="127.0.0.1"></div>
      <div class="form-group sm"><label>Port:</label><input type="text" id="email-port" placeholder="2525"></div>
    </div>
    <div class="form-row">
      <div class="form-group"><label>From Address:</label><input type="text" id="email-from" placeholder="noreply@example.invalid"></div>
    </div>
    <div class="form-row">
      <div class="form-group"><label>SMTP User (optional):</label><input type="text" id="email-user" placeholder=""></div>
      <div class="form-group"><label>SMTP Password (optional):</label><input type="password" id="email-pass" placeholder=""></div>
    </div>
    <div class="form-row">
      <div class="form-group" style="flex:0;">
        <label style="display:flex;align-items:center;gap:6px;cursor:pointer;white-space:nowrap;">
          <input type="checkbox" id="email-tls" style="width:auto;margin:0;"> Use TLS
        </label>
      </div>
      <div class="form-group" style="flex:0;">
        <label style="display:flex;align-items:center;gap:6px;cursor:pointer;white-space:nowrap;">
          <input type="checkbox" id="email-enabled" style="width:auto;margin:0;"> Emails Enabled
        </label>
      </div>
    </div>
    <div style="display:flex;gap:8px;margin-top:8px;">
      <button class="btn primary" onclick="saveEmailConfig()">Save Email Settings</button>
      <button class="btn secondary" onclick="testEmail()">Send Test Email</button>
    </div>
    <div id="email-status" class="status" style="margin-top:6px;"></div>
  </fieldset>

  <fieldset>
    <legend data-i18n="add_edit_user">Add / Edit User</legend>
    <input type="hidden" id="u-edit-id" value="">
    <div class="form-row">
      <div class="form-group"><label data-i18n="username">Username:</label><input type="text" id="u-username" autocomplete="off"></div>
      <div class="form-group sm"><label data-i18n="role">Role:</label><select id="u-role" style="padding:6px 8px;border:1px solid #ccc;border-radius:3px;font-size:13px;width:100%;background:white"><option value="user">user</option><option value="admin">admin</option></select></div>
    </div>
    <div class="form-row">
      <div class="form-group"><label data-i18n="password">Password:</label><input type="password" id="u-password" data-ph-i18n="pw_ph" placeholder="leave blank when editing to keep current"></div>
    </div>
    <button class="btn primary" onclick="saveUser()" data-i18n="save_user">Save User</button>
    <button class="btn" onclick="clearUserForm()" data-i18n="clear">Clear</button>
    <div id="user-status" class="status"></div>
  </fieldset>
  <h3 data-i18n="all_users">All Users</h3>
  <table>
    <thead><tr><th data-i18n="username">Username</th><th data-i18n="role">Role</th><th data-i18n="created">Created</th><th data-i18n="actions">Actions</th></tr></thead>
    <tbody id="users-table"></tbody>
  </table>
</div>

<div class="panel" id="panel-invites">
  <fieldset>
    <legend>Generate Invite Code</legend>
    <div style="margin-bottom:12px;">
      <label style="font-size:12px;font-weight:600;color:#666;display:block;margin-bottom:6px;">Select Features:</label>
      <div id="invite-features" style="display:flex;flex-wrap:wrap;gap:6px;"></div>
    </div>
    <div class="form-row">
      <div class="form-group sm"><label>Max Uses:</label><input type="number" id="invite-max-uses" value="1" min="1" max="100"></div>
      <div class="form-group sm"><label>Expires (days):</label><input type="number" id="invite-expires" value="30" min="1" max="365"></div>
    </div>
    <button class="btn primary" onclick="generateInvite()">Generate Code</button>
    <div id="invite-result" style="margin-top:10px;"></div>
  </fieldset>

  <fieldset>
    <legend>Active Invite Codes</legend>
    <table>
      <thead><tr><th>Code</th><th>Features</th><th>Uses</th><th>Expires</th><th>Created</th><th>Actions</th></tr></thead>
      <tbody id="invites-table"></tbody>
    </table>
  </fieldset>

  <fieldset>
    <legend>User Feature Access</legend>
    <div style="margin-bottom:8px;">
      <label style="font-size:12px;font-weight:600;color:#666;">Select User:</label>
      <select id="feature-user-select" onchange="loadUserFeatures(this.value)" style="padding:6px 8px;border:1px solid #ccc;border-radius:3px;font-size:13px;background:white;margin-left:8px;"></select>
    </div>
    <div id="feature-checkboxes" style="display:flex;flex-wrap:wrap;gap:8px;margin-bottom:10px;"></div>
    <button class="btn primary" onclick="saveUserFeatures()">Save Features</button>
    <div id="feature-status" class="status" style="margin-top:6px;"></div>
  </fieldset>

  <fieldset>
    <legend>Auth Provider</legend>
    <div id="auth-provider-info" style="font-size:13px;color:#555;"></div>
  </fieldset>
</div>

</div>
<div class="footer" id="app-footer">
  .condo &bull; The Internet Business Directory
</div>

<script>
let DATA = {categories:{},sites:[]};

function _catName(slug){
  if(!slug)return '';
  var cat=DATA.categories&&DATA.categories[slug];
  if(cat){
    var _s=cat['slug_'+LANG];if(_s)return _s;
  }
  return slug.replace(/_/g,' ').replace(/-/g,' ');
}

function showTab(name) {
  document.querySelectorAll('.panel').forEach(p=>p.classList.remove('active'));
  document.querySelectorAll('.tab').forEach(t=>t.classList.remove('active'));
  document.getElementById('panel-'+name).classList.add('active');
  document.querySelectorAll('.tab').forEach(function(t){
    if(t.getAttribute('onclick')&&t.getAttribute('onclick').indexOf("'"+name+"'")>=0) t.classList.add('active');
  });
  if(name==='sites') renderSitesTable();
  if(name==='categories') renderCatsTable();
  if(name==='crawl') initSchedule();
  if(name==='staging') loadStaging();
  if(name==='indexed'){loadIndexed();loadStats();}
  if(name==='users') loadUsers();
  if(name==='invites'){loadInvites();loadInviteFeatures();loadUsersForFeatures();loadAuthProvider();}
}

/* -- Tag Input --------------------------------------- */
var _bubbleColors=[
  {bg:'#ffe0e0',fg:'#dc2626',x:'rgba(220,38,38,0.15)'},
  {bg:'#dbeafe',fg:'#2563eb',x:'rgba(37,99,235,0.15)'},
  {bg:'#dcfce7',fg:'#16a34a',x:'rgba(22,163,74,0.15)'},
  {bg:'#fef3c7',fg:'#d97706',x:'rgba(217,119,6,0.15)'},
  {bg:'#ede9fe',fg:'#7c3aed',x:'rgba(124,58,237,0.15)'},
  {bg:'#fce7f3',fg:'#db2777',x:'rgba(219,39,119,0.15)'},
  {bg:'#ccfbf1',fg:'#0d9488',x:'rgba(13,148,136,0.15)'},
  {bg:'#fff7ed',fg:'#ea580c',x:'rgba(234,88,12,0.15)'},
];
var _bubbleIdx=0;
function addTag(containerId, val) {
  val = val.trim().toLowerCase();
  if (!val) return;
  const c = document.getElementById(containerId);
  const inp = c.querySelector('input');
  const existing = [...c.querySelectorAll('.tag')].map(t=>t.dataset.val);
  if (existing.includes(val)) return;
  var col=_bubbleColors[_bubbleIdx%_bubbleColors.length]; _bubbleIdx++;
  const tag = document.createElement('span');
  tag.className='tag'; tag.dataset.val=val;
  tag.style.cssText='background:'+col.bg+';color:'+col.fg+';';
  var xBtn = document.createElement('span');
  xBtn.className='x';
  xBtn.style.background=col.x;
  xBtn.style.color=col.fg;
  xBtn.textContent='\u00d7';
  xBtn.onclick=function(){var p=this.parentElement;p.style.transform='scale(0)';p.style.opacity='0';setTimeout(function(){p.remove()},200)};
  tag.textContent=val+' ';
  tag.appendChild(xBtn);
  c.insertBefore(tag, inp);
}
function getTags(containerId) {
  return [...document.getElementById(containerId).querySelectorAll('.tag')].map(t=>t.dataset.val);
}
function clearTags(containerId) {
  document.getElementById(containerId).querySelectorAll('.tag').forEach(t=>t.remove());
}

/* -- Load Data --------------------------------------- */
async function loadData() {
  const resp = await fetch('/api/sites');
  DATA = await resp.json();
  renderCatTags();
  renderCatCheckboxes();
}

function renderCatTags() {}

function renderCatCheckboxes() {
  const el = document.getElementById('s-cats');
  if(!el)return;
  el.innerHTML = Object.keys(DATA.categories).map(slug=>
    `<label><input type="checkbox" value="${slug}"> ${_catName(slug)}</label>`
  ).join('');
}

/* -- Search ------------------------------------------ */
async function doSearch() {
  const q = document.getElementById('q').value.trim();
  if (!q) return;
  const resp = await fetch('/api/search?q='+encodeURIComponent(q));
  const data = await resp.json();
  renderResults(data.results);
}
async function searchCat(slug) {
  document.querySelectorAll('.cat-tag').forEach(t=>t.classList.remove('active'));
  event.target.classList.add('active');
  const resp = await fetch('/api/search?category='+encodeURIComponent(slug));
  const data = await resp.json();
  renderResults(data.results);
}
function renderResults(results) {
  const el = document.getElementById('results');
  if (!results.length) { el.innerHTML='<p style="color:#888;text-align:center;padding:20px">No results</p>'; return; }
  el.innerHTML = results.map(r => {
    const cats=(r._categories||r.categories||[]).map(c=>`<span class="cat">${_catName(c)}</span>`).join(' ');
    const url=r.link||r.url||'';
    const title=r.title||r._site_title||url;
    const desc=r.description||'';
    const score=r._score?`<span class="cat">score:${r._score}</span>`:'';
    return `<div class="result"><a href="${url}" target="_blank">${esc(title)}</a><div class="url">${esc(url)}</div>${desc?`<div class="desc">${esc(desc)}</div>`:''}<div class="meta">${cats}${score}</div></div>`;
  }).join('');
}

/* -- Sites Management -------------------------------- */
async function saveSite() {
  const idx=parseInt(document.getElementById('s-edit-idx').value);
  const url=document.getElementById('s-url').value.trim();
  const title=document.getElementById('s-title').value.trim();
  const priority=parseInt(document.getElementById('s-priority').value)||5;
  const cats=[]; // Auto-assigned by server based on keyword matches
  const keywords=getTags('s-keywords');
  if(!url||!title){setStatus('site-status','URL and title required','err');return;}
  const site={url,title,categories:cats,keywords,priority};
  let resp;
  if(idx>=0){
    resp=await fetch('/api/sites/update',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({index:idx,site})});
  } else {
    resp=await fetch('/api/sites/add',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(site)});
  }
  const data=await resp.json();
  if(data.ok){
    setStatus('site-status',idx>=0?'Site updated':'Site added + submitted to YaCy','ok');
    clearSiteForm();
    await loadData();renderSitesTable();
  } else setStatus('site-status',data.error,'err');
}

function clearSiteForm() {
  document.getElementById('s-edit-idx').value='-1';
  document.getElementById('s-url').value='';
  document.getElementById('s-title').value='';
  document.getElementById('s-priority').value='5';
  clearTags('s-keywords');
  document.querySelectorAll('#s-cats input:checked').forEach(c=>c.checked=false);
}

function editSite(idx) {
  const s=DATA.sites[idx];
  document.getElementById('s-edit-idx').value=idx;
  document.getElementById('s-url').value=s.url;
  document.getElementById('s-title').value=s.title;
  document.getElementById('s-priority').value=s.priority||5;
  clearTags('s-keywords');
  (s.keywords||[]).forEach(k=>addTag('s-keywords',k));
  document.querySelectorAll('#s-cats input').forEach(c=>c.checked=(s.categories||[]).includes(c.value));
  window.scrollTo(0,0);
  setStatus('site-status','Editing: '+s.title,'ok');
}

var DIR_CACHE=null;
async function renderSitesTable() {
  if(!DIR_CACHE){try{var r=await fetch('/api/directory');DIR_CACHE=await r.json();}catch(e){DIR_CACHE={directory:[]};}}
  var dirMap={};
  (DIR_CACHE.directory||[]).forEach(function(d){
    try{if(d.url)dirMap[new URL(d.url).hostname]=d;}catch(e){}
  });

  // Group sites by hostname to show path breakdown
  var hostGroups={};
  DATA.sites.forEach(function(s,i){
    var host='';
    try{if(s.url)host=new URL(s.url).hostname;}catch(e){host=s.hostname||'';}
    if(!hostGroups[host]) hostGroups[host]={pages:[],indices:[]};
    hostGroups[host].pages.push(s);
    hostGroups[host].indices.push(i);
  });

  const el=document.getElementById('sites-table');
  el.innerHTML=DATA.sites.map((s,i)=>{
    var host='';
    try{if(s.url)host=new URL(s.url).hostname;}catch(e){host=s.hostname||'';}
    if(!host) return ''; // skip entries with no valid URL
    var dir=dirMap[host]||{};
    var scores=Object.entries(dir.cat_scores||{}).filter(e=>e[1]>0).map(e=>{
      var l=Math.round(70-e[1]*5);
      return `<span style="display:inline-block;padding:1px 6px;border-radius:10px;font-size:10px;color:#fff;background:hsl(0,0%,${l}%);margin:1px">${esc(_catName(e[0]))} ${e[1]}</span>`;
    }).join(' ');
    var rating=dir.rating?`<span style="font-weight:700;font-size:11px;color:#171717;">${dir.rating}</span>`:'--';
    var pathCount=hostGroups[host]?hostGroups[host].pages.length:1;
    var pathBadge=pathCount>1?`<span style="font-size:9px;color:#999;margin-left:4px;">(${pathCount} paths)</span>`:'';
    var jaCount=Object.keys(s.keywords_ja||{}).length;
    var zhCount=Object.keys(s.keywords_zh||{}).length;
    var transInfo=(jaCount||zhCount)?`<span style="font-size:9px;color:#aaa;display:block;">${jaCount} JA, ${zhCount} ZH</span>`:'';
    return `<tr><td><b>${esc(s.title)}</b>${pathBadge}<br>${transInfo}</td><td style="font-size:11px;color:#888;max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(s.url)}</td><td>${rating}</td><td>${scores||'--'}</td><td style="font-size:10px">${(s.keywords||[]).slice(0,5).map(k=>`<span class="cat">${k}</span>`).join(' ')}${s.keywords&&s.keywords.length>5?`<span style="color:#999;font-size:9px">+${s.keywords.length-5}</span>`:''}</td><td>${s.priority||5}</td><td style="white-space:nowrap"><button class="btn sm" onclick="editSite(${i})">Edit</button> <button class="btn sm danger" onclick="deleteSite(${i})">Del</button></td></tr>`;
  }).join('');
}

async function deleteSite(idx) {
  if(!confirm('Delete this site?'))return;
  await fetch('/api/sites/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({index:idx})});
  await loadData();renderSitesTable();
}

/* -- Categories Management --------------------------- */
async function addCategory() {
  const slugInput=document.getElementById('c-slug');
  const slug=slugInput.value.trim().toLowerCase().replace(/\\s+/g,'-');
  const editSlug=slugInput.dataset.editSlug||'';
  const desc=document.getElementById('c-desc').value.trim();
  const keywords=getTags('c-keywords');
  if(!slug){setStatus('cat-status','Slug required','err');return;}
  /* If editing, delete old slug first if it changed */
  if(editSlug && editSlug!==slug){
    await fetch('/api/categories/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({slug:editSlug})});
  }
  const resp=await fetch('/api/categories/add',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({slug,description:desc,keywords})});
  const data=await resp.json();
  if(data.ok){
    setStatus('cat-status',editSlug?'Category updated':'Category added','ok');
    slugInput.value='';slugInput.dataset.editSlug='';document.getElementById('c-desc').value='';clearTags('c-keywords');
    await loadData();renderCatsTable();
  } else setStatus('cat-status',data.error,'err');
}

function editCategory(slug) {
  const cat=DATA.categories[slug];
  document.getElementById('c-slug').value=slug;
  document.getElementById('c-slug').dataset.editSlug=slug;
  document.getElementById('c-desc').value=cat.description||'';
  clearTags('c-keywords');
  (cat.keywords||[]).forEach(k=>addTag('c-keywords',k));
  window.scrollTo(0,0);
  setStatus('cat-status','Editing: '+slug,'ok');
}

var _catPalette=[
  {bg:'rgba(254,226,226,0.7)',fg:'#dc2626',glow:'rgba(239,68,68,0.25)'},
  {bg:'rgba(219,234,254,0.7)',fg:'#2563eb',glow:'rgba(59,130,246,0.25)'},
  {bg:'rgba(220,252,231,0.7)',fg:'#16a34a',glow:'rgba(34,197,94,0.25)'},
  {bg:'rgba(254,243,199,0.7)',fg:'#d97706',glow:'rgba(245,158,11,0.25)'},
  {bg:'rgba(237,233,254,0.7)',fg:'#7c3aed',glow:'rgba(139,92,246,0.25)'},
  {bg:'rgba(252,231,243,0.7)',fg:'#db2777',glow:'rgba(236,72,153,0.25)'},
  {bg:'rgba(204,251,241,0.7)',fg:'#0d9488',glow:'rgba(20,184,166,0.25)'},
  {bg:'rgba(255,247,237,0.7)',fg:'#ea580c',glow:'rgba(249,115,22,0.25)'},
];
var _catNodes=[];
var _catAnimId=null;
var _catParticles=[];
var _catLinks=[];
var _catTime=0;
var _catActiveSlug=null;

function renderCatsTable() {
  var el=document.getElementById('cats-table'); el.innerHTML='';
  var map=document.getElementById('cat-map');
  if(!map)return;
  map.querySelectorAll('.cat-node').forEach(function(n){n.remove();});
  closeCatDetail();

  var canvas=document.getElementById('cat-canvas');
  var W=map.offsetWidth, H=Math.max(520, map.offsetWidth*0.55);
  map.style.height=H+'px';
  canvas.width=W; canvas.height=H;

  var entries=Object.entries(DATA.categories);
  if(!entries.length)return;

  // Shared keywords between categories
  var catKwSets={};
  entries.forEach(function(e){catKwSets[e[0]]=new Set(e[1].keywords||[]);});
  _catLinks=[];
  for(var i=0;i<entries.length;i++){
    for(var j=i+1;j<entries.length;j++){
      var shared=[];
      catKwSets[entries[i][0]].forEach(function(k){if(catKwSets[entries[j][0]].has(k))shared.push(k);});
      if(shared.length>0) _catLinks.push({from:i,to:j,shared:shared});
    }
  }

  // Count sites per category
  var catSites={};
  (DATA.sites||[]).forEach(function(s){
    (s.categories||[]).forEach(function(c){
      if(!catSites[c])catSites[c]=[];
      catSites[c].push(s);
    });
  });

  // Adaptive sizing: scale radius by site count relative to max
  var maxSites=1;
  entries.forEach(function(e){var c=catSites[e[0]]||[];if(c.length>maxSites)maxSites=c.length;});
  var N=entries.length;
  // For many categories, shrink them; for few, keep them big
  var minR=N>100?12:N>30?20:N>10?35:58;
  var maxR=N>100?32:N>30?50:N>10?70:90;

  // Adjust map height for many categories
  if(N>50) H=Math.max(H,Math.sqrt(N)*60);
  if(N>200) H=Math.max(H,Math.sqrt(N)*50);
  map.style.height=H+'px';
  canvas.height=H;

  _catNodes=[];
  // Pack layout: place in a spiral from center
  var cx=W/2, cy=H/2;
  var placed=[];

  // Sort by site count descending (biggest bubbles first for better packing)
  var sorted=entries.map(function(e,i){return {slug:e[0],cat:e[1],idx:i,sites:catSites[e[0]]||[]};});
  sorted.sort(function(a,b){return b.sites.length-a.sites.length;});

  sorted.forEach(function(item,si){
    var slug=item.slug, cat=item.cat, col=_catPalette[si%_catPalette.length];
    var kws=cat.keywords||[];
    var sc=item.sites;
    var frac=maxSites>0?sc.length/maxSites:0;
    var r=Math.round(minR+(maxR-minR)*Math.sqrt(frac));
    if(r<minR)r=minR;

    // Spiral placement: find a spot that doesn't overlap
    var x,y,angle=si*2.4,dist=0;
    var found=false;
    for(var attempt=0;attempt<500;attempt++){
      x=cx+Math.cos(angle)*dist;
      y=cy+Math.sin(angle)*dist;
      var overlap=false;
      for(var p=0;p<placed.length;p++){
        var dx=x-placed[p].x, dy=y-placed[p].y;
        var minDist=r+placed[p].r+3;
        if(dx*dx+dy*dy<minDist*minDist){overlap=true;break;}
      }
      if(!overlap && x-r>5 && x+r<W-5 && y-r>5 && y+r<H-5){found=true;break;}
      angle+=0.3;
      dist+=0.8;
    }
    if(!found){x=cx+(Math.random()-0.5)*W*0.8;y=cy+(Math.random()-0.5)*H*0.8;}
    placed.push({x:x,y:y,r:r});

    var node=document.createElement('div');
    node.className='cat-node';
    node.style.cssText='width:'+(r*2)+'px;height:'+(r*2)+'px;left:'+(x-r)+'px;top:'+(y-r)+'px;'+
      'background:'+col.bg+';border:1.5px solid '+col.fg+'30;'+
      'box-shadow:0 2px 12px '+col.glow+';';

    // For small bubbles (many cats), just show the .abbr logo
    var abbr=slug.replace(/-/g,'').replace(/_/g,'').substring(0,3);

    if(r>=28){
      // .slug logo badge
      var icon=document.createElement('div');
      icon.className='cn-icon';
      var svgEl=document.createElementNS('http://www.w3.org/2000/svg','svg');
      var svgW=Math.min(r*1.2,44), svgH=svgW*0.6;
      var fs=Math.max(7,Math.min(12,r*0.3));
      svgEl.setAttribute('viewBox','0 0 40 24');svgEl.setAttribute('width',svgW);svgEl.setAttribute('height',svgH);
      var rectEl=document.createElementNS('http://www.w3.org/2000/svg','rect');
      rectEl.setAttribute('width','40');rectEl.setAttribute('height','24');rectEl.setAttribute('rx','5');rectEl.setAttribute('fill',col.fg);
      var txtEl=document.createElementNS('http://www.w3.org/2000/svg','text');
      txtEl.setAttribute('x','20');txtEl.setAttribute('y','17');txtEl.setAttribute('text-anchor','middle');
      txtEl.setAttribute('font-family','Noto Sans Mono,Consolas,monospace');
      txtEl.setAttribute('font-size','12');txtEl.setAttribute('font-weight','800');txtEl.setAttribute('fill','white');
      txtEl.textContent='.'+abbr;
      svgEl.appendChild(rectEl);svgEl.appendChild(txtEl);
      icon.appendChild(svgEl);
      node.appendChild(icon);
    }

    if(r>=35){
      var nm=document.createElement('div');
      nm.className='cn-name';
      nm.style.color=col.fg;
      nm.style.fontSize=Math.max(8,Math.min(13,r*0.22))+'px';
      nm.textContent=_catName(slug);
      node.appendChild(nm);
    }

    if(r>=45){
      var meta=document.createElement('div');
      meta.className='cn-meta';
      meta.style.color=col.fg;
      meta.textContent=sc.length+' sites';
      node.appendChild(meta);
    }

    node.title=_catName(slug)+' ('+sc.length+' sites, '+kws.length+' keywords)';
    node.onclick=function(){openCatDetail(slug,cat,col,sc);};

    map.appendChild(node);
    _catNodes.push({x:x,y:y,r:r,slug:slug,col:col,keywords:kws,el:node,sites:sc,cat:cat});
  });

  if(_catAnimId) cancelAnimationFrame(_catAnimId);
  _catParticles=[];

  // For small datasets: flat view with full animation
  if(N<=30){
    _catAnimLoop(canvas,W,H);
    return;
  }

  // For large datasets: grouped cluster view
  _renderClusterView(map,canvas,W,H);
}

function openCatDetail(slug,cat,col,sites){
  _catActiveSlug=slug;
  var panel=document.getElementById('cat-detail');

  // Header
  document.getElementById('cd-title').textContent=_catName(slug);
  document.getElementById('cd-title').style.color=col.fg;
  document.getElementById('cd-desc').textContent=cat.description||'No description';

  // Keywords with translations
  var kwEl=document.getElementById('cd-keywords');
  kwEl.innerHTML='';
  (cat.keywords||[]).forEach(function(kw){
    var d=document.createElement('span');
    d.className='cd-kw';
    d.style.cssText='background:'+col.fg+'12;color:'+col.fg+';border:1px solid '+col.fg+'25;';
    var main=document.createTextNode(kw);
    d.appendChild(main);
    // Add translation if available
    var ja=(cat.keywords_ja||{})[kw];
    var zh=(cat.keywords_zh||{})[kw];
    if(ja||zh){
      var tr=document.createElement('span');
      tr.className='cd-kw-tr';
      var parts=[];
      if(ja)parts.push(ja);
      if(zh)parts.push(zh);
      tr.textContent=parts.join(' \u00b7 ');
      d.appendChild(tr);
    }
    kwEl.appendChild(d);
  });

  // Sites
  var sitesEl=document.getElementById('cd-sites');
  sitesEl.innerHTML='';
  if(sites.length===0){
    sitesEl.innerHTML='<div style="color:#aaa;font-size:11px;padding:8px 0;">No sites in this category yet.</div>';
  } else {
    sites.forEach(function(s){
      var row=document.createElement('div');
      row.className='cd-site';
      var host=document.createElement('div');
      var parsed;
      try{parsed=new URL(s.url).hostname;}catch(e){parsed=s.url;}
      host.className='cd-site-host';
      host.textContent=parsed;
      var title=document.createElement('div');
      title.className='cd-site-title';
      title.textContent=s.title||'';
      var left=document.createElement('div');
      left.appendChild(host);
      left.appendChild(title);
      row.appendChild(left);

      // Show matching keyword count as score
      var catKws=new Set(cat.keywords||[]);
      var siteKws=new Set(s.keywords||[]);
      var matched=0;
      catKws.forEach(function(k){if(siteKws.has(k))matched++;});
      var score=document.createElement('div');
      score.className='cd-site-score';
      score.style.cssText='background:'+col.fg+'15;color:'+col.fg+';';
      score.textContent=matched+'/'+catKws.size+' match';
      row.appendChild(score);

      sitesEl.appendChild(row);
    });
  }

  // Scoring breakdown
  var scoringEl=document.getElementById('cd-scoring');
  var totalKw=(cat.keywords||[]).length;
  var sharedWith=[];
  _catLinks.forEach(function(l){
    var entries=Object.entries(DATA.categories);
    if(entries[l.from][0]===slug) sharedWith.push({cat:entries[l.to][0],shared:l.shared});
    if(entries[l.to][0]===slug) sharedWith.push({cat:entries[l.from][0],shared:l.shared});
  });
  var html='<div style="margin-bottom:6px;"><strong>'+totalKw+'</strong> keywords define this category</div>';
  html+='<div style="margin-bottom:6px;"><strong>'+sites.length+'</strong> sites matched via quadratic voting</div>';
  if(sharedWith.length>0){
    html+='<div style="margin-bottom:4px;font-weight:600;">Shared keywords with:</div>';
    sharedWith.forEach(function(sw){
      html+='<div style="padding:2px 0;">\u2022 <strong>'+sw.cat+'</strong>: '+sw.shared.join(', ')+'</div>';
    });
  } else {
    html+='<div style="color:#aaa;">No shared keywords with other categories.</div>';
  }
  scoringEl.innerHTML=html;

  // Action buttons
  document.getElementById('cd-edit-btn').onclick=function(){closeCatDetail();editCategory(slug);};
  document.getElementById('cd-del-btn').onclick=function(){closeCatDetail();deleteCategory(slug);};

  // Highlight the active bubble
  _catNodes.forEach(function(n){
    n.el.style.opacity=n.slug===slug?'1':'0.35';
    n.el.style.filter=n.slug===slug?'brightness(1.05)':'';
  });

  panel.classList.add('open');
}

function closeCatDetail(){
  document.getElementById('cat-detail').classList.remove('open');
  _catActiveSlug=null;
  _catNodes.forEach(function(n){n.el.style.opacity='1';n.el.style.filter='';});
}

// -- Cluster Grouping ---------------------------------
var _clusterGroups=[
  {name:'AI & Machine Learning',match:/^(artificial|machine|deep|natural-lang|computer-vis|neural|cognitive|reinforcement|generative|diffusion|large-lang|prompt|ai-|mlops|explainable|federated|transfer)/},
  {name:'Web Development',match:/^(frontend|backend|fullstack|react|vue|angular|svelte|next|nuxt|web-scrap|crawling|search-eng|graphql|rest-api|websocket|grpc|api-design|api-gate|service-mesh)/},
  {name:'Programming Languages',match:/^(nodejs|python|golang|rust|java$|kotlin|swift|typescript|ruby|php|package-man|npm|pip|cargo)/},
  {name:'Cloud & Infrastructure',match:/^(cloud|devops|ci-cd|container|microservice|kubernetes|docker|podman|server|hosting|domain|dns|datacenter|infrastructure|linux|windows|macos|bsd|edge-comp|distributed|serverless|paas|iaas|saas|lambda|cloud-func)/},
  {name:'Data & Databases',match:/^(database|sql|nosql|postgre|mongodb|redis|elastic|cassandra|big-data|analytics|data-|etl|time-series|sensor-data|bi$|reporting)/},
  {name:'Security & Privacy',match:/^(cyber|penetration|encryption|authentication|zero-trust|firewall|security|vulnerability|malware|antivirus|threat|privacy|gdpr|identity|sso|oauth|kyc|anti-fraud)/},
  {name:'Mobile & Apps',match:/^(mobile|android|ios|react-native|flutter|pwa|responsive)/},
  {name:'DevOps & Operations',match:/^(monitoring|observability|logging|metrics|alerting|incident|testing|qa|unit-test|integration-test|e2e|load-test|chaos|site-reli|backup|disaster|helpdesk|ticketing-sys)/},
  {name:'Blockchain & Web3',match:/^(blockchain|crypto|defi|nft|web3|smart-contract|ethereum|solana|token|dao|staking|cross-chain|layer2|rollup|zk-proof|decentralized|crypto-wallet|payment-proc)/},
  {name:'Business & Finance',match:/^(ecommerce|payment|fintech|banking|insurance|trading|stock|crm|erp|salesforce|hubspot|customer|procurement|contract|legal|compliance|regulation|cost-opt|finops)/},
  {name:'Creative & Design',match:/^(design|ui-ux|graphic|typography|branding|illustration|animation|photography|video-edit|audio|music|sound|3d-model)/},
  {name:'Science & Research',match:/^(science|physics|chemistry|biology|mathematics|statistics|bioinformatics|drug-disc|clinical|genetic|synthetic-bio|quantum|space|aerospace|satellite|astronomy|marine-bio|psychology|neuroscience)/},
  {name:'Communication & Social',match:/^(communication|messaging|email|voip|video-conf|collaboration|social-media|content-creation|influencer|streaming|podcasting|video$|dating|social-net|forums)/},
  {name:'Industry & IoT',match:/^(iot|embedded|arduino|raspberry|sensors|wearable|manufacturing|quality|autonomous|drones|robotics|automation|rpa|workflow|no-code|low-code|digital-twin|simulation|plc)/},
  {name:'Content & Media',match:/^(news|journalism|media|publishing|blogging|rss|entertainment|movies|anime|manga|comics|books|gaming|unity|unreal|game-|vr$|ar$|metaverse|esports|game-stream)/},
  {name:'Health & Wellness',match:/^(healthcare|telemedicine|biotech|pharma|medical|genomics|fitness|nutrition|wellness|mental|meditation|organ|prosthetic|neural-inter)/},
  {name:'Education & Learning',match:/^(education|e-learning|mooc|tutoring|curriculum|assessment|language-learn|translation|localization|i18n|multilingual|machine-trans|speech|accessibility|inclusive)/},
  {name:'Environment & Energy',match:/^(sustainability|renewable|solar|wind|green|carbon|energy|climate|environmental|recycling|waste|water|air-quality|biodiversity|ecosystem|agriculture|farming|food-tech|vertical|precision|aqua)/},
  {name:'Logistics & Transport',match:/^(logistics|shipping|supply|automotive|electric-vehicle|self-driving|railway|transit|urban|smart-cit|marine|ports|fishing|warehousing|inventory|fulfillment)/},
  {name:'Governance & Society',match:/^(government|politics|policy|civic|voting|transparency|nonprofit|charity|volunteer|social-impact|legal-tech|regtech|hr$|recruiting|talent|remote-work|freelanc|gig|project-man|agile|scrum|kanban|jira|productivity|co-working|childcare|parenting)/},
];

function _autoGroup(entries){
  var groups={};
  var ungrouped=[];
  entries.forEach(function(e){
    var slug=e[0],matched=false;
    for(var g=0;g<_clusterGroups.length;g++){
      if(_clusterGroups[g].match.test(slug)){
        var gn=_clusterGroups[g].name;
        if(!groups[gn])groups[gn]=[];
        groups[gn].push(e);
        matched=true;break;
      }
    }
    if(!matched)ungrouped.push(e);
  });
  // Put ungrouped into "Other"
  if(ungrouped.length>0)groups['Other']=ungrouped;
  return groups;
}

var _currentCluster=null; // null=overview, string=zoomed into cluster

function _renderClusterView(map,canvas,W,H){
  if(_catAnimId){cancelAnimationFrame(_catAnimId);_catAnimId=null;}
  closeCatDetail();

  var allEntries=Object.entries(DATA.categories);
  var groups=_autoGroup(allEntries);
  var groupNames=Object.keys(groups).sort(function(a,b){return groups[b].length-groups[a].length;});

  // Build group bar
  var bar=document.getElementById('cat-group-bar');
  bar.innerHTML='';

  // "All" button (shows first/biggest group by default)
  groupNames.forEach(function(gn,gi){
    var btn=document.createElement('button');
    btn.className='cg-btn';
    btn.innerHTML=gn+'<span class="cg-count"> ('+groups[gn].length+')</span>';
    btn.onclick=function(){
      bar.querySelectorAll('.cg-btn').forEach(function(b){b.classList.remove('active');});
      btn.classList.add('active');
      _showGroupBubbles(gn,groups[gn],_catPalette[gi%_catPalette.length],map,canvas,W);
    };
    bar.appendChild(btn);
  });

  // Auto-select the first group
  var firstBtn=bar.querySelector('.cg-btn');
  if(firstBtn)firstBtn.click();
}

function _showGroupBubbles(groupName,entries,groupCol,map,canvas,W){
  // Clear existing bubbles
  map.querySelectorAll('.cat-node').forEach(function(n){n.remove();});
  if(_catAnimId){cancelAnimationFrame(_catAnimId);_catAnimId=null;}
  closeCatDetail();
  _catParticles=[];

  // Count sites per category
  var catSites={};
  (DATA.sites||[]).forEach(function(s){(s.categories||[]).forEach(function(c){
    if(!catSites[c])catSites[c]=[];catSites[c].push(s);
  });});

  // Sort by site count
  entries.sort(function(a,b){return (catSites[b[0]]||[]).length-(catSites[a[0]]||[]).length;});

  var N=entries.length;
  var H=Math.max(500,W*0.55);
  map.style.height=H+'px';
  canvas.width=W;canvas.height=H;

  // Use the original circle/spiral layout -- small enough to animate
  var maxSites=1;
  entries.forEach(function(e){var c=(catSites[e[0]]||[]).length;if(c>maxSites)maxSites=c;});

  _catNodes=[];
  _catLinks=[];

  // Scatter randomly across the map with padding
  var pad=80;

  entries.forEach(function(e,i){
    var slug=e[0],cat=e[1];
    var col=_catPalette[i%_catPalette.length];
    var kws=cat.keywords||[];
    var sc=catSites[slug]||[];
    var frac=maxSites>0?sc.length/maxSites:0;
    var r=Math.max(45,Math.min(85,40+Math.sqrt(frac)*40+kws.length*2));
    // Random position, seeded by index for consistency
    var x=pad+r+((Math.sin(i*7.31+2.1)*0.5+0.5)*(W-2*pad-2*r));
    var y=pad+r+((Math.cos(i*5.17+3.7)*0.5+0.5)*(H-2*pad-2*r));

    var node=document.createElement('div');
    node.className='cat-node';
    node.style.cssText='width:'+(r*2)+'px;height:'+(r*2)+'px;left:'+(x-r)+'px;top:'+(y-r)+'px;'+
      'background:'+col.bg+';border:2px solid '+col.fg+'25;'+
      'box-shadow:0 4px 24px '+col.glow+',inset 0 -4px 12px '+col.fg+'08;';

    var abbr=slug.replace(/-/g,'').replace(/_/g,'').substring(0,3);
    var icon=document.createElement('div');
    icon.className='cn-icon';
    var svgEl=document.createElementNS('http://www.w3.org/2000/svg','svg');
    svgEl.setAttribute('viewBox','0 0 40 24');svgEl.setAttribute('width',Math.min(r*1.1,44));svgEl.setAttribute('height',Math.min(r*0.66,26));
    var rectEl=document.createElementNS('http://www.w3.org/2000/svg','rect');
    rectEl.setAttribute('width','40');rectEl.setAttribute('height','24');rectEl.setAttribute('rx','5');rectEl.setAttribute('fill',col.fg);
    var txtEl=document.createElementNS('http://www.w3.org/2000/svg','text');
    txtEl.setAttribute('x','20');txtEl.setAttribute('y','17');txtEl.setAttribute('text-anchor','middle');
    txtEl.setAttribute('font-family','Noto Sans Mono,Consolas,monospace');
    txtEl.setAttribute('font-size','12');txtEl.setAttribute('font-weight','800');txtEl.setAttribute('fill','white');
    txtEl.textContent='.'+abbr;
    svgEl.appendChild(rectEl);svgEl.appendChild(txtEl);icon.appendChild(svgEl);

    var nm=document.createElement('div');nm.className='cn-name';nm.style.color=col.fg;
    nm.style.fontSize=Math.max(9,Math.min(13,r*0.18))+'px';
    nm.textContent=_catName(slug);

    var meta=document.createElement('div');meta.className='cn-meta';meta.style.color=col.fg;
    meta.textContent=sc.length+' sites \u00b7 '+kws.length+' kw';

    node.appendChild(icon);node.appendChild(nm);node.appendChild(meta);
    node.title=_catName(slug)+' ('+sc.length+' sites, '+kws.length+' kw)';
    node.onclick=(function(s,c,cl,si){return function(){openCatDetail(s,c,cl,si);};})(slug,cat,col,sc);

    map.appendChild(node);
    _catNodes.push({x:x,y:y,r:r,slug:slug,col:col,keywords:kws,el:node,sites:sc,cat:cat});
  });

  // Gentle float animation -- no connections/particles, just organic drift
  _catFloatLoop(canvas,W,H);
}

function _catFloatLoop(canvas,W,H){
  var ctx=canvas.getContext('2d');
  ctx.clearRect(0,0,W,H);
  var grd=ctx.createRadialGradient(W/2,H/2,0,W/2,H/2,W*0.35);
  grd.addColorStop(0,'rgba(139,92,246,0.025)');grd.addColorStop(1,'rgba(139,92,246,0)');
  ctx.fillStyle=grd;ctx.fillRect(0,0,W,H);

  // Smooth noise-based floating with wall clamping
  function noise(t,seed){
    return Math.sin(t*0.31+seed*7.13)*0.5
          +Math.sin(t*0.17+seed*3.71)*0.3
          +Math.sin(t*0.53+seed*11.3)*0.15
          +Math.sin(t*0.07+seed*1.97)*0.4;
  }

  _catNodes.forEach(function(n,i){
    n.origX=n.x;
    n.origY=n.y;
    n.seed=i;
    n.el.style.willChange='transform';
  });

  function tick(){
    _catTime+=0.003;
    var t=_catTime;
    _catNodes.forEach(function(n){
      var dx=noise(t,n.seed)*8;
      var dy=noise(t+100,n.seed+50)*10;
      var nx=n.origX+dx;
      var ny=n.origY+dy;
      // Clamp to container bounds
      if(nx-n.r<0)nx=n.r;
      if(nx+n.r>W)nx=W-n.r;
      if(ny-n.r<0)ny=n.r;
      if(ny+n.r>H)ny=H-n.r;
      n.el.style.left=(nx-n.r)+'px';
      n.el.style.top=(ny-n.r)+'px';
    });
    _catAnimId=requestAnimationFrame(tick);
  }
  tick();
}

function _catAnimLoop(canvas,W,H){
  var ctx=canvas.getContext('2d');
  ctx.clearRect(0,0,W,H);
  _catTime+=0.006;

  // Float nodes gently
  _catNodes.forEach(function(n,i){
    var dx=Math.sin(_catTime*0.7+i*1.3)*0.2;
    var dy=Math.cos(_catTime*0.5+i*1.7)*0.18;
    n.x+=dx; n.y+=dy;
    n.el.style.left=(n.x-n.r)+'px';
    n.el.style.top=(n.y-n.r)+'px';
  });


  // Center glow
  var grd=ctx.createRadialGradient(W/2,H/2,0,W/2,H/2,W*0.35);
  grd.addColorStop(0,'rgba(139,92,246,0.025)');
  grd.addColorStop(1,'rgba(139,92,246,0)');
  ctx.fillStyle=grd;
  ctx.fillRect(0,0,W,H);

  _catAnimId=requestAnimationFrame(function(){_catAnimLoop(canvas,W,H);});
}

function _catAnimLoopLite(canvas,W,H){
  // Only animate the top N largest bubbles -- the rest stay static via CSS
  var topN=Math.min(20,Math.max(8,Math.floor(_catNodes.length*0.04)));
  // _catNodes is sorted biggest-first from the spiral packing
  var animated=_catNodes.slice(0,topN);
  // Give static bubbles a pure-CSS float via animation
  _catNodes.slice(topN).forEach(function(n,i){
    n.el.style.animation='catDrift '+(4+i%6)+'s ease-in-out '+(i%30*0.2)+'s infinite alternate';
  });

  var ctx=canvas.getContext('2d');
  function tick(){
    ctx.clearRect(0,0,W,H);
    _catTime+=0.006;

    // Animate only the top bubbles via JS
    animated.forEach(function(n,i){
      var dx=Math.sin(_catTime*0.6+i*1.1)*0.4;
      var dy=Math.cos(_catTime*0.45+i*1.4)*0.35;
      n.x+=dx; n.y+=dy;
      n.el.style.left=(n.x-n.r)+'px';
      n.el.style.top=(n.y-n.r)+'px';
    });


    _catAnimId=requestAnimationFrame(tick);
  }
  tick();
}

/* -- Discover Tab ----------------------------------- */
var _discCountOptions=[10,50,100];
var _discSelectedCount=50;
function _discGetSelectedSources(){
  var s=[];
  if(document.getElementById('disc-src-wikidata')&&document.getElementById('disc-src-wikidata').checked) s.push('wikidata');
  if(document.getElementById('disc-src-realestate')&&document.getElementById('disc-src-realestate').checked) s.push('realestate');
  if(document.getElementById('disc-src-yacy')&&document.getElementById('disc-src-yacy').checked) s.push('yacy');
  return s;
}
function _discUpdateSrc(){
  document.querySelectorAll('.disc-src').forEach(function(lbl){
    var cb=lbl.querySelector('input');
    if(cb&&cb.checked){
      lbl.style.background='#5b21b6';lbl.style.color='#fff';
    }else{
      lbl.style.background='#fff';lbl.style.color='#5b21b6';
    }
  });
}
window.addEventListener('DOMContentLoaded',function(){_discUpdateSrc();});
var _discFoundSites=[];
var _discPillColors=[
  {bg:'#ede9fe',fg:'#5b21b6',border:'#c4b5fd'},
  {bg:'#dbeafe',fg:'#2563eb',border:'#93c5fd'},
  {bg:'#dcfce7',fg:'#16a34a',border:'#86efac'},
  {bg:'#fef3c7',fg:'#d97706',border:'#fcd34d'},
  {bg:'#fce7f3',fg:'#db2777',border:'#f9a8d4'},
];

function initDiscoverPills(){
  var el=document.getElementById('disc-count-pills');
  if(!el||el.children.length>0)return;
  _discCountOptions.forEach(function(n,i){
    var btn=document.createElement('button');
    var active=n===_discSelectedCount;
    btn.style.cssText='padding:8px 20px;border-radius:20px;font-size:13px;font-weight:700;cursor:pointer;border:1.5px solid '+(active?'#171717':'#ddd')+';background:'+(active?'#171717':'white')+';color:'+(active?'white':'#555')+';transition:all .2s;';
    btn.textContent=n.toLocaleString()+' sites';
    btn.onmouseenter=function(){if(n!==_discSelectedCount)this.style.borderColor='#171717';};
    btn.onmouseleave=function(){if(n!==_discSelectedCount)this.style.borderColor='#ddd';};
    btn.onclick=function(){
      _discSelectedCount=n;
      var pills=el.children;
      for(var p=0;p<pills.length;p++){
        var act=_discCountOptions[p]===n;
        pills[p].style.background=act?'#171717':'white';
        pills[p].style.color=act?'white':'#555';
        pills[p].style.borderColor=act?'#171717':'#ddd';
      }
    };
    el.appendChild(btn);
  });
}

function discPrefillFromCategory(){
  var slug=document.getElementById('disc-category').value.trim();
  if(!slug)return;
  var cat=DATA.categories[slug];
  if(!cat){setStatus('disc-ai-status','Category not found','err');return;}
  clearTags('disc-keywords');
  (cat.keywords||[]).forEach(function(k){addTag('disc-keywords',k);});
  setStatus('disc-ai-status','Loaded '+((cat.keywords||[]).length)+' keywords from '+slug,'ok');
}

// Tier groupings for the 20 real-estate-DB categories
var _RE_DB_TIERS = {
  'Sector': ['residential','commercial','industrial','hospitality','healthcare-real-estate','land-development','data-center-infra','agriculture-rural'],
  'Role': ['reit','private-equity-fund','investment-firm','property-management','brokerage','development-construction','architecture-design','proptech'],
  'Region': ['real-estate-japan','real-estate-europe','real-estate-asia-pacific','real-estate-americas'],
};

async function discLoadREDBCats(){
  var el=document.getElementById('disc-redb-cats');
  if(!el)return;
  try{
    var r=await fetch('/api/categories/realestate-db');
    var cats=await r.json();
    if(!cats||!Object.keys(cats).length){el.innerHTML='<i style="color:#888;">No real-estate DB categories yet.</i>';return;}
    var html='';
    Object.keys(_RE_DB_TIERS).forEach(function(tier){
      var slugs=_RE_DB_TIERS[tier].filter(function(s){return cats[s];});
      if(!slugs.length)return;
      html+='<div style="margin-top:8px;"><div style="font-size:10px;font-weight:700;color:#5b21b6;margin-bottom:4px;">'+tier+'</div><div style="display:flex;flex-wrap:wrap;gap:4px;">';
      slugs.forEach(function(s){
        var c=cats[s]; var n=c.count||0;
        html+='<button type="button" onclick="discPickREDB(&apos;'+s+'&apos;)" style="font-size:11px;padding:4px 10px;border:1px solid #c4b5fd;background:#fff;color:#5b21b6;border-radius:14px;cursor:pointer;font-family:inherit;" title="'+(c.description||'')+'">'+s+' <span style="opacity:0.6;">('+n+')</span></button>';
      });
      html+='</div></div>';
    });
    el.innerHTML=html;
  }catch(e){el.innerHTML='<i style="color:#888;">Could not load.</i>';}
}
function discPickREDB(slug){
  var inp=document.getElementById('disc-category');
  inp.value=slug;
  inp.dispatchEvent(new Event('change'));
  // Auto-tick the realestate source
  var cb=document.getElementById('disc-src-realestate');
  if(cb&&!cb.checked){cb.checked=true;_discUpdateSrc();}
  // Pre-fill keywords from the real-estate DB definition (fetched via /api/categories/realestate-db)
  fetch('/api/categories/realestate-db').then(function(r){return r.json();}).then(function(cats){
    var cat=cats[slug];
    if(!cat||!cat.keywords)return;
    clearTags('disc-keywords');
    cat.keywords.slice(0,12).forEach(function(k){addTag('disc-keywords',k);});
  });
}
// Lazy-load when the panel becomes visible
(function(){
  var loaded=false;
  function tryLoad(){
    var el=document.getElementById('disc-redb-cats');
    if(el&&!loaded){loaded=true;discLoadREDBCats();}
  }
  document.addEventListener('click',function(e){
    if(e.target&&(e.target.tagName==='SUMMARY'||e.target.closest('summary'))) tryLoad();
  });
  // Also try on tab switch
  setTimeout(tryLoad, 1500);
})();

async function discAiSuggest(){
  var cat=document.getElementById('disc-category').value.trim()||'general';
  var kws=getTags('disc-keywords');
  var btn=document.getElementById('disc-ai-btn');
  btn.disabled=true;btn.textContent='Thinking...';
  setStatus('disc-ai-status','Asking AI for keyword suggestions...','ok');
  try{
    var resp=await fetch('/api/discover/ai-keywords',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({category:cat,keywords:kws})});
    var data=await resp.json();
    if(data.ok&&data.keywords){
      data.keywords.forEach(function(k){addTag('disc-keywords',k);});
      setStatus('disc-ai-status','Added '+data.keywords.length+' AI-suggested keywords','ok');
    }else{
      setStatus('disc-ai-status',data.error||'AI suggestion failed','err');
    }
  }catch(e){setStatus('disc-ai-status','Error: '+e,'err');}
  btn.disabled=false;btn.textContent='AI Suggest Keywords';
}

function discSetStep(n,state,detail){
  // state: 'active','done','error'
  var icons={active:'\u25CF',done:'\u2714',error:'\u2718',pending:'\u25CB'};
  for(var s=1;s<=7;s++){
    var el=document.getElementById('disc-step-'+s);
    if(!el)continue;
    if(s<n){el.className='disc-pstep done';el.querySelector('.disc-picon').textContent=icons.done;}
    else if(s===n){el.className='disc-pstep '+state;el.querySelector('.disc-picon').textContent=icons[state];}
    else{el.className='disc-pstep';el.querySelector('.disc-picon').textContent=icons.pending;}
  }
  if(detail)document.getElementById('disc-progress-detail').textContent=detail;
}

var _crawlTimer=null;
function _trackCrawlProgress(cat, total){
  discSetStep(7,'active','Extracting keywords from crawled sites...');
  document.getElementById('disc-crawl-bar').style.display='block';
  var startTime=Date.now();

  function poll(){
    fetch('/api/discover/status?category='+encodeURIComponent(cat)).then(function(r){return r.json()}).then(function(d){
      var withKw=d.in_category_with_keywords||0;
      var inCat=d.in_category||0;
      var dormant=d.in_category_dormant||0;
      var active=inCat-dormant;
      var pct=inCat>0?Math.min(100,Math.round(withKw/inCat*100)):0;

      document.getElementById('disc-crawl-label').textContent='Keywords extracted: '+withKw+' / '+inCat+' sites';
      document.getElementById('disc-crawl-pct').textContent=pct+'%';
      document.getElementById('disc-crawl-fill').style.width=pct+'%';
      document.getElementById('disc-crawl-scored').textContent=active+' active (scored) / '+dormant+' dormant (awaiting keywords)';

      if(dormant===0||(Date.now()-startTime)>300000){
        discSetStep(7,'done',withKw+' sites with keywords, '+active+' scored in "'+cat+'"');
        document.getElementById('disc-progress-detail').textContent=
          'Complete! '+withKw+' sites have keywords extracted. '+active+' scored via quadratic formula in "'+cat+'".';
        clearInterval(_crawlTimer);
        _crawlTimer=null;
      }else{
        discSetStep(7,'active','Keywords: '+withKw+'/'+inCat+' extracted ('+dormant+' awaiting crawl)');
      }
    }).catch(function(){});
  }

  if(_crawlTimer)clearInterval(_crawlTimer);
  poll();
  _crawlTimer=setInterval(poll,5000);
}

async function discAutoRun(){
  var cat=document.getElementById('disc-category').value.trim();
  var kws=getTags('disc-keywords');
  if(!cat){setStatus('disc-search-status','Enter a category slug','err');return;}
  if(!kws.length){setStatus('disc-search-status','Add at least one keyword','err');return;}

  // Clear previous results
  document.getElementById('disc-results').style.display='none';
  document.getElementById('disc-ai-kws').innerHTML='';
  document.getElementById('disc-results-list').innerHTML='';

  var btn=document.getElementById('disc-auto-btn');
  btn.disabled=true;btn.textContent='Running...';
  setStatus('disc-search-status','','');

  // Show progress
  var prog=document.getElementById('disc-progress');
  prog.style.display='block';
  document.getElementById('disc-results').style.display='none';

  // Step 1: creating
  discSetStep(1,'active','Creating category "'+cat+'"...');
  await new Promise(function(r){setTimeout(r,300);});

  // Step 2: AI keywords
  discSetStep(2,'active','Asking AI to expand keywords...');

  // Step 3-5 happen on server
  discSetStep(3,'active','Searching P2P network for up to '+_discSelectedCount+' sites...');

  try{
    var resp=await fetch('/api/discover/auto',{
      method:'POST',
      headers:{'Content-Type':'application/json'},
      credentials:'include',
      body:JSON.stringify({category:cat,keywords:kws,max_sites:_discSelectedCount,sources:_discGetSelectedSources()})
    });
    var data=await resp.json();

    if(!data.ok){
      discSetStep(3,'error',data.error||'Failed');
      btn.disabled=false;btn.textContent='Discover Sites';
      return;
    }

    // Update steps based on result
    discSetStep(1,'done','');
    discSetStep(2,'done','');

    // AI keywords are already saved to the category on the server -- don't re-add to UI input

    discSetStep(3,'done','Found '+data.sites_found+' sites from peers');
    var srcSummary='';
    if(data.source_counts){
      var parts=[];
      if(data.source_counts.wikidata)parts.push(data.source_counts.wikidata+' Wikidata');
      if(data.source_counts.realestate)parts.push(data.source_counts.realestate+' Real-estate DB');
      if(data.source_counts.yacy)parts.push(data.source_counts.yacy+' YaCy');
      if(parts.length)srcSummary=' ('+parts.join(' + ')+')';
    }
    discSetStep(4,'done',data.sites_added+' sites added as dormant'+srcSummary);
    discSetStep(5,'done','Crawling in background -- sites wake when content matches keywords');

    // Step 6: Show translations
    discSetStep(6,'active','Loading translations...');
    _discCurrentCat=cat;
    _discCurrentKeywords=kws;
    if(data.translations&&(data.translations.slug_ja||data.translations.slug_zh)){
      discShowTranslations(cat,kws,data.translations);
      discSetStep(6,'done','Translations ready for review');
    }else{
      // Fetch translations from AI
      try{
        var tr=await fetch('/api/discover/translate',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({category:cat,keywords:kws})});
        var td=await tr.json();
        if(td.ok) discShowTranslations(cat,_discCurrentKeywords,td.translations);
        discSetStep(6,'done','Translations ready for review');
      }catch(e){discSetStep(6,'error','Translation failed');}
    }

    document.getElementById('disc-progress-detail').textContent=
      'Done! '+data.sites_added+' dormant sites added to "'+cat+'". Review translations below.';

    // Start crawl progress tracker
    if(data.sites_added>0) _trackCrawlProgress(cat, data.sites_added);

    // Show results
    var wrap=document.getElementById('disc-results');
    wrap.style.display='block';
    document.getElementById('disc-results-title').textContent=data.sites_added+' sites added to "'+cat+'"';

    // AI keywords are already saved to category on the server -- no need to display separately
    document.getElementById('disc-ai-kws').innerHTML='';

    // Refresh dashboard
    await loadData();
    discLoadStatus();

  }catch(e){
    discSetStep(3,'error','Error: '+e);
    // Still try translations even if P2P failed -- category was created in step 1
    _discCurrentCat=cat;
    _discCurrentKeywords=kws;
    discSetStep(6,'active','Loading translations...');
    try{
      var tr2=await fetch('/api/discover/translate',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({category:cat,keywords:kws})});
      var td2=await tr2.json();
      if(td2.ok){discShowTranslations(cat,kws,td2.translations);discSetStep(6,'done','Translations ready for review');}
      else discSetStep(6,'error','Translation failed');
    }catch(e2){discSetStep(6,'error','Translation error');}
  }
  btn.disabled=false;btn.textContent='Discover Sites';
}

function discClearResults(){
  _discFoundSites=[];
  document.getElementById('disc-results').style.display='none';
  document.getElementById('disc-translations').style.display='none';
}

var _discCurrentCat='';
var _discCurrentKeywords=[];

function discShowTranslations(cat,keywords,trans){
  document.getElementById('disc-translations').style.display='block';
  document.getElementById('disc-trans-slug-en').textContent=cat;
  document.getElementById('disc-trans-slug-ja').value=trans.slug_ja||'';
  document.getElementById('disc-trans-slug-zh').value=trans.slug_zh||'';
  var kwJa=trans.keywords_ja||{};
  var kwZh=trans.keywords_zh||{};
  var el=document.getElementById('disc-trans-keywords');
  var html='<table style="width:100%;font-size:12px;border-collapse:collapse;">';
  html+='<thead><tr style="background:#f8f5ff;"><th style="text-align:left;padding:6px 10px;color:#5b21b6;">Keyword</th><th style="text-align:left;padding:6px 10px;color:#5b21b6;">日本語</th><th style="text-align:left;padding:6px 10px;color:#5b21b6;">中文</th></tr></thead><tbody>';
  keywords.forEach(function(kw,i){
    var bg=i%2===0?'#fff':'#faf8ff';
    html+='<tr style="background:'+bg+';">';
    html+='<td style="padding:4px 10px;color:#333;font-weight:500;">'+kw+'</td>';
    html+='<td style="padding:4px 4px;"><input type="text" data-kw="'+kw+'" data-lang="ja" value="'+(kwJa[kw]||'').replace(/"/g,'&quot;')+'" style="width:100%;font-size:12px;padding:3px 6px;border:1px solid #e8e0f0;border-radius:4px;"></td>';
    html+='<td style="padding:4px 4px;"><input type="text" data-kw="'+kw+'" data-lang="zh" value="'+(kwZh[kw]||'').replace(/"/g,'&quot;')+'" style="width:100%;font-size:12px;padding:3px 6px;border:1px solid #e8e0f0;border-radius:4px;"></td>';
    html+='</tr>';
  });
  html+='</tbody></table>';
  el.innerHTML=html;
  setStatus('disc-trans-status','','');
}

async function discSaveTranslations(){
  var trans={
    slug_ja:document.getElementById('disc-trans-slug-ja').value.trim(),
    slug_zh:document.getElementById('disc-trans-slug-zh').value.trim(),
    keywords_ja:{},
    keywords_zh:{}
  };
  document.querySelectorAll('#disc-trans-keywords input[data-kw]').forEach(function(inp){
    var kw=inp.getAttribute('data-kw');
    var lang=inp.getAttribute('data-lang');
    var val=inp.value.trim();
    if(val){
      if(lang==='ja') trans.keywords_ja[kw]=val;
      else trans.keywords_zh[kw]=val;
    }
  });
  try{
    var resp=await fetch('/api/discover/save-translations',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({category:_discCurrentCat,translations:trans})});
    var data=await resp.json();
    if(data.ok) setStatus('disc-trans-status','Translations saved','ok');
    else setStatus('disc-trans-status',data.error||'Failed','err');
  }catch(e){setStatus('disc-trans-status','Error: '+e,'err');}
}

async function discRetranslate(){
  setStatus('disc-trans-status','Asking AI to translate...','');
  try{
    var resp=await fetch('/api/discover/translate',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({category:_discCurrentCat,keywords:_discCurrentKeywords})});
    var data=await resp.json();
    if(data.ok){
      discShowTranslations(_discCurrentCat,_discCurrentKeywords,data.translations);
      setStatus('disc-trans-status','AI translations loaded -- review and save','ok');
    }else{setStatus('disc-trans-status',data.error||'Failed','err');}
  }catch(e){setStatus('disc-trans-status','Error: '+e,'err');}
}

// Init discover tab when shown
var _origShowTab=showTab;
showTab=function(name){
  _origShowTab(name);
  if(name==='discover'){initDiscoverPills();discLoadStatus();}
};

async function discLoadStatus(){
  // Fetch crawl status + discovery status in parallel
  try{
    var [crawlResp,discResp]=await Promise.all([
      fetch('/api/crawl-status',{credentials:'include'}),
      fetch('/api/discovery/status',{credentials:'include'})
    ]);
    var crawl=await crawlResp.json();
    var disc=await discResp.json();

    // Update stat cards
    document.getElementById('disc-stat-local').textContent=(crawl.index_count||0).toLocaleString();
    var allSites=crawl.sites||[];
    var dormantCount=0;
    (DATA.sites||[]).forEach(function(s){if(s._dormant)dormantCount++;});
    document.getElementById('disc-stat-sites').textContent=allSites.length;
    document.getElementById('disc-stat-cats').textContent=Object.keys(DATA.categories||{}).length;
    document.getElementById('disc-stat-dormant').textContent=dormantCount;

    // YaCy status indicator
    var yBox=document.getElementById('disc-stat-yacy-box');
    var yEl=document.getElementById('disc-stat-yacy');
    if(crawl.index_count!==undefined){
      yEl.textContent='Online';yEl.style.color='#16a34a';
      yBox.style.background='#f0fdf4';
    }else{
      yEl.textContent='Offline';yEl.style.color='#ef4444';
      yBox.style.background='#fef2f2';
    }

    // Per-category bars
    var catCounts={};
    (crawl.sites||[]).forEach(function(s){
      (s.categories||[]).forEach(function(c){catCounts[c]=(catCounts[c]||0)+1;});
    });
    var sorted=Object.entries(catCounts).sort(function(a,b){return b[1]-a[1];});
    var maxCount=sorted.length?sorted[0][1]:1;
    var barsEl=document.getElementById('disc-cat-bars');
    barsEl.innerHTML='';
    sorted.forEach(function(e,i){
      var slug=e[0],count=e[1];
      var pct=Math.round(count/maxCount*100);
      var col=_bubbleColors[i%_bubbleColors.length];
      var row=document.createElement('div');
      row.style.cssText='display:flex;align-items:center;gap:8px;margin-bottom:3px;cursor:pointer;';
      row.onclick=function(){
        document.getElementById('disc-category').value=slug;
        discPrefillFromCategory();
      };
      row.innerHTML='<span style="width:120px;font-size:11px;font-weight:600;color:#333;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">'+_catName(slug)+'</span>'+
        '<div style="flex:1;height:14px;background:#f0f0f0;border-radius:7px;overflow:hidden;">'+
          '<div style="height:100%;width:'+pct+'%;background:'+col.fg+';border-radius:7px;transition:width .5s;"></div>'+
        '</div>'+
        '<span style="font-size:11px;font-weight:700;color:#555;min-width:30px;text-align:right;">'+count+'</span>';
      barsEl.appendChild(row);
    });
  }catch(e){
    // Try just crawl-status alone (discovery/status may need feature access)
    try{
      var r=await fetch('/api/crawl-status',{credentials:'include'});
      var c=await r.json();
      if(c.index_count!==undefined){
        document.getElementById('disc-stat-local').textContent=(c.index_count||0).toLocaleString();
        document.getElementById('disc-stat-yacy').textContent='Online';
        document.getElementById('disc-stat-yacy').style.color='#16a34a';
        document.getElementById('disc-stat-yacy-box').style.background='#f0fdf4';
      }
    }catch(e2){
      document.getElementById('disc-stat-yacy').textContent='Error';
      document.getElementById('disc-stat-yacy').style.color='#ef4444';
    }
  }
}

var _deleteConfirmEl=null;
function deleteCategory(slug) {
  // Show inline confirmation instead of browser popup
  if(_deleteConfirmEl){_deleteConfirmEl.remove();_deleteConfirmEl=null;}
  var overlay=document.createElement('div');
  overlay.style.cssText='position:fixed;top:0;left:0;right:0;bottom:0;background:rgba(0,0,0,0.4);z-index:999;display:flex;align-items:center;justify-content:center;';
  var box=document.createElement('div');
  box.style.cssText='background:#fff;border-radius:12px;padding:24px 28px;max-width:360px;text-align:center;box-shadow:0 12px 40px rgba(0,0,0,0.2);';
  box.innerHTML='<div style="font-size:15px;font-weight:700;margin-bottom:8px;">Delete "'+_catName(slug)+'"?</div>'
    +'<div style="font-size:13px;color:#888;margin-bottom:20px;">This will remove the category and all its keyword associations.</div>'
    +'<div style="display:flex;gap:10px;justify-content:center;">'
    +'<button id="del-cancel" style="padding:8px 20px;border:1px solid #ddd;border-radius:8px;background:#fff;cursor:pointer;font-size:13px;font-weight:600;">Cancel</button>'
    +'<button id="del-confirm" style="padding:8px 20px;border:none;border-radius:8px;background:#ef4444;color:#fff;cursor:pointer;font-size:13px;font-weight:700;">Delete</button>'
    +'</div>';
  overlay.appendChild(box);
  document.body.appendChild(overlay);
  _deleteConfirmEl=overlay;
  overlay.onclick=function(e){if(e.target===overlay){overlay.remove();_deleteConfirmEl=null;}};
  document.getElementById('del-cancel').onclick=function(){overlay.remove();_deleteConfirmEl=null;};
  document.getElementById('del-confirm').onclick=async function(){
    overlay.remove();_deleteConfirmEl=null;
    // Pop animation on the bubble
    if(typeof _catNodes!=='undefined'){
      for(var j=0;j<_catNodes.length;j++){
        if(_catNodes[j].slug===slug&&_catNodes[j].el){
          _catNodes[j].el.classList.add('popping');
          break;
        }
      }
    }
    await new Promise(function(r){setTimeout(r,500);});
    await fetch('/api/categories/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({slug})});
    await loadData();renderCatsTable();
  };
}

/* -- Staging --------------------------------------- */
async function stageUrl() {
  var url=document.getElementById('stage-url').value.trim();
  if(!url){setStatus('stage-status','URL required','err');return;}
  setStatus('stage-status','Submitting for crawl & analysis...','ok');
  try {
    var resp=await fetch('/api/staging/add',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({url:url})});
    var data=await resp.json();
    if(data.error){setStatus('stage-status',data.error,'err');return;}
    setStatus('stage-status','Submitted! Crawling and analyzing in background. Refresh in a few seconds.','ok');
    document.getElementById('stage-url').value='';
    setTimeout(loadStaging,5000);
  }catch(e){setStatus('stage-status','Error: '+e,'err');}
}

async function loadStaging() {
  try {
    var resp=await fetch('/api/staging');
    var items=await resp.json();
    var el=document.getElementById('staging-list');
    if(!items.length){el.innerHTML='<p style="color:#888;text-align:center;padding:20px;">No staged sites.</p>';return;}
    el.innerHTML=items.map(function(s){
      var statusBadge='<span style="display:inline-block;padding:2px 8px;border-radius:10px;font-size:10px;font-weight:700;'+
        (s.status==='analyzed'?'background:#e8f5e9;color:#2e7d32':s.status==='pending_crawl'?'background:#fff3e0;color:#e65100':'background:#fce4ec;color:#c62828')+'">'+s.status+'</span>';
      var kwChips=(s.keywords_en||[]).slice(0,15).map(function(k){return '<span style="display:inline-block;padding:2px 6px;background:#f0f0f0;border-radius:3px;font-size:10px;margin:1px;">'+k+'</span>';}).join('');
      var catChips=(s.suggested_categories||[]).map(function(c){return '<span style="display:inline-block;padding:2px 8px;background:#171717;color:#fff;border-radius:3px;font-size:10px;margin:1px;">'+_catName(c)+'</span>';}).join('');
      var jaCount=Object.keys(s.keywords_ja||{}).length;
      var zhCount=Object.keys(s.keywords_zh||{}).length;
      return '<div style="padding:14px;border:1px solid #e0e0e0;border-radius:8px;margin-bottom:10px;background:#fff;">'+
        '<div style="display:flex;align-items:center;gap:10px;margin-bottom:8px;">'+
          '<strong style="font-size:14px;flex:1;">'+s.hostname+'</strong>'+statusBadge+
        '</div>'+
        (s.title&&s.title!==s.hostname?'<div style="font-size:12px;color:#555;margin-bottom:4px;">'+s.title+'</div>':'')+
        (s.description?'<div style="font-size:11px;color:#888;margin-bottom:6px;">'+s.description+'</div>':'')+
        (catChips?'<div style="margin-bottom:4px;">Categories: '+catChips+'</div>':'')+
        (kwChips?'<div style="margin-bottom:4px;">Keywords: '+kwChips+(s.keywords_en.length>15?'<span style="font-size:10px;color:#999;">+' + (s.keywords_en.length-15) + ' more</span>':'')+'</div>':'')+
        '<div style="font-size:10px;color:#999;margin-bottom:8px;">Translations: '+jaCount+' JA, '+zhCount+' ZH &middot; Added: '+s.added.split('T')[0]+'</div>'+
        '<div style="display:flex;gap:6px;">'+
          (s.status==='analyzed'?'<button class="btn primary" onclick="approveStaged(&quot;'+s.hostname+'&quot;)" style="font-size:11px;padding:5px 14px;">Approve</button>':'')+
          '<button class="btn secondary" onclick="reanalyzeStaged(&quot;'+s.hostname+'&quot;)" style="font-size:11px;padding:5px 14px;">Re-analyze</button>'+
          '<button class="btn" onclick="rejectStaged(&quot;'+s.hostname+'&quot;)" style="font-size:11px;padding:5px 14px;background:#ef4444;color:#fff;">Reject</button>'+
        '</div>'+
      '</div>';
    }).join('');
  }catch(e){}
}

async function approveStaged(hostname) {
  var resp=await fetch('/api/staging/approve',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({hostname:hostname})});
  var data=await resp.json();
  if(data.ok){setStatus('stage-status','Approved: '+hostname+' added to directory','ok');loadStaging();renderSitesTable();}
  else setStatus('stage-status',data.error||data.message,'err');
}

async function rejectStaged(hostname) {
  if(!confirm('Remove '+hostname+' from staging?'))return;
  await fetch('/api/staging/reject',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({hostname:hostname})});
  loadStaging();
}

async function reanalyzeStaged(hostname) {
  setStatus('stage-status','Re-analyzing '+hostname+'...','ok');
  await fetch('/api/staging/reanalyze',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({hostname:hostname})});
  setTimeout(loadStaging,5000);
}

async function crawlAll() {
  setStatus('crawl-status','Submitting to YaCy...','ok');
  const resp=await fetch('/api/crawl-all');const data=await resp.json();
  const ok=data.results.filter(r=>r.submitted).length;
  setStatus('crawl-status',`Submitted ${ok}/${data.results.length} sites`,'ok');
  setTimeout(refreshCrawlMonitor,2000);
}

async function stopCrawl() {
  await fetch('/api/crawl-stop',{method:'POST'});
  setStatus('crawl-status','All crawls stopped.','ok');
  setTimeout(refreshCrawlMonitor,1000);
}

async function refreshCrawlMonitor() {
  try {
    const resp=await fetch('/api/crawl-status');
    const d=await resp.json();
    document.getElementById('cm-index').textContent=d.index_count.toLocaleString();
    document.getElementById('cm-urls').textContent=d.url_count.toLocaleString();
    document.getElementById('cm-sites').textContent=d.sites.length;
    const h=Math.floor(d.uptime_minutes/60);
    const m=d.uptime_minutes%60;
    document.getElementById('cm-uptime').textContent=h>0?h+'h '+m+'m':m+'m';

    const map=document.getElementById('cm-map');
    map.innerHTML='';
    d.sites.forEach(function(s){
      const catCount=s.categories.length;
      let bg='#ddd';let fg='#888';
      if(catCount>=5){bg='#171717';fg='#fff';}
      else if(catCount>=3){bg='#555';fg='#fff';}
      else if(catCount>=1){bg='#999';fg='#fff';}
      const kwCount=s.keywords.length;
      const size=Math.max(28,Math.min(56,20+kwCount*3));
      const el=document.createElement('div');
      el.style.cssText='width:'+size+'px;height:'+size+'px;border-radius:50%;background:'+bg+';color:'+fg+';display:flex;align-items:center;justify-content:center;font-size:9px;font-weight:700;cursor:pointer;transition:transform .15s;';
      el.title=s.hostname+'\\nCategories: '+(s.categories.map(function(c){return _catName(c);}).join(', ')||'none')+'\\nKeywords: '+kwCount;
      el.textContent=s.hostname.split('.')[0].substring(0,4);
      el.onclick=function(){document.getElementById('crawl-url').value=s.url;};
      el.onmouseover=function(){this.style.transform='scale(1.2)';};
      el.onmouseout=function(){this.style.transform='scale(1)';};
      map.appendChild(el);
    });
  }catch(e){}
}

// Auto-refresh crawl monitor when the tab is shown
document.addEventListener('DOMContentLoaded',function(){
  if(typeof showTab==='function'){
    var _origShowTab=showTab;
    showTab=function(t){_origShowTab(t);if(t==='crawl')refreshCrawlMonitor();};
  }
  // Attach click handlers to crawl tab
  document.querySelectorAll('.tab').forEach(function(t){
    if(t.textContent.trim()==='Crawl'||t.getAttribute('data-i18n')==='crawl'){
      t.addEventListener('click',function(){setTimeout(refreshCrawlMonitor,200);});
    }
  });
});

/* -- CSV Export/Import ------------------------------- */
function exportCSV() {
  window.location.href='/api/export';
}
function importCSV(input) {
  if(!input.files.length)return;
  const file=input.files[0];
  const reader=new FileReader();
  reader.onload=async function(){
    const csv=reader.result;
    const mode=confirm('Replace all existing sites? OK = Replace all / Cancel = Add new only')?'replace':'add';
    setStatus('site-status','Starting import...','ok');
    try {
      const resp=await fetch('/api/import',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({csv,mode})});
      const data=await resp.json();
      if(data.ok){
        const total=data.total||0;
        setStatus('site-status','Import in progress: 0 / '+total+' sites processed. Page will reload when done.','ok');
        // Poll every 5s and reload when done
        let polls=0;
        const poll=setInterval(async function(){
          polls++;
          try{
            const r=await fetch('/api/directory');
            const d=await r.json();
            const n=(d.directory||[]).length;
            setStatus('site-status','Import in progress: '+n+' sites so far... ('+Math.round(polls*5)+'s)','ok');
            if(polls>120){clearInterval(poll);await loadData();renderSitesTable();setStatus('site-status','Import complete: '+n+' sites','ok');}
          }catch(e){}
        },5000);
        // Also reload after estimated time (2s per site)
        setTimeout(async function(){
          clearInterval(poll);
          await loadData();renderSitesTable();
          setStatus('site-status','Import complete!','ok');
        }, Math.min(total*2000+5000, 300000));
      } else setStatus('site-status','Error: '+data.error,'err');
    } catch(e){ setStatus('site-status','Error: '+e,'err'); }
  };
  reader.readAsText(file);
  input.value='';
}

/* -- Users Management ------------------------------- */
var USERS=[];
async function loadUsers(){
  try{const r=await fetch('/api/users');if(r.ok){USERS=await r.json();renderUsersTable();}}catch(e){}
  loadEmailConfig();
}

async function loadEmailConfig(){
  try{
    var r=await fetch('/api/email/config',{credentials:'include'});
    var cfg=await r.json();
    document.getElementById('email-host').value=cfg.smtp_host||'';
    document.getElementById('email-port').value=cfg.smtp_port||'';
    document.getElementById('email-from').value=cfg.from_addr||'';
    document.getElementById('email-user').value=cfg.smtp_user||'';
    document.getElementById('email-pass').value=cfg.smtp_pass||'';
    document.getElementById('email-tls').checked=cfg.smtp_tls==='true';
    document.getElementById('email-enabled').checked=cfg.enabled==='true';
  }catch(e){}
}

async function saveEmailConfig(){
  var cfg={
    smtp_host:document.getElementById('email-host').value,
    smtp_port:document.getElementById('email-port').value,
    from_addr:document.getElementById('email-from').value,
    smtp_user:document.getElementById('email-user').value,
    smtp_pass:document.getElementById('email-pass').value,
    smtp_tls:document.getElementById('email-tls').checked?'true':'false',
    enabled:document.getElementById('email-enabled').checked?'true':'false',
  };
  try{
    var r=await fetch('/api/email/config',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify(cfg)});
    var d=await r.json();
    setStatus('email-status',d.ok?'Settings saved':'Error: '+(d.error||''),'ok');
  }catch(e){setStatus('email-status','Error: '+e,'err');}
}

async function testEmail(){
  var to=prompt('Send test email to:');
  if(!to)return;
  setStatus('email-status','Sending test email...','ok');
  try{
    var r=await fetch('/api/email/test',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({to:to})});
    var d=await r.json();
    setStatus('email-status',d.ok?'Test email sent to '+to:'Failed: '+(d.error||''),d.ok?'ok':'err');
  }catch(e){setStatus('email-status','Error: '+e,'err');}
}
function renderUsersTable(){
  var t=LOCALES[LANG]||LOCALES['en']||{};
  var el=document.getElementById('users-table');
  el.innerHTML=USERS.map(function(u){
    return '<tr><td><b>'+esc(u.username)+'</b></td><td>'+esc(u.role)+'</td><td style="font-size:11px;color:#888">'+esc(u.created_at||'')+'</td><td style="white-space:nowrap"><button class="btn sm" onclick="editUser('+u.id+')">'+(t.edit||'Edit')+'</button> <button class="btn sm danger" onclick="deleteUser('+u.id+',\\''+esc(u.username)+'\&apos;)">'+(t.delete||'Del')+'</button></td></tr>';
  }).join('');
}
async function saveUser(){
  var id=document.getElementById('u-edit-id').value;
  var username=document.getElementById('u-username').value.trim();
  var role=document.getElementById('u-role').value;
  var password=document.getElementById('u-password').value;
  if(!username){setStatus('user-status','Username required','err');return;}
  if(id){
    await fetch('/api/users/update',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:parseInt(id),username:username,role:role})});
    if(password) await fetch('/api/users/password',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:parseInt(id),password:password})});
    setStatus('user-status','User updated','ok');
  } else {
    if(!password){setStatus('user-status','Password required','err');return;}
    var r=await fetch('/api/users/add',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:username,password:password,role:role})});
    var d=await r.json();
    if(d.ok) setStatus('user-status','User created','ok'); else{setStatus('user-status',d.error,'err');return;}
  }
  clearUserForm();await loadUsers();
}
function editUser(id){
  var u=USERS.find(function(x){return x.id===id;});if(!u)return;
  document.getElementById('u-edit-id').value=u.id;
  document.getElementById('u-username').value=u.username;
  document.getElementById('u-role').value=u.role;
  document.getElementById('u-password').value='';
  window.scrollTo(0,0);setStatus('user-status','Editing: '+u.username,'ok');
}
function clearUserForm(){
  document.getElementById('u-edit-id').value='';
  document.getElementById('u-username').value='';
  document.getElementById('u-role').value='user';
  document.getElementById('u-password').value='';
}
async function deleteUser(id,name){
  if(!confirm('Delete user '+name+'?'))return;
  await fetch('/api/users/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:id})});
  setStatus('user-status','Deleted','ok');await loadUsers();
}

/* -- Invite Codes & Features ------------------------ */
var ALL_FEATURES={};

async function loadInviteFeatures(){
  var r=await fetch('/api/features',{credentials:'include'});
  var d=await r.json();
  ALL_FEATURES=d.all_features||{};
  var el=document.getElementById('invite-features');
  el.innerHTML=Object.keys(ALL_FEATURES).map(function(k){
    return '<label style="display:flex;align-items:center;gap:4px;font-size:12px;cursor:pointer;background:#f3f3f3;padding:4px 10px;border-radius:6px;">'+
      '<input type="checkbox" class="invite-feat-cb" value="'+k+'" style="width:auto;margin:0;" checked> '+ALL_FEATURES[k]+
    '</label>';
  }).join('');
}

async function generateInvite(){
  var feats=[];
  document.querySelectorAll('.invite-feat-cb:checked').forEach(function(cb){feats.push(cb.value);});
  if(!feats.length){alert('Select at least one feature');return;}
  var maxUses=parseInt(document.getElementById('invite-max-uses').value)||1;
  var expDays=parseInt(document.getElementById('invite-expires').value)||30;
  var r=await fetch('/api/invites/create',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',
    body:JSON.stringify({features:feats,max_uses:maxUses,expires_days:expDays})});
  var d=await r.json();
  if(d.ok){
    var code=d.invite.code;
    document.getElementById('invite-result').innerHTML=
      '<div style="background:#dcfce7;padding:10px 14px;border-radius:8px;font-size:13px;">'+
        'Code: <strong style="font-family:monospace;font-size:15px;letter-spacing:1px;user-select:all;">'+code+'</strong>'+
        ' <button onclick="navigator.clipboard.writeText(\\x27'+code+'\\x27);this.textContent=\\x27Copied!\\x27" style="margin-left:8px;font-size:11px;padding:3px 8px;border:1px solid #16a34a;border-radius:4px;background:white;cursor:pointer;color:#16a34a;">Copy</button>'+
      '</div>';
    loadInvites();
  }else{
    document.getElementById('invite-result').innerHTML='<div style="color:#ef4444;">'+d.error+'</div>';
  }
}

async function loadInvites(){
  var r=await fetch('/api/invites?all=1',{credentials:'include'});
  var codes=await r.json();
  var tb=document.getElementById('invites-table');
  tb.innerHTML=codes.map(function(c){
    var feats=c.features.map(function(f){return '<span style="background:#f0f0f0;padding:1px 6px;border-radius:4px;font-size:10px;">'+f+'</span>';}).join(' ');
    var exp=c.expires_at?new Date(c.expires_at).toLocaleDateString():'Never';
    var created=new Date(c.created_at).toLocaleDateString();
    var used=c.use_count+'/'+c.max_uses;
    var full=c.use_count>=c.max_uses;
    return '<tr style="'+(full?'opacity:0.5;':'')+'">'+
      '<td><code style="font-size:12px;user-select:all;">'+c.code+'</code></td>'+
      '<td>'+feats+'</td>'+
      '<td>'+used+'</td>'+
      '<td>'+exp+'</td>'+
      '<td>'+created+'</td>'+
      '<td><button class="btn-sm" onclick="deleteInvite('+c.id+')">Del</button></td>'+
    '</tr>';
  }).join('');
}

async function deleteInvite(id){
  await fetch('/api/invites/delete',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({id:id})});
  loadInvites();
}

async function loadUsersForFeatures(){
  var r=await fetch('/api/users',{credentials:'include'});
  var users=await r.json();
  var sel=document.getElementById('feature-user-select');
  sel.innerHTML='<option value="">-- select --</option>'+users.map(function(u){
    return '<option value="'+u.id+'">'+u.username+' ('+u.role+')</option>';
  }).join('');
}

async function loadUserFeatures(uid){
  if(!uid){document.getElementById('feature-checkboxes').innerHTML='';return;}
  var r=await fetch('/api/features/user?user_id='+uid,{credentials:'include'});
  var d=await r.json();
  var feats=d.features||[];
  var el=document.getElementById('feature-checkboxes');
  el.innerHTML=Object.keys(d.all_features||ALL_FEATURES).map(function(k){
    var checked=feats.indexOf(k)>=0?' checked':'';
    var label=d.all_features?d.all_features[k]:k;
    return '<label style="display:flex;align-items:center;gap:4px;font-size:12px;cursor:pointer;background:#f3f3f3;padding:4px 10px;border-radius:6px;">'+
      '<input type="checkbox" class="user-feat-cb" value="'+k+'" style="width:auto;margin:0;"'+checked+'> '+label+
    '</label>';
  }).join('');
}

async function saveUserFeatures(){
  var uid=document.getElementById('feature-user-select').value;
  if(!uid){setStatus('feature-status','Select a user','err');return;}
  var feats=[];
  document.querySelectorAll('.user-feat-cb:checked').forEach(function(cb){feats.push(cb.value);});
  await fetch('/api/features/set',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',
    body:JSON.stringify({user_id:parseInt(uid),features:feats})});
  setStatus('feature-status','Features updated','ok');
}

async function loadAuthProvider(){
  var r=await fetch('/api/auth/provider',{credentials:'include'});
  var d=await r.json();
  var el=document.getElementById('auth-provider-info');
  if(d.provider==='workos'){
    el.innerHTML='<span style="color:#16a34a;font-weight:600;">WorkOS AuthKit</span> -- SSO enabled. Users authenticate via WorkOS hosted UI.';
  }else{
    el.innerHTML='<span style="font-weight:600;">Local Auth</span> -- Using built-in username/password. '+
      'To enable WorkOS SSO, set <code>WORKOS_API_KEY</code> and <code>WORKOS_CLIENT_ID</code> in <code>.env</code>.';
  }
}

/* -- Crawl & Index ---------------------------------- */
var YACY='http://localhost:8090';
var indexedData=[],directoryData2=[];
function scoreColorA(v){return 'hsl('+Math.round(v*12)+',70%,42%)';}

async function crawlSingle(depth){
  var url=document.getElementById('crawl-url').value.trim();
  if(!url){setStatus('crawl-status','URL required','err');return;}
  setStatus('crawl-status','Submitting (depth '+depth+')...','ok');
  try{
    var r=await fetch('/api/crawl',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:url,depth:depth})});
    var d=await r.json();
    if(d.submitted) setStatus('crawl-status','Submitted: '+url+' (depth '+depth+')','ok');
    else setStatus('crawl-status','Failed to submit','err');
    document.getElementById('crawl-url').value='';
  }catch(e){setStatus('crawl-status','Error: '+e,'err');}
}
function crawlLocal(){crawlSingle(1);}
function crawlDeep(){crawlSingle(3);}
async function batchCrawl(){
  var file=document.getElementById('batch-file').files[0];
  if(!file){setStatus('batch-status','Select a file','err');return;}
  var text=await file.text();var urls=[];
  if(file.name.endsWith('.json')){try{urls=JSON.parse(text).map(function(x){return{url:x.url||x,depth:x.depth||1};});}catch(e){setStatus('batch-status','Invalid JSON','err');return;}}
  else{text.split('\\n').forEach(function(line){line=line.trim();if(!line||line.startsWith('url'))return;var p=line.split(',');urls.push({url:p[0].trim(),depth:parseInt(p[1])||1});});}
  setStatus('batch-status','Crawling '+urls.length+'...','ok');
  var ok=0;for(var i=0;i<urls.length;i++){try{await fetch(YACY+'/Crawler_p.html?crawlingURL='+encodeURIComponent(urls[i].url)+'&crawlingDepth='+urls[i].depth+'&crawlingQ=true&indexText=on&indexMedia=on');ok++;}catch(e){}}
  setStatus('batch-status','Submitted '+ok+'/'+urls.length,'ok');
}
async function loadIndexed(){
  try{
    var[sr,dr]=await Promise.all([fetch(YACY+'/solr/select?q=*:*&rows=500&wt=json&fl=sku,title_s,host_s,size_i,load_date_dt').then(r=>r.json()),fetch('/api/directory').then(r=>r.json())]);
    indexedData=sr.response.docs||[];directoryData2=dr.directory||[];
    var dm={};directoryData2.forEach(d=>{dm[d.hostname]=d;});
    renderIndexedAdmin(dm);
    document.getElementById('indexed-count').textContent=indexedData.length+' documents';
  }catch(e){document.getElementById('indexed-table').innerHTML='<tr><td colspan="6" style="color:#888;text-align:center">Could not load</td></tr>';}
}
function renderIndexedAdmin(dm){
  var f=(document.getElementById('index-filter').value||'').toLowerCase();
  var rows=indexedData.filter(d=>{if(!f)return true;return(d.sku||'').toLowerCase().includes(f)||(d.title_s||'').toLowerCase().includes(f)||(d.host_s||'').toLowerCase().includes(f);});
  document.getElementById('indexed-table').innerHTML=rows.map(d=>{
    var h=d.host_s||'',info=dm[h]||{};
    var scores=Object.entries(info.cat_scores||{}).filter(e=>e[1]>0).map(e=>'<span style="display:inline-block;padding:1px 6px;border-radius:10px;font-size:10px;color:#fff;background:'+scoreColorA(e[1])+';margin:1px">'+e[0]+' '+e[1]+'</span>').join(' ')||'--';
    var kws=(info.keywords||[]).slice(0,5).map(k=>'<span class="cat">'+k+'</span>').join(' ');
    var dt=d.load_date_dt?(new Date(d.load_date_dt)).toLocaleDateString():'--';
    return '<tr><td style="font-size:11px;max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap"><a href="'+(d.sku||'')+'" target="_blank" style="color:#000">'+(d.sku||'')+'</a></td><td>'+(d.title_s||'')+'</td><td>'+h+'</td><td>'+scores+'</td><td style="font-size:10px">'+kws+'</td><td style="font-size:11px">'+dt+'</td></tr>';
  }).join('');
}
function filterIndexed(){var dm={};directoryData2.forEach(d=>{dm[d.hostname]=d;});renderIndexedAdmin(dm);}
function exportIndexed(fmt){
  if(fmt==='json'){var b=new Blob([JSON.stringify(indexedData,null,2)],{type:'application/json'});var a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='indexed.json';a.click();}
  else{var csv='url,title,host\\n';indexedData.forEach(d=>{csv+=(d.sku||'')+','+(d.title_s||'')+','+(d.host_s||'')+'\\n';});var b=new Blob([csv],{type:'text/csv'});var a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='indexed.csv';a.click();}
}
async function loadStats(){
  try{var r=await fetch(YACY+'/solr/select?q=*:*&rows=0&wt=json');var d=await r.json();document.getElementById('index-stats').innerHTML='<strong>'+d.response.numFound+'</strong> documents in index';}
  catch(e){document.getElementById('index-stats').textContent='Could not load';}
}
async function clearIndex(){
  if(!confirm('Delete all indexed data?'))return;
  setStatus('clear-status','Clearing...','ok');
  try{await fetch(YACY+'/solr/update?commit=true',{method:'POST',headers:{'Content-Type':'text/xml'},body:'<delete><query>*:*</query></delete>'});setStatus('clear-status','Cleared','ok');loadStats();}
  catch(e){setStatus('clear-status','Error','err');}
}
var scheduleTimer=null;
function saveSchedule(){var f=document.getElementById('crawl-freq').value;localStorage.setItem('condo-crawl-freq',f);startSchedule(parseInt(f));setStatus('schedule-status',f==='0'?'Disabled':'Saved','ok');updateScheduleInfo();}
function updateScheduleInfo(){var f=parseInt(localStorage.getItem('condo-crawl-freq')||'0');var el=document.getElementById('schedule-info');if(!f){el.textContent='Disabled';return;}var labels={'3600':'hour','21600':'6h','43200':'12h','86400':'day','604800':'week','2592000':'month'};el.textContent='Every '+(labels[f]||f+'s');}
function startSchedule(f){if(scheduleTimer)clearInterval(scheduleTimer);if(!f)return;scheduleTimer=setInterval(function(){fetch('/api/crawl-all');updateScheduleInfo();},f*1000);}
function initSchedule(){var f=localStorage.getItem('condo-crawl-freq')||'0';document.getElementById('crawl-freq').value=f;startSchedule(parseInt(f));updateScheduleInfo();}

/* -- i18n ------------------------------------------- */
var LOCALES={};
function _gc(){var m=document.cookie.match(/(?:^|; )condo-lang=([^;]*)/);return m?m[1]:null;}
function _sc(l){document.cookie='condo-lang='+l+';path=/;max-age=31536000;SameSite=Lax';}
var _ck=_gc();var LANG=_ck||localStorage.getItem('condo-lang')||(navigator.language.startsWith('ja')?'ja':navigator.language.startsWith('zh')?'zh':navigator.language.startsWith('fr')?'fr':navigator.language.startsWith('it')?'it':navigator.language.startsWith('de')?'de':navigator.language.startsWith('ko')?'ko':navigator.language.startsWith('es')?'es':'en');if(_ck)localStorage.setItem('condo-lang',_ck);

async function loadLocales(){
  try{const r=await fetch('/api/locales');LOCALES=await r.json();applyLang();}catch(e){}
}
function applyLang(){
  var t=LOCALES[LANG]||LOCALES['en']||{};
  // Title and tagline
  var title=document.getElementById('app-title');
  var tagline=document.getElementById('app-tagline');
  var footer=document.getElementById('app-footer');
  if(title&&t.app_name) title.textContent=t.app_name;
  if(tagline&&t.app_tagline) tagline.textContent=t.app_tagline;
  if(footer&&t.footer) footer.textContent=t.footer;
  // Lang button
  var sel=document.getElementById('lang-sel');
  if(sel) sel.value=LANG;
  // All data-i18n elements
  document.querySelectorAll('[data-i18n]').forEach(function(el){
    var key=el.getAttribute('data-i18n');
    if(t[key]) el.textContent=t[key];
  });
  // All data-ph-i18n placeholders
  document.querySelectorAll('[data-ph-i18n]').forEach(function(el){
    var key=el.getAttribute('data-ph-i18n');
    if(t[key]) el.placeholder=t[key];
  });
}
function setLang(l){
  LANG=l;
  localStorage.setItem('condo-lang',LANG);
  _sc(LANG);
  applyLang();
  // Re-render category views with new language
  var activePanel=document.querySelector('.panel.active');
  if(activePanel){
    var id=activePanel.id;
    if(id==='panel-categories') renderCatsTable();
    if(id==='panel-sites') renderSitesTable();
    if(id==='panel-staging') loadStaging();
  }
  renderCatCheckboxes();
}
function toggleLang(){var _langs=['en','ja','zh','fr','it','de','ko','es'];var i=_langs.indexOf(LANG);setLang(_langs[(i+1)%_langs.length]);}

/* -- Helpers ----------------------------------------- */
function setStatus(id,msg,type){const el=document.getElementById(id);el.textContent=msg;el.className='status '+type;}
function esc(s){const d=document.createElement('div');d.textContent=s;return d.innerHTML;}
loadData().then(function(){renderSitesTable();});
loadLocales();
</script>
</body>
</html>'''


# -- Orbit Page ------------------------------------------------

ORBIT_PAGE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>.condo orbit</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
@import url('https://fonts.googleapis.com/css2?family=Press+Start+2P&family=Noto+Sans+Mono:wght@700;900&display=swap');
*{margin:0;padding:0;box-sizing:border-box}
html,body{width:100%;height:100%;overflow:hidden;background:#0a0a0f;font-family:'Press Start 2P',monospace;color:#e0e0e0}
canvas{display:block;position:fixed;top:0;left:0;width:100vw;height:100vh}
''' + navbar_css() + '''
.condo-nav{position:fixed;z-index:20}
.ob-controls{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.launch-wrap{display:flex;align-items:center;gap:6px}
.launch-wrap input{background:rgba(255,255,255,0.06);border:1px solid rgba(255,255,255,0.12);color:#ddd;padding:7px 14px;border-radius:20px;font-size:12px;width:220px;outline:none;transition:border-color .2s,width .3s}
.launch-wrap input:focus{border-color:#ff8c00;width:300px}
.launch-wrap input::placeholder{color:#555}
.launch-btn{background:#ff8c00;color:#000;border:none;padding:6px 14px;border-radius:20px;font-size:11px;font-weight:700;cursor:pointer;transition:background .15s}
.launch-btn:hover{background:#ffaa33}
.ctrl{display:flex;align-items:center;gap:10px}
.ctrl label{font-size:10px;color:#555;text-transform:uppercase;letter-spacing:0.05em}
.ctrl input[type=range]{width:70px;accent-color:#ff8c00;cursor:pointer}
.ctrl button{background:rgba(255,255,255,0.06);border:1px solid rgba(255,255,255,0.1);color:#888;padding:5px 12px;border-radius:14px;font-size:10px;font-weight:600;cursor:pointer;transition:all .15s}
.ctrl button:hover{color:#fff;border-color:#ff8c00}
.cat-pills{position:fixed;top:60px;left:0;right:0;z-index:19;display:flex;gap:6px;padding:6px 20px;overflow-x:auto;background:linear-gradient(180deg,rgba(10,10,15,0.7) 0%,rgba(10,10,15,0) 100%);pointer-events:none;scrollbar-width:none}
.cat-pills::-webkit-scrollbar{display:none}
.cat-pills>*{pointer-events:auto}
.cat-pill{padding:4px 12px;border-radius:2px;font-size:7px;font-weight:400;cursor:pointer;border:1px solid rgba(255,255,255,0.1);background:rgba(255,255,255,0.04);color:#777;transition:all .2s;white-space:nowrap;flex-shrink:0;font-family:'Press Start 2P',monospace}
.cat-pill:hover{color:#fff;border-color:rgba(255,255,255,0.3)}
.cat-pill.active{color:#fff;border-color:currentColor}
.info-panel{position:fixed;bottom:20px;right:20px;z-index:30;width:340px;max-height:60vh;overflow-y:auto;background:rgba(14,14,20,0.95);backdrop-filter:blur(16px);-webkit-backdrop-filter:blur(16px);border:1px solid rgba(255,255,255,0.08);border-radius:16px;padding:20px;display:none;box-shadow:0 12px 40px rgba(0,0,0,0.5);animation:panelIn .25s ease}
.info-panel.open{display:block}
@keyframes panelIn{from{transform:translateY(20px);opacity:0}to{transform:translateY(0);opacity:1}}
.info-panel .close{position:absolute;top:10px;right:14px;background:none;border:none;color:#555;font-size:18px;cursor:pointer;padding:4px}
.info-panel .close:hover{color:#ff8c00}
.ip-title{font-size:16px;font-weight:800;color:#fff;margin-bottom:2px;letter-spacing:-0.02em}
.ip-host{font-size:11px;color:#666;margin-bottom:12px}
.ip-row{display:flex;align-items:center;justify-content:space-between;margin-bottom:6px}
.ip-label{font-size:10px;color:#555;text-transform:uppercase;letter-spacing:0.05em}
.ip-val{font-size:13px;font-weight:700;color:#ddd}
.ip-cats{display:flex;flex-wrap:wrap;gap:4px;margin:10px 0}
.ip-cat{padding:3px 10px;border-radius:12px;font-size:10px;font-weight:600;color:#fff}
.ip-kw{display:flex;flex-wrap:wrap;gap:3px;margin:8px 0}
.ip-kw span{padding:2px 8px;border-radius:10px;font-size:9px;background:rgba(255,255,255,0.06);color:#888}
.ip-links{display:flex;gap:8px;margin-top:14px;flex-wrap:wrap}
.ip-links a{padding:6px 14px;border-radius:10px;font-size:11px;font-weight:600;text-decoration:none;transition:all .15s}
.ip-link-primary{background:#ff8c00;color:#000}
.ip-link-primary:hover{background:#ffaa33}
.ip-link-sec{background:rgba(255,255,255,0.06);color:#aaa;border:1px solid rgba(255,255,255,0.1)}
.ip-link-sec:hover{color:#fff;border-color:#ff8c00}
</style>
</head>
<body>
''' + navbar_html('orbit', 'ob-lang', 'obSetLang(this.value)') + '''
<div class="cat-pills" id="cat-pills"></div>
<div class="info-panel" id="info-panel">
  <button class="close" onclick="closeInfo()">&times;</button>
  <div class="ip-title" id="ip-title"></div>
  <div class="ip-host" id="ip-host"></div>
  <div class="ip-row"><span class="ip-label">Rating</span><span class="ip-val" id="ip-rating"></span></div>
  <div class="ip-row"><span class="ip-label">Pages</span><span class="ip-val" id="ip-pages"></span></div>
  <div id="ip-cats-wrap" class="ip-cats"></div>
  <div class="ip-label" style="margin-top:8px">Keywords</div>
  <div id="ip-kw-wrap" class="ip-kw"></div>
  <div class="ip-links" id="ip-links"></div>
</div>
<canvas id="orbit-canvas"></canvas>
<script>
function _gc(){var m=document.cookie.match(/(?:^|; )condo-lang=([^;]*)/);return m?m[1]:null;}
function _sc(l){document.cookie='condo-lang='+l+';path=/;max-age=31536000;SameSite=Lax';}
var _obCk=_gc();
var _obLang=_obCk||localStorage.getItem('condo-lang')||(navigator.language.startsWith('ja')?'ja':navigator.language.startsWith('zh')?'zh':navigator.language.startsWith('fr')?'fr':navigator.language.startsWith('it')?'it':navigator.language.startsWith('de')?'de':navigator.language.startsWith('ko')?'ko':navigator.language.startsWith('es')?'es':'en');
if(_obCk)localStorage.setItem('condo-lang',_obCk);
(function(){var s=document.getElementById('ob-lang');if(s)s.value=_obLang;})();
function obSetLang(l){_obLang=l;localStorage.setItem('condo-lang',l);_sc(l);document.getElementById('ob-lang').value=l;renderPills();renderInfo();}
var _obCats={};
function _catName(slug){
  if(!slug)return '';
  var cat=_obCats[slug];
  if(cat){var s=cat['slug_'+_obLang];if(s)return s;}
  return slug.replace(/_/g,' ').replace(/-/g,' ');
}
function _kwName(kw,site){
  if(_obLang==='en')return kw;
  var trans=site['keywords_'+_obLang];
  if(trans&&trans[kw])return trans[kw];
  return kw;
}
var _orbitColors=['#dc2626','#2563eb','#16a34a','#d97706','#7c3aed','#db2777','#0d9488','#ea580c','#6366f1','#0891b2','#ca8a04','#e11d48','#059669','#8b5cf6','#f59e0b','#14b8a6'];
var _catColorMap={};var _catColorIdx=0;
function catColor(slug){if(_catColorMap[slug])return _catColorMap[slug];_catColorMap[slug]=_orbitColors[_catColorIdx%_orbitColors.length];_catColorIdx++;return _catColorMap[slug];}
function hexToRgb(h){return{r:parseInt(h.slice(1,3),16),g:parseInt(h.slice(3,5),16),b:parseInt(h.slice(5,7),16)};}

var canvas=document.getElementById('orbit-canvas');
var ctx=canvas.getContext('2d');
var W,H;
function resize(){W=canvas.width=window.innerWidth;H=canvas.height=window.innerHeight;}
resize();window.addEventListener('resize',resize);

var stars=[];
function genStars(){stars=[];for(var i=0;i<400;i++){stars.push({x:Math.random()*4000-2000,y:Math.random()*4000-2000,r:Math.random()*1.2+0.3,ts:Math.random()*0.02+0.005,tp:Math.random()*Math.PI*2,br:Math.random()*0.5+0.5});}}
genStars();

var orbs=[];var catCentroids={};var zoom=1;var speed=1;var camX=0,camY=0;
var activeCat=null;var selectedOrb=null;var dragOrb=null;var dragOffX=0,dragOffY=0;
var mouseWorld={x:0,y:0};var hoverOrb=null;var lastTime=0;
var G=800;var CENTROID_G=200;var REPULSION=5000;var DAMPING=0.98;var PERTURB=0.15;

var _dirData=[];
function loadData(){
  Promise.all([fetch('/api/directory').then(function(r){return r.json();}),fetch('/api/categories').then(function(r){return r.json();})]).then(function(res){
    _dirData=res[0].directory||[];_obCats=res[1]||{};initOrbs();renderPills();
  });
}
function initOrbs(){
  orbs=[];_catColorIdx=0;_catColorMap={};
  var catSlugs=Object.keys(_obCats).sort();
  catSlugs.forEach(function(s){catColor(s);});
  var catArr=catSlugs.filter(function(s){return _dirData.some(function(d){return d.categories&&d.categories.indexOf(s)>=0;});});
  catCentroids={};
  var cRadius=Math.min(W,H)*0.8;
  catArr.forEach(function(slug,i){
    var angle=(i/catArr.length)*Math.PI*2-Math.PI/2;
    catCentroids[slug]={x:Math.cos(angle)*cRadius,y:Math.sin(angle)*cRadius};
  });
  _dirData.forEach(function(site){
    var rating=site.rating||1;
    var radius=Math.max(15,Math.min(60,rating*6));
    var primaryCat=(site.categories&&site.categories.length>0)?site.categories[0]:'';
    var col;
    if(primaryCat){col=catColor(primaryCat);}
    else{var h=0;for(var ci=0;ci<site.hostname.length;ci++)h=((h<<5)-h)+site.hostname.charCodeAt(ci);col=_orbitColors[((h%_orbitColors.length)+_orbitColors.length)%_orbitColors.length];}
    var rgb=hexToRgb(col);
    var startX=0,startY=0;
    if(primaryCat&&catCentroids[primaryCat]){
      startX=catCentroids[primaryCat].x+(Math.random()-0.5)*cRadius*0.5;
      startY=catCentroids[primaryCat].y+(Math.random()-0.5)*cRadius*0.5;
    }else{startX=(Math.random()-0.5)*W*1.5;startY=(Math.random()-0.5)*H*1.5;}
    orbs.push({x:startX,y:startY,vx:(Math.random()-0.5)*2,vy:(Math.random()-0.5)*2,radius:radius,color:col,rgb:rgb,hostname:site.hostname,title:site.title||site.hostname,rating:rating,categories:site.categories||[],keywords:(site.keywords||[]).slice(0,15),site:site,dragging:false,trail:[],launched:false});
  });
}
function renderPills(){
  var el=document.getElementById('cat-pills');
  var catSlugs=Object.keys(_obCats).sort();
  var html='<div class="cat-pill'+(activeCat===null?' active':'')+'" onclick="filterCat(null)" style="'+(activeCat===null?'color:#ff8c00;border-color:#ff8c00':'')+'">All</div>';
  catSlugs.forEach(function(slug){
    var col=catColor(slug);var isActive=activeCat===slug;
    html+='<div class="cat-pill'+(isActive?' active':'')+'" onclick="filterCat(&#39;'+slug+'&#39;)" style="'+(isActive?'color:'+col+';border-color:'+col:'')+'">'+_catName(slug)+'</div>';
  });
  el.innerHTML=html;
}
function filterCat(slug){activeCat=(activeCat===slug)?null:slug;renderPills();}

function renderInfo(){
  if(!selectedOrb){document.getElementById('info-panel').classList.remove('open');return;}
  var o=selectedOrb;var s=o.site;
  document.getElementById('ip-title').textContent=o.title;
  document.getElementById('ip-host').textContent=o.hostname;
  document.getElementById('ip-rating').textContent=(o.rating||0).toFixed(1);
  document.getElementById('ip-pages').textContent=s.pages||1;
  var catsHtml='';
  (o.categories||[]).forEach(function(c){catsHtml+='<span class="ip-cat" style="background:'+catColor(c)+'">'+_catName(c)+'</span>';});
  document.getElementById('ip-cats-wrap').innerHTML=catsHtml;
  var kwHtml='';
  (o.keywords||[]).forEach(function(kw){kwHtml+='<span>'+_kwName(kw,s)+'</span>';});
  document.getElementById('ip-kw-wrap').innerHTML=kwHtml;
  var lh='<a class="ip-link-primary" href="'+s.url+'" target="_blank">Open Site</a>';
  lh+='<a class="ip-link-sec" href="/terminal?host='+encodeURIComponent(o.hostname)+'">Terminal</a>';
  lh+='<a class="ip-link-sec" href="/compare?pin='+encodeURIComponent(o.hostname)+'">Compare</a>';
  lh+='<a class="ip-link-sec" href="/results?q='+encodeURIComponent(o.hostname)+'">X-Ray</a>';
  document.getElementById('ip-links').innerHTML=lh;
  document.getElementById('info-panel').classList.add('open');
}
function closeInfo(){selectedOrb=null;document.getElementById('info-panel').classList.remove('open');}

function launchURL(){
  var inp=document.getElementById('launch-input');var url=inp.value.trim();
  if(!url)return;
  if(!/^https?:\/\//.test(url))url='https://'+url;
  inp.value='';
  try{var parsed=new URL(url);var host=parsed.hostname;}catch(e){return;}
  var exists=orbs.find(function(o){return o.hostname===host;});
  if(exists){selectedOrb=exists;renderInfo();return;}
  var bestCat='';var bestScore=0;
  var hostWords=host.replace(/\./g,' ').split(/[^a-z0-9]+/i).filter(function(w){return w.length>2;});
  Object.keys(_obCats).forEach(function(slug){
    var catData=_obCats[slug];var catKw=(catData.keywords||[]).map(function(k){return k.toLowerCase();});
    var score=0;
    hostWords.forEach(function(hw){if(slug.indexOf(hw)>=0)score+=3;catKw.forEach(function(ck){if(ck.indexOf(hw)>=0||hw.indexOf(ck)>=0)score+=1;});});
    if(score>bestScore){bestScore=score;bestCat=slug;}
  });
  if(!bestCat){var slugs=Object.keys(_obCats);if(slugs.length)bestCat=slugs[Math.floor(Math.random()*slugs.length)];}
  var col=bestCat?catColor(bestCat):'#888';var rgb=hexToRgb(col);
  var angle=Math.random()*Math.PI*2;var edgeDist=Math.max(W,H)*0.8/zoom;
  var newOrb={x:camX+Math.cos(angle)*edgeDist,y:camY+Math.sin(angle)*edgeDist,vx:-Math.cos(angle)*3,vy:-Math.sin(angle)*3,radius:22,color:col,rgb:rgb,hostname:host,title:host,rating:3,categories:bestCat?[bestCat]:[],keywords:hostWords,site:{hostname:host,title:host,url:url,pages:1,keywords:hostWords,categories:bestCat?[bestCat]:[],rating:3,keywords_ja:{},keywords_zh:{},keywords_fr:{},keywords_it:{},keywords_de:{}},dragging:false,trail:[],launched:true};
  orbs.push(newOrb);selectedOrb=newOrb;renderInfo();
}
function resetOrbits(){selectedOrb=null;closeInfo();initOrbs();}

function worldToScreen(wx,wy){return{x:(wx-camX)*zoom+W/2,y:(wy-camY)*zoom+H/2};}
function screenToWorld(sx,sy){return{x:(sx-W/2)/zoom+camX,y:(sy-H/2)/zoom+camY};}

var mouseDown=false;var panStart=null;var camStartX=0,camStartY=0;
canvas.addEventListener('mousedown',function(e){
  mouseDown=true;var w=screenToWorld(e.clientX,e.clientY);mouseWorld=w;
  var hit=null;var md=Infinity;
  orbs.forEach(function(o){var dx=o.x-w.x,dy=o.y-w.y;var dist=Math.sqrt(dx*dx+dy*dy);if(dist<o.radius/zoom+5&&dist<md){hit=o;md=dist;}});
  if(hit){dragOrb=hit;dragOrb.dragging=true;dragOffX=hit.x-w.x;dragOffY=hit.y-w.y;panStart=null;}
  else{panStart={x:e.clientX,y:e.clientY};camStartX=camX;camStartY=camY;}
});
canvas.addEventListener('mousemove',function(e){
  var w=screenToWorld(e.clientX,e.clientY);mouseWorld=w;
  if(dragOrb){dragOrb.x=w.x+dragOffX;dragOrb.y=w.y+dragOffY;dragOrb.vx=0;dragOrb.vy=0;}
  else if(mouseDown&&panStart){camX=camStartX-(e.clientX-panStart.x)/zoom;camY=camStartY-(e.clientY-panStart.y)/zoom;}
  hoverOrb=null;var hd=Infinity;
  orbs.forEach(function(o){var dx=o.x-w.x,dy=o.y-w.y;var dist=Math.sqrt(dx*dx+dy*dy);if(dist<o.radius/zoom+5&&dist<hd){hoverOrb=o;hd=dist;}});
  canvas.style.cursor=hoverOrb?'pointer':(mouseDown&&panStart?'grabbing':'default');
});
canvas.addEventListener('mouseup',function(e){
  if(dragOrb){dragOrb.dragging=false;dragOrb=null;}
  else if(!panStart||(Math.abs(e.clientX-panStart.x)<4&&Math.abs(e.clientY-panStart.y)<4)){
    var w=screenToWorld(e.clientX,e.clientY);var hit=null;var md=Infinity;
    orbs.forEach(function(o){var dx=o.x-w.x,dy=o.y-w.y;var dist=Math.sqrt(dx*dx+dy*dy);if(dist<o.radius/zoom+5&&dist<md){hit=o;md=dist;}});
    if(hit){selectedOrb=hit;renderInfo();}else{closeInfo();}
  }
  mouseDown=false;panStart=null;
});
canvas.addEventListener('wheel',function(e){e.preventDefault();var f=e.deltaY>0?0.92:1.08;zoom=Math.max(0.1,Math.min(5,zoom*f));/*zoom slider removed*/},{passive:false});

// Pixel art helpers
var PX=2;
var offCanvas=document.createElement('canvas');
var offCtx=offCanvas.getContext('2d');

function physicsStep(dt){
  dt=Math.min(dt,0.033)*speed;var N=orbs.length;
  for(var i=0;i<N;i++){
    var a=orbs[i];if(a.dragging)continue;var fx=0,fy=0;
    for(var ci=0;ci<a.categories.length;ci++){
      var cSlug=a.categories[ci];var cent=catCentroids[cSlug];if(!cent)continue;
      var cdx=cent.x-a.x,cdy=cent.y-a.y;var cDist=Math.sqrt(cdx*cdx+cdy*cdy)+1;
      var cForce=CENTROID_G/cDist;fx+=cdx/cDist*cForce;fy+=cdy/cDist*cForce;
    }
    for(var j=0;j<N;j++){
      if(i===j)continue;var b=orbs[j];
      var dx=b.x-a.x,dy=b.y-a.y;var dist=Math.sqrt(dx*dx+dy*dy)+0.1;var minD=a.radius+b.radius+8;
      if(dist<minD){var repF=REPULSION*(minD-dist)/dist;fx-=dx/dist*repF;fy-=dy/dist*repF;}
      var shared=0;
      for(var ci2=0;ci2<a.categories.length;ci2++){if(b.categories.indexOf(a.categories[ci2])>=0)shared++;}
      if(shared>0&&dist>minD){var gF=Math.min(G*shared/(dist*dist),50);fx+=dx/dist*gF;fy+=dy/dist*gF;}
    }
    fx+=(Math.random()-0.5)*PERTURB;fy+=(Math.random()-0.5)*PERTURB;
    a.vx+=fx*dt;a.vy+=fy*dt;
    a.vx*=Math.pow(DAMPING,dt*60);a.vy*=Math.pow(DAMPING,dt*60);
    var spd=Math.sqrt(a.vx*a.vx+a.vy*a.vy);
    if(spd>200){a.vx*=200/spd;a.vy*=200/spd;}
    a.x+=a.vx*dt*60;a.y+=a.vy*dt*60;
    if(spd>15){a.trail.push({x:a.x,y:a.y,age:0});if(a.trail.length>20)a.trail.shift();}
    for(var ti=a.trail.length-1;ti>=0;ti--){a.trail[ti].age+=dt;if(a.trail[ti].age>0.8)a.trail.splice(ti,1);}
  }
}



function pixelCircle(cx,cy,r,c,a){
  // Bresenham circle - blocky pixels
  if(r<1){offCtx.fillStyle=c;offCtx.globalAlpha=a;offCtx.fillRect(cx|0,cy|0,1,1);offCtx.globalAlpha=1;return;}
  offCtx.fillStyle=c;offCtx.globalAlpha=a;
  var x=r|0,y=0,d=1-x;
  while(x>=y){
    // Fill horizontal lines for filled circle
    offCtx.fillRect((cx-x)|0,(cy+y)|0,(x*2+1)|0,1);
    offCtx.fillRect((cx-x)|0,(cy-y)|0,(x*2+1)|0,1);
    offCtx.fillRect((cx-y)|0,(cy+x)|0,(y*2+1)|0,1);
    offCtx.fillRect((cx-y)|0,(cy-x)|0,(y*2+1)|0,1);
    y++;
    if(d<0){d+=2*y+1;}else{x--;d+=2*(y-x)+1;}
  }
  offCtx.globalAlpha=1;
}

function pixelRing(cx,cy,r,c,a){
  // Bresenham circle outline only
  if(r<1)return;
  offCtx.fillStyle=c;offCtx.globalAlpha=a;
  var x=r|0,y=0,d=1-x;
  while(x>=y){
    offCtx.fillRect((cx+x)|0,(cy+y)|0,1,1);offCtx.fillRect((cx-x)|0,(cy+y)|0,1,1);
    offCtx.fillRect((cx+x)|0,(cy-y)|0,1,1);offCtx.fillRect((cx-x)|0,(cy-y)|0,1,1);
    offCtx.fillRect((cx+y)|0,(cy+x)|0,1,1);offCtx.fillRect((cx-y)|0,(cy+x)|0,1,1);
    offCtx.fillRect((cx+y)|0,(cy-x)|0,1,1);offCtx.fillRect((cx-y)|0,(cy-x)|0,1,1);
    y++;
    if(d<0){d+=2*y+1;}else{x--;d+=2*(y-x)+1;}
  }
  offCtx.globalAlpha=1;
}

function pixelLine(x0,y0,x1,y1,c,a,dash){
  // Bresenham line with optional dash pattern
  offCtx.fillStyle=c;offCtx.globalAlpha=a;
  x0=x0|0;y0=y0|0;x1=x1|0;y1=y1|0;
  var dx=Math.abs(x1-x0),dy=Math.abs(y1-y0);
  var sx=x0<x1?1:-1,sy=y0<y1?1:-1;
  var err=dx-dy,step=0;
  while(true){
    if(!dash||((step>>2)&1)===0) offCtx.fillRect(x0,y0,1,1);
    if(x0===x1&&y0===y1)break;
    var e2=2*err;
    if(e2>-dy){err-=dy;x0+=sx;}
    if(e2<dx){err+=dx;y0+=sy;}
    step++;
  }
  offCtx.globalAlpha=1;
}

function render(time){
  var dt=(time-lastTime)/1000;lastTime=time;if(dt>0.1)dt=0.016;
  physicsStep(dt);

  var pw=Math.ceil(W/PX),ph=Math.ceil(H/PX);
  if(offCanvas.width!==pw||offCanvas.height!==ph){offCanvas.width=pw;offCanvas.height=ph;}
  offCtx.imageSmoothingEnabled=false;
  offCtx.clearRect(0,0,pw,ph);
  offCtx.fillStyle='#0a0a0f';offCtx.fillRect(0,0,pw,ph);

  for(var si=0;si<stars.length;si++){
    var st=stars[si];
    var sx=((st.x-camX*0.3)*zoom*0.4+W/2)/PX;var sy=((st.y-camY*0.3)*zoom*0.4+H/2)/PX;
    sx=((sx%pw)+pw)%pw;sy=((sy%ph)+ph)%ph;
    var sa=st.br*(0.6+0.4*Math.sin(time*st.ts+st.tp));
    if(sa>0.3) offCtx.fillStyle=sa>0.7?'#fff':'#888';
    else offCtx.fillStyle='#444';
    offCtx.fillRect(sx|0,sy|0,1,1);
  }

  var cSlugs=Object.keys(catCentroids);
  for(var ci=0;ci<cSlugs.length;ci++){
    var cs=cSlugs[ci];var cent=catCentroids[cs];
    var csp=worldToScreen(cent.x,cent.y);
    var cpx=csp.x/PX,cpy=csp.y/PX;
    if(cpx<-100||cpx>pw+100||cpy<-100||cpy>ph+100)continue;
    var cRgb=hexToRgb(catColor(cs));
    offCtx.font=Math.max(5,6*zoom)+'px "Press Start 2P"';
    offCtx.fillStyle='rgba('+cRgb.r+','+cRgb.g+','+cRgb.b+',0.2)';
    offCtx.textAlign='center';offCtx.fillText(_catName(cs).toUpperCase(),cpx,cpy);
  }

  if(selectedOrb){
    for(var ri=0;ri<orbs.length;ri++){
      var ro=orbs[ri];if(ro===selectedOrb)continue;
      var sh=0;for(var rci=0;rci<selectedOrb.categories.length;rci++){if(ro.categories.indexOf(selectedOrb.categories[rci])>=0)sh++;}
      if(sh>0){
        var s1=worldToScreen(selectedOrb.x,selectedOrb.y);var s2=worldToScreen(ro.x,ro.y);
        pixelLine(s1.x/PX,s1.y/PX,s2.x/PX,s2.y/PX,'#ff8c00',0.15+sh*0.1,true);
      }
    }
  }

  for(var oi=0;oi<orbs.length;oi++){
    var o=orbs[oi];var sp=worldToScreen(o.x,o.y);var r=(o.radius*zoom)/PX;
    var px=sp.x/PX,py=sp.y/PX;
    if(px<-r*3||px>pw+r*3||py<-r*3||py>ph+r*3)continue;
    var alpha=1;if(activeCat!==null){alpha=(o.categories.indexOf(activeCat)>=0)?1:0.08;}
    for(var ti=0;ti<o.trail.length;ti++){
      var tp=worldToScreen(o.trail[ti].x,o.trail[ti].y);
      var ta=(1-o.trail[ti].age/0.8)*0.4*alpha;
      var tr=Math.max(1,(r*0.3*(1-o.trail[ti].age/0.8))|0);
      pixelCircle(tp.x/PX,tp.y/PX,tr,'rgb('+o.rgb.r+','+o.rgb.g+','+o.rgb.b+')',ta);
    }
    pixelCircle(px,py,(r*1.8)|0,'rgb('+o.rgb.r+','+o.rgb.g+','+o.rgb.b+')',0.08*alpha);
    var bR=Math.min(255,o.rgb.r+60),bG=Math.min(255,o.rgb.g+60),bB=Math.min(255,o.rgb.b+60);
    var dR=(o.rgb.r*0.5)|0,dG=(o.rgb.g*0.5)|0,dB=(o.rgb.b*0.5)|0;
    pixelCircle(px,py,r|0,'rgb('+dR+','+dG+','+dB+')',0.9*alpha);
    pixelCircle(px,py,(r*0.85)|0,'rgb('+o.rgb.r+','+o.rgb.g+','+o.rgb.b+')',0.95*alpha);
    if(r>3) pixelCircle(px-r*0.2,py-r*0.2,(r*0.5)|0,'rgb('+bR+','+bG+','+bB+')',0.8*alpha);
    if(r>5){offCtx.fillStyle='#fff';offCtx.globalAlpha=0.7*alpha;offCtx.fillRect((px-r*0.3)|0,(py-r*0.3)|0,Math.max(1,(r*0.15)|0),Math.max(1,(r*0.15)|0));offCtx.globalAlpha=1;}
    if(o===selectedOrb) pixelRing(px,py,(r+2)|0,'#ff8c00',0.9);
    else if(o===hoverOrb) pixelRing(px,py,(r+2)|0,'#fff',0.4);
    if(r>4&&alpha>0.3){
      offCtx.font=Math.max(4,Math.min(6,r*0.3))+'px "Press Start 2P"';
      offCtx.fillStyle='rgba(255,255,255,'+(0.7*alpha)+')';
      offCtx.textAlign='center';offCtx.textBaseline='top';
      var lbl=o.hostname.length>16?o.hostname.substring(0,14)+'..':o.hostname;
      offCtx.fillText(lbl,px,py+r+3);
    }
    if(r>12&&alpha>0.3){
      offCtx.font=Math.max(5,r*0.35)+'px "Press Start 2P"';
      offCtx.fillStyle='rgba(255,255,255,'+(0.9*alpha)+')';
      offCtx.textAlign='center';offCtx.textBaseline='middle';
      offCtx.fillText(o.rating.toFixed(1),px,py);
    }
  }

  offCtx.fillStyle='rgba(0,0,0,0.06)';
  for(var sl=0;sl<ph;sl+=2) offCtx.fillRect(0,sl,pw,1);

  ctx.imageSmoothingEnabled=false;
  ctx.clearRect(0,0,W,H);
  ctx.drawImage(offCanvas,0,0,W,H);
  requestAnimationFrame(render);
}


loadData();
requestAnimationFrame(function(t){lastTime=t;requestAnimationFrame(render);});
</script>
</body>
</html>'''


# -- Search Page ----------------------------------------------

SEARCH_PAGE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>.condo - Search</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&family=Noto+Sans+Mono:wght@700;900&display=swap');
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:Inter,-apple-system,'Noto Sans',system-ui,sans-serif;background:#fff;color:#333;min-height:100vh}
''' + navbar_css() + '''

/* -- Search Bar (below navbar) -- */
.search-bar{background:#f8f8f8;border-bottom:1px solid #e0e0e0;padding:12px 20px;display:flex;align-items:center;justify-content:flex-start;gap:8px}
.search-bar input{width:480px;max-width:60vw;padding:8px 14px;font-size:15px;border:1px solid #dfe1e5;border-radius:22px;outline:none;font-family:inherit;transition:border-color .2s,box-shadow .2s}
.search-bar input:focus{border-color:#ff8c00;box-shadow:0 1px 6px rgba(255,140,0,0.25)}
.search-bar button{padding:8px 20px;font-size:13px;font-weight:600;background:linear-gradient(135deg,#fca5a5,#fdba74,#fcd34d,#86efac,#93c5fd,#c4b5fd,#f9a8d4,#fca5a5);color:#444;border:none;border-radius:22px;cursor:pointer;font-family:inherit;transition:transform .15s,box-shadow .15s;background-size:400% 400%;animation:paintFlow 8s ease infinite;box-shadow:0 2px 8px rgba(0,0,0,0.08)}
.search-bar button:hover{transform:translateY(-1px);box-shadow:0 4px 14px rgba(0,0,0,0.12)}
@keyframes paintFlow{0%{background-position:0% 50%}25%{background-position:50% 100%}50%{background-position:100% 50%}75%{background-position:50% 0%}100%{background-position:0% 50%}}

/* -- Layout: sidebar + main -- */
.search-layout{display:flex;min-height:calc(100vh - 110px)}
.sidebar{width:200px;min-width:200px;background:#f8f8f8;border-right:1px solid #ebebeb;padding:16px 14px;overflow-y:auto;flex-shrink:0}
.main-results{flex:1;padding:16px 24px 40px;min-width:0}

/* -- Sidebar sections -- */
.sb-section{margin-bottom:20px}
.sb-title{font-size:13px;font-weight:700;color:#555;text-transform:uppercase;letter-spacing:0.04em;margin-bottom:8px;padding-bottom:4px;border-bottom:1px solid #e0e0e0}
.sb-cat-list{list-style:none;padding:0;margin:0}
.sb-cat-item{display:flex;align-items:center;gap:6px;padding:4px 6px;border-radius:4px;cursor:pointer;font-size:13px;color:#333;transition:background .1s;user-select:none}
.sb-cat-item:hover{background:#eee}
.sb-cat-item.active{font-weight:700}
.sb-cat-dot{width:8px;height:8px;border-radius:50%;flex-shrink:0}
.sb-cat-dot.hollow{border:2px solid;background:transparent}
.sb-cat-dot.filled{border:none}
.sb-cat-count{margin-left:auto;font-size:11px;color:#999;font-weight:500}
.sb-cat-all{display:flex;align-items:center;gap:6px;padding:4px 6px;border-radius:4px;cursor:pointer;font-size:13px;color:#333;transition:background .1s;user-select:none;margin-bottom:2px}
.sb-cat-all:hover{background:#eee}
.sb-cat-all.active{font-weight:700;color:#000}
.sb-cat-all input[type=checkbox]{margin:0;accent-color:#4285f4}

/* Keywords in sidebar */
.sb-kw-list{display:flex;flex-wrap:wrap;gap:4px}
.sb-kw-tag{padding:3px 8px;border-radius:10px;font-size:11px;font-weight:500;cursor:pointer;transition:all .15s;border:1px solid transparent}
.sb-kw-tag:hover{opacity:0.8}
.sb-kw-tag.active{border-color:#333;font-weight:700}

/* -- Controls row -- */
.controls-row{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:12px;padding-bottom:8px;border-bottom:1px solid #ebebeb}
.result-count{font-size:13px;color:#70757a}
.sort-controls{display:flex;align-items:center;gap:6px}
.sort-controls label{font-size:12px;color:#70757a}
.sort-controls select{font-size:12px;padding:4px 8px;border:1px solid #dfe1e5;border-radius:4px;background:#fff;cursor:pointer;font-family:inherit;color:#333}

/* -- Active filter chips -- */
.active-filters{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px}
.af-chip{display:inline-flex;align-items:center;gap:4px;padding:3px 10px;border-radius:14px;font-size:11px;font-weight:600;background:#e8f0fe;color:#1a73e8;border:1px solid #d2e3fc;cursor:pointer;transition:all .15s}
.af-chip:hover{background:#d2e3fc}
.af-chip .af-x{font-weight:900;font-size:13px;line-height:1}

/* -- Result items (YaCy list style) -- */
.result-list{display:flex;flex-direction:column}
.result-item{padding:14px 0;border-bottom:1px solid #ebebeb;animation:fadeIn .25s ease}
.result-item:last-child{border-bottom:none}
@keyframes fadeIn{from{opacity:0;transform:translateY(4px)}to{opacity:1;transform:translateY(0)}}

.ri-title-row{display:flex;align-items:center;gap:8px}
.ri-title{font-size:18px;color:#1a0dab;text-decoration:none;font-weight:400;line-height:1.3;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ri-title:hover{text-decoration:underline}
.ri-title:visited{color:#681da8}
.ri-actions{display:flex;gap:4px;flex-shrink:0}
.ri-send{background:none;border:1px solid #ddd;color:#888;border-radius:10px;padding:2px 8px;cursor:pointer;font-size:10px;font-family:'Noto Sans Mono',monospace;font-weight:700;transition:all .2s;line-height:1.4}
.ri-send:hover{transform:scale(1.08)}
.ri-send-xray{color:#0891b2;border-color:#a5f3fc}.ri-send-xray:hover{background:#ecfeff;border-color:#0891b2}
.ri-send-wd{color:#ea580c;border-color:#fed7aa}.ri-send-wd:hover{background:#fff7ed;border-color:#ea580c}
.ri-send-cmp{color:#7c3aed;border-color:#ddd6fe}.ri-send-cmp:hover{background:#f5f3ff;border-color:#7c3aed}
.ri-ticker{display:inline-flex;align-items:center;gap:4px;padding:2px 9px;border:1px solid #fbbf24;background:#fffbeb;color:#b45309;border-radius:10px;font-size:10px;font-weight:800;font-family:'Noto Sans Mono',monospace;cursor:pointer;text-decoration:none;transition:all .15s;line-height:1.4}
.ri-ticker:hover{background:#fef3c7;border-color:#f59e0b;transform:scale(1.05);text-decoration:none}
.ri-ticker::before{content:"$";font-weight:900;opacity:0.7}
.ri-send-cmp.selected{background:#7c3aed;color:#fff;border-color:#7c3aed}
.ri-send-tm{color:#ff8c00;border-color:#ffd9b3}.ri-send-tm:hover{background:#fff7ed;border-color:#ff8c00}
.ri-send.sent{opacity:0.4;pointer-events:none}
.s-pag-btn{padding:5px 10px;border:1px solid #ddd;background:#fff;color:#444;border-radius:6px;font-size:12px;font-weight:600;font-family:'Noto Sans Mono',monospace;transition:all .12s;min-width:30px}
.s-pag-btn:not([disabled]):hover{border-color:#7c3aed;color:#7c3aed;background:#f5f3ff}

/* Compare floating bar */
.cmp-float{position:fixed;bottom:-60px;left:50%;transform:translateX(-50%);z-index:500;background:rgba(255,255,255,0.95);backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);border:1px solid #ddd6fe;border-radius:16px;padding:10px 20px;display:flex;align-items:center;gap:12px;box-shadow:0 8px 32px rgba(124,58,237,0.15);transition:bottom .3s cubic-bezier(.22,1,.36,1);font-family:Inter,sans-serif}
.cmp-float.visible{bottom:24px}
.cmp-float-count{font-size:13px;font-weight:700;color:#7c3aed}
.cmp-float-sites{font-size:11px;color:#888;max-width:300px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cmp-float-btn{background:#7c3aed;color:#fff;border:none;border-radius:10px;padding:8px 20px;font-size:12px;font-weight:700;cursor:pointer;transition:transform .15s,box-shadow .15s;font-family:Inter,sans-serif}
.cmp-float-btn:hover{transform:translateY(-2px);box-shadow:0 4px 16px rgba(124,58,237,0.3)}
.cmp-float-clear{background:none;border:none;color:#aaa;cursor:pointer;font-size:16px;padding:2px 6px;transition:color .15s}
.cmp-float-clear:hover{color:#ef4444}

.ri-url{font-size:14px;color:#006621;margin-top:2px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ri-snippet{font-size:14px;color:#545454;margin-top:4px;line-height:1.5;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}

.ri-meta{display:flex;align-items:center;flex-wrap:wrap;gap:6px;margin-top:6px;font-size:12px;color:#70757a}
.ri-meta-sep{color:#ccc}
.ri-cat-dots{display:inline-flex;gap:3px;align-items:center}
.ri-cat-dot{width:10px;height:10px;border-radius:50%;display:inline-block;cursor:pointer;position:relative}
.ri-cat-dot:hover::after{content:attr(data-label);position:absolute;bottom:14px;left:50%;transform:translateX(-50%);background:#333;color:#fff;font-size:10px;padding:2px 6px;border-radius:4px;white-space:nowrap;z-index:10}
.ri-score{font-weight:600}
.ri-kw-list{display:inline-flex;gap:3px;flex-wrap:wrap}
.ri-kw{font-size:11px;color:#5f6368;background:#f1f3f4;padding:1px 6px;border-radius:8px}
.ri-actions{display:inline-flex;gap:4px;align-items:center}
.ri-action-link{font-size:12px;color:#1a73e8;text-decoration:none;cursor:pointer}
.ri-action-link:hover{text-decoration:underline}

/* -- Empty State -- */
.empty-state{text-align:center;padding:60px 20px;color:#70757a}
.empty-state svg{width:48px;height:48px;color:#dadce0;margin-bottom:12px}
.empty-state p{font-size:14px;max-width:400px;margin:0 auto}

/* -- Responsive -- */
@media(max-width:768px){
  .sidebar{display:none}
  .search-layout{flex-direction:column}
  .main-results{padding:12px 16px}
  .search-bar input{width:100%;max-width:100%}
  .ri-title{font-size:16px}
}
</style>
</head>
<body>
''' + navbar_html('search', 'search-lang-sel', 'searchSetLang(this.value)') + '''
<div class="search-bar">
  <input type="text" id="s-input" placeholder="Search sites, keywords, hostnames..." autofocus>
  <button onclick="applyFilters()" data-i18n="search_again">Search</button>
</div>
<div class="search-layout">
  <div class="sidebar" id="s-sidebar">
    <div class="sb-section">
      <div class="sb-title" data-i18n="search_categories">Categories</div>
      <ul class="sb-cat-list" id="s-cats"></ul>
    </div>
    <div class="sb-section">
      <div class="sb-title" data-i18n="search_keywords">Keywords</div>
      <div class="sb-kw-list" id="kw-cloud"></div>
    </div>
  </div>
  <div class="main-results">
    <div class="active-filters" id="s-filters"></div>
    <div class="controls-row">
      <div class="result-count" id="s-count"></div>
      <div class="sort-controls">
        <label data-i18n="search_sort">Sort:</label>
        <select id="s-sort" onchange="applyFilters()">
          <option value="relevance">Relevance</option>
          <option value="rating">Rating</option>
          <option value="name">Name</option>
          <option value="keywords">Keywords</option>
        </select>
      </div>
    </div>
    <div class="result-list" id="s-grid"></div>
  </div>
</div>

<script>
var _sDir=[];
var _sCats={};
var _sLang='en';
var _sSelectedCats=[];
var _sSelectedKws=[];
var _sQuery='';
var _sPinned=JSON.parse(localStorage.getItem('condo-pinned')||'[]');
var _sLocales=null;
var _catPalette=['#6366f1','#8b5cf6','#d946ef','#ec4899','#f43f5e','#ef4444','#f97316','#f59e0b','#eab308','#84cc16','#22c55e','#14b8a6','#06b6d4','#3b82f6','#2563eb','#7c3aed'];
var _catColorMap={};
var _debounceTimer=null;

function _sc(v){document.cookie='condo-lang='+v+';path=/;max-age=31536000';localStorage.setItem('condo-lang',v)}
function searchSetLang(v){_sLang=v;_sc(v);renderAll();if(window._navTranslate)setTimeout(window._navTranslate,50)}

function _getLang(){
  var c=document.cookie.match(/(?:^|; )condo-lang=([^;]*)/);
  return c?c[1]:(localStorage.getItem('condo-lang')||'en');
}

function catColor(slug){
  if(_catColorMap[slug])return _catColorMap[slug];
  var keys=Object.keys(_catColorMap);
  _catColorMap[slug]=_catPalette[keys.length%_catPalette.length];
  return _catColorMap[slug];
}

function _catName(slug){
  if(!slug)return '';
  var cat=_sCats[slug];
  if(cat){var s=cat['slug_'+_sLang];if(s)return s}
  return slug.replace(/_/g,' ').replace(/-/g,' ');
}

function _kwName(kw,site){
  if(_sLang==='en')return kw;
  var key='keywords_'+_sLang;
  if(site&&site[key]&&site[key][kw])return site[key][kw];
  var cat=_sCats;
  for(var cs in cat){
    if(cat[cs][key]&&cat[cs][key][kw])return cat[cs][key][kw];
  }
  return kw;
}

function esc(s){if(!s)return '';var d=document.createElement('div');d.textContent=s;return d.innerHTML}

function ratingColor(r){
  if(r>=8)return '#16a34a';
  if(r>=6)return '#2563eb';
  if(r>=4)return '#f59e0b';
  if(r>=2)return '#f97316';
  return '#999';
}

/* -- Data loading -- */
(async function(){
  _sLang=_getLang();
  var sel=document.getElementById('search-lang-sel');
  if(sel)sel.value=_sLang;

  var [dirResp,catResp,locResp]=await Promise.all([
    fetch('/api/directory'),
    fetch('/api/categories'),
    fetch('/api/locales')
  ]);
  try{var dj=await dirResp.json();_sDir=dj.directory||dj||[]}catch(e){_sDir=[]}
  try{_sCats=await catResp.json()}catch(e){}
  try{_sLocales=await locResp.json()}catch(e){}

  // Assign colors deterministically
  Object.keys(_sCats).forEach(function(s){catColor(s)});

  // Check URL params for initial filters
  var up=new URLSearchParams(window.location.search);
  var qp=up.get('q');if(qp){document.getElementById('s-input').value=qp;_sQuery=qp}
  var cp=up.get('category');if(cp)_sSelectedCats=cp.split(',').filter(Boolean);

  renderAll();
})();

/* -- Input debounce -- */
document.getElementById('s-input').addEventListener('input',function(){
  var v=this.value;
  clearTimeout(_debounceTimer);
  _debounceTimer=setTimeout(function(){_sQuery=v;applyFilters()},300);
});
document.getElementById('s-input').addEventListener('keydown',function(e){
  if(e.key==='Enter'){e.preventDefault();_sQuery=this.value;applyFilters()}
});

/* -- Category click -- */
function toggleCat(slug){
  var idx=_sSelectedCats.indexOf(slug);
  if(idx>=0)_sSelectedCats.splice(idx,1);
  else _sSelectedCats.push(slug);
  applyFilters();
}
function clearCats(){_sSelectedCats=[];applyFilters()}

/* -- Keyword click -- */
function toggleKw(kw){
  var idx=_sSelectedKws.indexOf(kw);
  if(idx>=0)_sSelectedKws.splice(idx,1);
  else _sSelectedKws.push(kw);
  applyFilters();
}

/* -- Pin toggle -- */
function togglePin(host){
  var idx=_sPinned.indexOf(host);
  if(idx>=0)_sPinned.splice(idx,1);
  else _sPinned.push(host);
  localStorage.setItem('condo-pinned',JSON.stringify(_sPinned));
  renderResults(_lastFiltered);
}

/* -- Remove filter chip -- */
function removeCatFilter(slug){
  var idx=_sSelectedCats.indexOf(slug);
  if(idx>=0)_sSelectedCats.splice(idx,1);
  applyFilters();
}
function removeKwFilter(kw){
  var idx=_sSelectedKws.indexOf(kw);
  if(idx>=0)_sSelectedKws.splice(idx,1);
  applyFilters();
}

/* -- Filtering & Sorting -- */
var _lastFiltered=[];

function applyFilters(){
  var results=_sDir.slice();
  var q=_sQuery.toLowerCase().trim();

  // Text search
  if(q){
    var terms=q.split(/\s+/);
    results=results.filter(function(d){
      return terms.every(function(term){
        if(d.title&&d.title.toLowerCase().indexOf(term)>=0)return true;
        if(d.hostname&&d.hostname.toLowerCase().indexOf(term)>=0)return true;
        if(d.keywords&&d.keywords.some(function(k){return k.toLowerCase().indexOf(term)>=0}))return true;
        // Check translated keywords
        for(var lang of ['ja','zh','fr','it','de','ko','es']){
          var tk=d['keywords_'+lang];
          if(tk){
            for(var k in tk){
              if(tk[k]&&tk[k].toLowerCase().indexOf(term)>=0)return true;
            }
          }
        }
        return false;
      });
    });
  }

  // Category filter (AND)
  if(_sSelectedCats.length){
    results=results.filter(function(d){
      return _sSelectedCats.every(function(c){return d.categories&&d.categories.indexOf(c)>=0});
    });
  }

  // Keyword filter (AND)
  if(_sSelectedKws.length){
    results=results.filter(function(d){
      return _sSelectedKws.every(function(kw){return d.keywords&&d.keywords.indexOf(kw)>=0});
    });
  }

  // Sort
  var sortBy=document.getElementById('s-sort').value;
  if(sortBy==='rating'){
    results.sort(function(a,b){return (b.rating||0)-(a.rating||0)});
  }else if(sortBy==='name'){
    results.sort(function(a,b){return (a.title||a.hostname||'').localeCompare(b.title||b.hostname||'')});
  }else if(sortBy==='keywords'){
    results.sort(function(a,b){return (b.keywords||[]).length-(a.keywords||[]).length});
  }else{
    // Relevance: rating + query match bonus
    results.sort(function(a,b){
      var sa=(a.query_score||0)+(a.rating||0);
      var sb=(b.query_score||0)+(b.rating||0);
      return sb-sa;
    });
  }

  _lastFiltered=results;
  _sPage=1;  // reset to first page on every filter change
  renderCats(results);
  renderFilters();
  renderResults(results);
}

/* -- Render All -- */
function renderAll(){
  renderKwCloud();
  applyFilters();
  translateUI();
}

/* -- Render Category Sidebar -- */
function renderCats(filtered){
  var el=document.getElementById('s-cats');
  // Count sites per category across ALL data
  var counts={};
  _sDir.forEach(function(d){
    (d.categories||[]).forEach(function(c){counts[c]=(counts[c]||0)+1});
  });

  var allSlugs=Object.keys(_sCats);
  _sDir.forEach(function(d){
    (d.categories||[]).forEach(function(c){if(allSlugs.indexOf(c)<0)allSlugs.push(c)});
  });
  allSlugs.sort(function(a,b){return (counts[b]||0)-(counts[a]||0)});

  var html='<li class="sb-cat-all'+(_sSelectedCats.length===0?' active':'')+'" onclick="clearCats()">';
  html+='<input type="checkbox"'+(_sSelectedCats.length===0?' checked':'')+' readonly> ';
  html+='<span>All</span>';
  html+='<span class="sb-cat-count">'+_sDir.length+'</span></li>';

  allSlugs.forEach(function(slug){
    var cnt=counts[slug]||0;
    if(cnt===0)return;
    var col=catColor(slug);
    var sel=_sSelectedCats.indexOf(slug)>=0;
    var dotCls=sel?'sb-cat-dot filled':'sb-cat-dot hollow';
    html+='<li class="sb-cat-item'+(sel?' active':'')+'" onclick="toggleCat(&apos;'+slug+'&apos;)">';
    html+='<span class="'+dotCls+'" style="'+(sel?'background:'+col:'border-color:'+col)+'"></span>';
    html+=esc(_catName(slug));
    html+='<span class="sb-cat-count">'+cnt+'</span></li>';
  });
  el.innerHTML=html;
}

/* -- Render Keyword Cloud (sidebar) -- */
function renderKwCloud(){
  var freq={};
  _sDir.forEach(function(d){
    (d.keywords||[]).forEach(function(k){freq[k]=(freq[k]||0)+1});
  });
  var sorted=Object.keys(freq).sort(function(a,b){return freq[b]-freq[a]}).slice(0,30);
  var el=document.getElementById('kw-cloud');
  var html='';
  sorted.forEach(function(kw){
    var active=_sSelectedKws.indexOf(kw)>=0?' active':'';
    var col=_catPalette[Math.abs(kw.split('').reduce(function(a,c){return a+c.charCodeAt(0)},0))%_catPalette.length];
    html+='<span class="sb-kw-tag'+active+'" style="background:'+col+'18;color:'+col+'" onclick="toggleKw(&apos;'+esc(kw)+'&apos;)">'+esc(_kwName(kw,null))+'</span>';
  });
  el.innerHTML=html;
}

/* -- Render Active Filter Chips -- */
function renderFilters(){
  var el=document.getElementById('s-filters');
  var html='';
  _sSelectedCats.forEach(function(c){
    html+='<span class="af-chip" onclick="removeCatFilter(&apos;'+c+'&apos;)"><span class="af-x">&times;</span> '+esc(_catName(c))+'</span>';
  });
  _sSelectedKws.forEach(function(kw){
    html+='<span class="af-chip" onclick="removeKwFilter(&apos;'+esc(kw)+'&apos;)"><span class="af-x">&times;</span> '+esc(_kwName(kw,null))+'</span>';
  });
  el.innerHTML=html;
}

/* -- Render Results List (YaCy style) -- */
var _sPageSize=20;
var _sPage=1;
function renderResults(results){
  var grid=document.getElementById('s-grid');
  var countEl=document.getElementById('s-count');

  var t=_sLocales&&_sLocales[_sLang]||{};
  var sfound=t['search_found']||'sites found';

  if(!results.length){
    countEl.textContent='0 '+sfound;
    grid.innerHTML='<div class="empty-state">'+
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/><line x1="8" y1="8" x2="14" y2="14"/><line x1="14" y1="8" x2="8" y2="14"/></svg>'+
      '<p>'+(t['search_empty']||'No sites match. Try different keywords or add sites via the admin panel.')+'</p></div>';
    return;
  }

  // Clamp page to valid range whenever results change
  var totalPages=Math.max(1, Math.ceil(results.length/_sPageSize));
  if(_sPage>totalPages) _sPage=1;
  var startIdx=(_sPage-1)*_sPageSize;
  var endIdx=Math.min(startIdx+_sPageSize, results.length);
  var pageSlice=results.slice(startIdx, endIdx);

  countEl.textContent=(startIdx+1)+'-'+endIdx+' of '+results.length+' '+sfound;

  var html='';
  pageSlice.forEach(function(d){
    var isPinned=_sPinned.indexOf(d.hostname)>=0;

    // Category colored dots
    var catDots='';
    (d.categories||[]).forEach(function(c){
      var col=catColor(c);
      catDots+='<span class="ri-cat-dot" style="background:'+col+'" data-label="'+esc(_catName(c))+'" onclick="event.preventDefault();event.stopPropagation();toggleCat(&apos;'+c+'&apos;)"></span>';
    });

    // Top category + score for metadata line
    var topCat='';
    var scores=d.cat_scores||{};
    var topScore=0;
    var topSlug='';
    for(var cs in scores){
      if(scores[cs]>topScore){topScore=scores[cs];topSlug=cs}
    }
    if(topSlug){
      topCat='<span class="ri-score" style="color:'+catColor(topSlug)+'">'+esc(_catName(topSlug))+' '+topScore.toFixed(1)+'</span>';
    }

    // Keywords (up to 5)
    var kwHtml='';
    var kwList=(d.keywords||[]).slice(0,5);
    if(kwList.length){
      kwHtml='<span class="ri-kw-list">';
      kwList.forEach(function(k){
        kwHtml+='<span class="ri-kw">'+esc(_kwName(k,d))+'</span>';
      });
      kwHtml+='</span>';
    }

    // Rating badge color
    var rc=ratingColor(d.rating||0);

    // Build snippet from keywords if no description
    var snippet=d.description||d.snippet||'';
    if(!snippet&&d.keywords&&d.keywords.length){
      snippet=d.keywords.slice(0,8).join(', ');
    }

    html+='<div class="result-item">';

    // Title row
    html+='<div class="ri-title-row">';
    html+='<a class="ri-title" href="'+esc(d.url)+'" target="_blank" rel="noopener">'+esc(d.title||d.hostname)+'</a>';
    if(d.ticker){
      html+='<a class="ri-ticker" href="/terminal?symbol='+encodeURIComponent(d.ticker)+'" onclick="event.stopPropagation()" title="Open in Terminal">'+esc(d.ticker)+'</a>';
    }
    html+='<span class="ri-actions">';
    html+='<button class="ri-send ri-send-cmp" onclick="event.stopPropagation();_toggleCompare(this,&apos;'+esc(d.url)+'&apos;,&apos;'+esc(d.title||d.hostname)+'&apos;)" title="Select for Compare">.compare</button>';
    if(d.ticker){
      html+='<button class="ri-send ri-send-tm" onclick="event.stopPropagation();window._navSendTo(&apos;terminal&apos;,&apos;'+esc(d.ticker)+'&apos;,&apos;'+esc(d.title||d.hostname)+'&apos;);this.classList.add(&apos;sent&apos;);this.textContent=&apos;sent&apos;" title="Send '+esc(d.ticker)+' to Terminal">.terminal</button>';
    }
    html+='<button class="ri-send ri-send-xray" onclick="event.stopPropagation();window._navSendTo(&apos;xray&apos;,&apos;'+esc(d.url)+'&apos;,&apos;'+esc(d.title||d.hostname)+'&apos;);this.classList.add(&apos;sent&apos;);this.textContent=&apos;sent&apos;" title="Send to X-Ray">.xray</button>';
    html+='<button class="ri-send ri-send-wd" onclick="event.stopPropagation();window._navSendTo(&apos;watchdog&apos;,&apos;'+esc(d.url)+'&apos;,&apos;'+esc(d.title||d.hostname)+'&apos;);this.classList.add(&apos;sent&apos;);this.textContent=&apos;sent&apos;" title="Send to Watchdog">.watchdog</button>';
    html+='</span>';
    html+='</div>';

    // URL line
    html+='<div class="ri-url">'+esc(d.url)+'</div>';

    // Snippet
    if(snippet){
      html+='<div class="ri-snippet">'+esc(snippet)+'</div>';
    }

    // Metadata line
    html+='<div class="ri-meta">';
    if(catDots){
      html+='<span class="ri-cat-dots">'+catDots+'</span>';
      html+='<span class="ri-meta-sep">|</span>';
    }
    if(topCat){
      html+=topCat;
      html+='<span class="ri-meta-sep">|</span>';
    }
    html+='<span style="color:'+rc+';font-weight:700">'+((d.rating||0).toFixed(1))+'</span>';
    if(kwHtml){
      html+='<span class="ri-meta-sep">|</span>';
      html+=kwHtml;
    }
    html+='<span class="ri-meta-sep">|</span>';
    html+='<span class="ri-actions">';
    html+='<a class="ri-action-link" href="/xray?url='+encodeURIComponent(d.url)+'">'+(t['search_xray']||'X-Ray')+'</a>';
    html+='</span>';
    html+='</div>';

    html+='</div>';
  });

  // Pagination controls
  if(totalPages>1){
    var pagHtml='<div class="s-pagination" style="display:flex;align-items:center;justify-content:center;gap:8px;padding:18px 0;font-family:Inter,sans-serif;">';
    var prevDisabled=(_sPage<=1)?'disabled style="opacity:0.4;cursor:not-allowed;"':'style="cursor:pointer;"';
    var nextDisabled=(_sPage>=totalPages)?'disabled style="opacity:0.4;cursor:not-allowed;"':'style="cursor:pointer;"';
    pagHtml+='<button onclick="_sGotoPage(1)" '+prevDisabled+' class="s-pag-btn">&laquo;</button>';
    pagHtml+='<button onclick="_sGotoPage(_sPage-1)" '+prevDisabled+' class="s-pag-btn">&lsaquo; prev</button>';
    // Show page numbers around current
    var startP=Math.max(1, _sPage-3);
    var endP=Math.min(totalPages, _sPage+3);
    if(startP>1) pagHtml+='<span style="color:#888;">...</span>';
    for(var p=startP; p<=endP; p++){
      var active=(p===_sPage)?'background:#7c3aed;color:#fff;border-color:#7c3aed;':'';
      pagHtml+='<button onclick="_sGotoPage('+p+')" class="s-pag-btn" style="cursor:pointer;'+active+'">'+p+'</button>';
    }
    if(endP<totalPages) pagHtml+='<span style="color:#888;">...</span>';
    pagHtml+='<button onclick="_sGotoPage(_sPage+1)" '+nextDisabled+' class="s-pag-btn">next &rsaquo;</button>';
    pagHtml+='<button onclick="_sGotoPage('+totalPages+')" '+nextDisabled+' class="s-pag-btn">&raquo;</button>';
    pagHtml+='<span style="margin-left:14px;color:#888;font-size:11px;">page '+_sPage+' / '+totalPages+'</span>';
    pagHtml+='</div>';
    html+=pagHtml;
  }

  grid.innerHTML=html;
}

function _sGotoPage(p){
  var total=Math.max(1, Math.ceil((_lastFiltered||[]).length/_sPageSize));
  if(p<1)p=1;
  if(p>total)p=total;
  _sPage=p;
  renderResults(_lastFiltered);
  // Scroll back to top of results area
  var grid=document.getElementById('s-grid');
  if(grid) grid.scrollIntoView({behavior:'smooth', block:'start'});
}

/* -- i18n -- */
function translateUI(){
  if(!_sLocales)return;
  var t=_sLocales[_sLang]||{};
  document.querySelectorAll('[data-i18n]').forEach(function(el){
    var k=el.getAttribute('data-i18n');
    if(t[k])el.textContent=t[k];
  });
}

/* -- Compare multi-select -- */
var _cmpSelected=[];
function _toggleCompare(btn,url,title){
  var idx=-1;
  for(var i=0;i<_cmpSelected.length;i++){if(_cmpSelected[i].url===url){idx=i;break;}}
  if(idx>=0){
    _cmpSelected.splice(idx,1);
    btn.classList.remove("selected");
    btn.textContent=".compare";
  }else{
    _cmpSelected.push({url:url,title:title});
    btn.classList.add("selected");
    btn.textContent="\\u2713";
  }
  _updateCmpFloat();
}
function _updateCmpFloat(){
  var bar=document.getElementById("cmp-float");
  if(!bar){
    bar=document.createElement("div");
    bar.id="cmp-float";bar.className="cmp-float";
    bar.innerHTML='<span class="cmp-float-count" id="cmp-count">0 selected</span>'+
      '<span class="cmp-float-sites" id="cmp-sites"></span>'+
      '<button class="cmp-float-btn" id="cmp-go" onclick="_goCompare()">Compare</button>'+
      '<button class="cmp-float-clear" onclick="_clearCompare()" title="Clear">&times;</button>';
    document.body.appendChild(bar);
  }
  var n=_cmpSelected.length;
  document.getElementById("cmp-count").textContent=n+" selected";
  document.getElementById("cmp-sites").textContent=_cmpSelected.map(function(s){return s.title}).join(" vs ");
  document.getElementById("cmp-go").disabled=n<2;
  document.getElementById("cmp-go").style.opacity=n<2?"0.4":"1";
  if(n>0){bar.classList.add("visible")}else{bar.classList.remove("visible")}
}
function _goCompare(){
  if(_cmpSelected.length<2)return;
  var urls=_cmpSelected.map(function(s){return s.url});
  window.location.href="/compare?sites="+encodeURIComponent(urls.join(","));
}
function _clearCompare(){
  _cmpSelected=[];
  document.querySelectorAll(".ri-send-cmp.selected").forEach(function(b){b.classList.remove("selected");b.textContent=".compare"});
  _updateCmpFloat();
}
</script>
</body>
</html>'''


# -- Topology Page ----------------------------------------------

TOPOLOGY_PAGE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>.condo topology -- hyperbolic view</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Noto+Sans+Mono:wght@700;900&display=swap');
*{margin:0;padding:0;box-sizing:border-box}
html,body{width:100%;height:100%;overflow:hidden;font-family:Inter,sans-serif;background:#fafafa;color:#171717}
''' + navbar_css() + '''
.condo-nav{position:fixed;z-index:200}

canvas#topo-canvas{display:block;position:fixed;top:0;left:0;width:100vw;height:100vh;z-index:0}

.topo-stats{position:fixed;top:56px;right:16px;z-index:100;background:rgba(255,255,255,0.85);border:1px solid #e5e7eb;border-radius:14px;padding:14px 18px;min-width:220px;backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);box-shadow:0 4px 20px rgba(0,0,0,0.06)}
.topo-stats h3{font-size:11px;color:#888;text-transform:uppercase;letter-spacing:0.08em;margin-bottom:10px;font-weight:700}
.topo-stat-row{display:flex;justify-content:space-between;align-items:center;margin-bottom:6px}
.topo-stat-label{font-size:11px;color:#888}
.topo-stat-val{font-size:13px;font-weight:700;color:#171717;font-family:"Noto Sans Mono",monospace}
.topo-filter{margin-top:12px;padding-top:10px;border-top:1px solid #e5e7eb}
.topo-filter label{font-size:10px;color:#888;display:block;margin-bottom:4px;font-weight:600;text-transform:uppercase;letter-spacing:0.06em}
.topo-filter input[type=range]{width:100%;accent-color:#2563eb;cursor:pointer;margin:4px 0 2px}
.topo-filter-val{font-size:10px;color:#2563eb;font-family:"Noto Sans Mono",monospace;text-align:right}
.topo-tld-filters{display:flex;flex-wrap:wrap;gap:4px;margin-top:8px}
.topo-tld-chk{display:flex;align-items:center;gap:3px;font-size:10px;color:#666;cursor:pointer;user-select:none}
.topo-tld-chk input{accent-color:#2563eb;cursor:pointer;margin:0}
.topo-tld-dot{width:8px;height:8px;border-radius:50%;flex-shrink:0}
.topo-refresh{margin-top:10px;width:100%;padding:6px 0;background:#f3f4f6;border:1px solid #e5e7eb;color:#555;border-radius:8px;font-size:11px;font-weight:600;cursor:pointer;transition:all .15s;font-family:Inter,sans-serif}
.topo-refresh:hover{background:#e5e7eb;color:#171717;border-color:#aaa}

.topo-info{position:fixed;bottom:16px;left:16px;z-index:100;background:rgba(255,255,255,0.92);border:1px solid #e5e7eb;border-radius:14px;padding:16px 20px;min-width:280px;max-width:360px;backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);box-shadow:0 4px 20px rgba(0,0,0,0.06);display:none;animation:topoInfoIn .2s ease}
@keyframes topoInfoIn{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:translateY(0)}}
.topo-info h4{font-size:14px;font-weight:700;color:#171717;margin-bottom:2px;word-break:break-all}
.topo-info-tld{font-size:10px;font-weight:600;padding:2px 8px;border-radius:10px;display:inline-block;margin-bottom:8px}
.topo-info-stat{font-size:11px;color:#888;margin-bottom:4px}
.topo-info-stat b{color:#171717}
.topo-info-section{margin-top:10px;padding-top:8px;border-top:1px solid #e5e7eb}
.topo-info-section h5{font-size:10px;color:#888;text-transform:uppercase;letter-spacing:0.06em;margin-bottom:6px;font-weight:700}
.topo-info-kw{display:flex;flex-wrap:wrap;gap:3px}
.topo-info-kw span{padding:2px 8px;border-radius:8px;font-size:10px;background:#f3f4f6;color:#555;font-weight:500}
.topo-info-connections{max-height:120px;overflow-y:auto;scrollbar-width:thin;scrollbar-color:#ccc transparent}
.topo-info-conn{font-size:11px;color:#2563eb;cursor:pointer;padding:2px 0;transition:color .1s}
.topo-info-conn:hover{color:#1d4ed8}
.topo-info-links{display:flex;gap:6px;margin-top:10px}
.topo-info-links a{padding:4px 12px;border-radius:8px;font-size:10px;font-weight:600;text-decoration:none;transition:all .15s;border:1px solid #e5e7eb;color:#555}
.topo-info-links a:hover{color:#171717;border-color:#2563eb}
.topo-info-close{position:absolute;top:8px;right:12px;background:none;border:none;color:#aaa;font-size:16px;cursor:pointer;padding:4px}
.topo-info-close:hover{color:#171717}

.topo-loading{position:fixed;top:50%;left:50%;transform:translate(-50%,-50%);z-index:300;text-align:center;color:#888}
.topo-loading-spinner{width:40px;height:40px;border:3px solid #e5e7eb;border-top-color:#2563eb;border-radius:50%;animation:topoSpin 1s linear infinite;margin:0 auto 12px}
@keyframes topoSpin{to{transform:rotate(360deg)}}

.topo-hint{position:fixed;bottom:16px;right:16px;z-index:100;background:rgba(255,255,255,0.85);border:1px solid #e5e7eb;border-radius:8px;padding:8px 14px;font-size:10px;color:#888;line-height:1.6;pointer-events:none;box-shadow:0 2px 8px rgba(0,0,0,0.04)}
</style>
</head>
<body>
''' + navbar_html('topology', 'topo-lang', 'changeLang(this.value)') + '''

<canvas id="topo-canvas"></canvas>

<div class="topo-loading" id="topo-loading">
  <div class="topo-loading-spinner"></div>
  <div style="font-size:13px;font-weight:600;">Loading network topology...</div>
  <div style="font-size:11px;margin-top:4px;color:#aaa;">Querying YaCy Solr index</div>
</div>

<div class="topo-stats" id="topo-stats" style="display:none;">
  <h3>Hyperbolic Topology</h3>
  <div class="topo-stat-row"><span class="topo-stat-label">Hosts</span><span class="topo-stat-val" id="ts-hosts">0</span></div>
  <div class="topo-stat-row"><span class="topo-stat-label">Connections</span><span class="topo-stat-val" id="ts-edges">0</span></div>
  <div class="topo-stat-row"><span class="topo-stat-label">Documents</span><span class="topo-stat-val" id="ts-docs">0</span></div>
  <div class="topo-stat-row"><span class="topo-stat-label">Focused</span><span class="topo-stat-val" id="ts-focus">--</span></div>
  <div class="topo-filter">
    <label>Min documents</label>
    <input type="range" id="tf-min-docs" min="1" max="100" value="1" oninput="updateFilter()">
    <div class="topo-filter-val" id="tf-min-docs-val">1</div>
  </div>
  <div class="topo-filter" style="border-top:none;padding-top:0;">
    <label>TLD Filter</label>
    <div class="topo-tld-filters" id="tf-tld-filters"></div>
  </div>
  <button class="topo-refresh" onclick="refreshTopology()">Refresh Data</button>
</div>

<div class="topo-info" id="topo-info">
  <button class="topo-info-close" onclick="closeInfo()">&times;</button>
  <h4 id="ti-host">-</h4>
  <span class="topo-info-tld" id="ti-tld">-</span>
  <div class="topo-info-stat">Documents: <b id="ti-docs">0</b></div>
  <div class="topo-info-section">
    <h5>Keywords</h5>
    <div class="topo-info-kw" id="ti-keywords"></div>
  </div>
  <div class="topo-info-section">
    <h5>Connected Hosts</h5>
    <div class="topo-info-connections" id="ti-connections"></div>
  </div>
  <div class="topo-info-links" id="ti-links"></div>
</div>

<div class="topo-hint" id="topo-hint">
  Click node: recenter view &bull; Scroll: zoom &bull; Drag: rotate
</div>

<script>
(function(){
"use strict";
var canvas=document.getElementById("topo-canvas");
var ctx=canvas.getContext("2d");
var W,H,CX,CY,diskR;
var nodes=[],edges=[],rawNodes=[],rawEdges=[];
var hoveredNode=null,selectedNode=null;
var minDocs=1;
var tldEnabled={};
var tldColors={
  "com":"#60a5fa","org":"#4ade80","edu":"#a78bfa","gov":"#f87171",
  "net":"#fbbf24","de":"#5eead4","jp":"#5eead4","uk":"#5eead4",
  "fr":"#5eead4","it":"#5eead4","cn":"#5eead4","ru":"#5eead4",
  "br":"#5eead4","au":"#5eead4","ca":"#5eead4","nl":"#5eead4",
  "es":"#5eead4","kr":"#5eead4","in":"#5eead4","io":"#67e8f9",
  "dev":"#c084fc","ai":"#f472b6","me":"#fb923c","info":"#a3e635"
};
var defaultColor="#a1a1aa";

/* -- Poincare disk origin (Mobius transform center) -- */
var originRe=0, originIm=0;
/* Animation state */
var animating=false, animT=0, animDur=500;
var animFromRe=0, animFromIm=0, animToRe=0, animToIm=0;
var animStart=0;

/* Zoom and rotation */
var diskScale=1.0;
var rotation=0;
var dragging=false, dragStartAngle=0, rotationStart=0;
var dragStartX=0, dragStartY=0, dragMoved=false;

function resize(){
  W=canvas.width=window.innerWidth;
  H=canvas.height=window.innerHeight;
  CX=W/2; CY=H/2;
  diskR=Math.min(W,H)*0.42;
}
window.addEventListener("resize",resize);
resize();

function getTldColor(tld){return tldColors[tld]||defaultColor}

/* -- Hyperbolic math (Walrus-style) -- */
var K_CONST=1.2;

function hCircleArea(r){
  return 2*Math.PI*(Math.cosh(r/K_CONST)-1);
}

function hRadius(area){
  var val=area/(2*Math.PI*K_CONST*K_CONST);
  return K_CONST*Math.asinh(Math.sqrt(val));
}

function hDeltaPhi(childR, parentR){
  if(parentR<1e-12) return Math.PI;
  var num=Math.cosh(childR/K_CONST)-1;
  var den=Math.sinh(parentR/K_CONST);
  if(den<1e-12) return Math.PI;
  var val=num/den;
  if(val>=1) return Math.PI;
  return Math.asin(val);
}

function hDeltaTheta(childR, parentR, phi){
  if(phi<1e-12) return 2*Math.PI;
  var sinPhi=Math.sin(phi);
  if(sinPhi<1e-12) return 2*Math.PI;
  var num=Math.cosh(childR/K_CONST)-1;
  var den=Math.sinh(parentR/K_CONST)*sinPhi;
  if(den<1e-12) return 2*Math.PI;
  var val=num/den;
  if(val>=1) return 2*Math.PI;
  return 2*Math.asin(val);
}

/* Convert hyperbolic distance to Poincare disk radius */
function hypToPoincare(d){
  return Math.tanh(d/(2*K_CONST));
}

/* -- Complex number helpers for Mobius transforms -- */
function cMul(ar,ai,br,bi){return{r:ar*br-ai*bi,i:ar*bi+ai*br}}
function cDiv(ar,ai,br,bi){
  var d=br*br+bi*bi;
  if(d<1e-15) return{r:0,i:0};
  return{r:(ar*br+ai*bi)/d,i:(ai*br-ar*bi)/d};
}
function cAbs(r,i){return Math.sqrt(r*r+i*i)}

/* Mobius transform: T(z) = (z - a) / (1 - conj(a)*z) */
function mobius(zr,zi,ar,ai){
  var nr=zr-ar, ni=zi-ai;
  var ca_r=ar, ca_i=-ai; /* conj(a) */
  var dr=1-(ca_r*zr-ca_i*zi);
  var di=0-(ca_r*zi+ca_i*zr);
  return cDiv(nr,ni,dr,di);
}

/* -- Build spanning tree (BFS from highest-doc node) -- */
function buildSpanningTree(){
  if(nodes.length===0) return;
  var adj={};
  for(var i=0;i<nodes.length;i++) adj[i]=[];
  for(var e=0;e<edges.length;e++){
    var edge=edges[e];
    adj[edge.source].push({to:edge.target,w:edge.weight});
    adj[edge.target].push({to:edge.source,w:edge.weight});
  }
  /* Find root: node with most docs */
  var root=0;
  for(var i=1;i<nodes.length;i++){
    if(nodes[i].docs>nodes[root].docs) root=i;
  }
  /* BFS */
  var visited=new Array(nodes.length);
  for(var i=0;i<nodes.length;i++) visited[i]=false;
  var parent=new Array(nodes.length);
  var children=new Array(nodes.length);
  for(var i=0;i<nodes.length;i++){parent[i]=-1;children[i]=[];}
  var queue=[root];
  visited[root]=true;
  while(queue.length>0){
    var cur=queue.shift();
    var neighbors=adj[cur];
    /* Sort neighbors by edge weight descending for better tree */
    neighbors.sort(function(a,b){return b.w-a.w});
    for(var k=0;k<neighbors.length;k++){
      var nb=neighbors[k].to;
      if(!visited[nb]){
        visited[nb]=true;
        parent[nb]=cur;
        children[cur].push(nb);
        queue.push(nb);
      }
    }
  }
  /* Handle disconnected nodes: group by TLD for hierarchical structure */
  var disconnected=[];
  for(var i=0;i<nodes.length;i++){
    if(!visited[i]) disconnected.push(i);
  }
  if(disconnected.length>0){
    /* Group disconnected by TLD */
    var tldGroups={};
    disconnected.forEach(function(idx){
      var tld=nodes[idx].tld||"other";
      if(!tldGroups[tld]) tldGroups[tld]=[];
      tldGroups[tld].push(idx);
    });
    /* For each TLD group, pick highest-doc node as leader, attach rest to leader */
    for(var tld in tldGroups){
      var group=tldGroups[tld];
      group.sort(function(a,b){return nodes[b].docs-nodes[a].docs});
      var leader=group[0];
      visited[leader]=true;
      parent[leader]=root;
      children[root].push(leader);
      children[leader]=children[leader]||[];
      for(var g=1;g<group.length;g++){
        visited[group[g]]=true;
        parent[group[g]]=leader;
        children[leader].push(group[g]);
      }
    }
  }
  return{root:root,parent:parent,children:children};
}

/* -- Walrus H3 layout algorithm -- */
function layoutHyperbolic(tree){
  var children=tree.children;
  var n=nodes.length;
  /* Step 1: compute subtree sizes */
  var subtreeSize=new Array(n);
  for(var i=0;i<n;i++) subtreeSize[i]=0;
  function computeSize(v){
    subtreeSize[v]=1;
    var ch=children[v];
    for(var k=0;k<ch.length;k++){
      computeSize(ch[k]);
      subtreeSize[v]+=subtreeSize[ch[k]];
    }
  }
  computeSize(tree.root);

  /* Step 2: compute radii (hyperbolic) */
  var LEAF_RADIUS=0.05;
  var nodeHRadius=new Array(n);
  function computeRadius(v){
    var ch=children[v];
    if(ch.length===0){
      nodeHRadius[v]=LEAF_RADIUS;
      return;
    }
    var totalArea=0;
    for(var k=0;k<ch.length;k++){
      computeRadius(ch[k]);
      totalArea+=hCircleArea(nodeHRadius[ch[k]]);
    }
    /* Parent radius encompasses all children */
    totalArea*=1.2; /* padding factor */
    nodeHRadius[v]=hRadius(totalArea);
  }
  computeRadius(tree.root);

  /* Step 3: place nodes in hyperbolic polar coords, then convert to Poincare disk */
  /* Root at origin */
  nodes[tree.root].hx=0;
  nodes[tree.root].hy=0;

  function placeChildren(v){
    var ch=children[v];
    if(ch.length===0) return;
    var pR=nodeHRadius[v];
    /* Compute phi for each child (angle from pole) */
    var phi0=0;
    var baseTheta=Math.random()*2*Math.PI; /* random initial rotation */
    var currentTheta=baseTheta;
    for(var k=0;k<ch.length;k++){
      var c=ch[k];
      var cR=nodeHRadius[c];
      var dp=hDeltaPhi(cR,pR);
      var phi=phi0+dp;
      if(phi>Math.PI*0.9) phi=Math.PI*0.9;
      var dt=hDeltaTheta(cR,pR,phi);
      var theta=currentTheta+dt/2;
      /* Convert hyperbolic polar to Poincare disk position relative to parent */
      var hDist=pR*0.55+cR*0.2;
      var pDist=hypToPoincare(hDist);
      /* Ensure children spread out -- minimum distance based on sibling count */
      var minPDist=0.25+0.06*Math.min(Math.log2(ch.length+1),8);
      if(pDist<minPDist) pDist=minPDist;
      /* Clamp to keep inside disk */
      if(pDist>0.88) pDist=0.88;
      /* Position relative to parent */
      var dx=pDist*Math.cos(theta);
      var dy=pDist*Math.sin(theta);
      /* Translate from parent position using Mobius addition */
      var px=nodes[v].hx, py=nodes[v].hy;
      var pMag=Math.sqrt(px*px+py*py);
      if(pMag<1e-10){
        nodes[c].hx=dx;
        nodes[c].hy=dy;
      } else {
        /* Mobius addition: a +_M b = (a+b)/(1+conj(a)*b) */
        var nr=px+dx, ni=py+dy;
        var ca_r=px, ca_i=-py;
        var dr=1+(ca_r*dx-ca_i*dy);
        var di=(ca_r*dy+ca_i*dx);
        var result=cDiv(nr,ni,dr,di);
        var rm=cAbs(result.r,result.i);
        if(rm>0.94){
          var scale=0.94/rm;
          result.r*=scale; result.i*=scale;
        }
        nodes[c].hx=result.r;
        nodes[c].hy=result.i;
      }
      currentTheta+=dt;
      phi0=phi;
    }
    /* Recurse */
    for(var k=0;k<ch.length;k++){
      placeChildren(ch[k]);
    }
  }
  placeChildren(tree.root);

  /* Store original positions for Mobius transforms */
  for(var i=0;i<n;i++){
    nodes[i].origHx=nodes[i].hx;
    nodes[i].origHy=nodes[i].hy;
  }
}

/* -- Apply Mobius transform to bring point a to center -- */
function applyMobiusOrigin(ar,ai){
  originRe=ar; originIm=ai;
  for(var i=0;i<nodes.length;i++){
    var zr=nodes[i].origHx, zi=nodes[i].origHy;
    var t=mobius(zr,zi,ar,ai);
    var m=cAbs(t.r,t.i);
    if(m>0.995){var s=0.995/m;t.r*=s;t.i*=s;}
    nodes[i].hx=t.r;
    nodes[i].hy=t.i;
  }
}

/* -- Disk coords to screen -- */
function diskToScreen(hx,hy){
  /* Apply current rotation */
  var cs=Math.cos(rotation), sn=Math.sin(rotation);
  var rx=hx*cs-hy*sn;
  var ry=hx*sn+hy*cs;
  var sr=diskR*diskScale;
  return{sx:CX+rx*sr, sy:CY+ry*sr};
}

function screenToDisk(sx,sy){
  var sr=diskR*diskScale;
  var dx=(sx-CX)/sr, dy=(sy-CY)/sr;
  var cs=Math.cos(-rotation), sn=Math.sin(-rotation);
  return{hx:dx*cs-dy*sn, hy:dx*sn+dy*cs};
}

/* -- Geodesic arc in Poincare disk -- */
function drawGeodesic(ax,ay,bx,by,color,width){
  var pa=diskToScreen(ax,ay);
  var pb=diskToScreen(bx,by);
  /* For short edges or edges near center, just use straight lines */
  var da=Math.sqrt(ax*ax+ay*ay);
  var db=Math.sqrt(bx*bx+by*by);
  var dist=Math.sqrt((ax-bx)*(ax-bx)+(ay-by)*(ay-by));
  if(dist<0.05||(da<0.3&&db<0.3)){
    ctx.beginPath();
    ctx.moveTo(pa.sx,pa.sy);
    ctx.lineTo(pb.sx,pb.sy);
    ctx.strokeStyle=color;
    ctx.lineWidth=width;
    ctx.stroke();
    return;
  }
  /* Compute geodesic arc via circle inversion */
  /* The geodesic between two points in the Poincare disk is an arc of a circle
     that intersects the boundary circle at right angles. */
  /* Find the circle through a,b orthogonal to unit circle */
  var dA=1-ax*ax-ay*ay;
  var dB=1-bx*bx-by*by;
  if(Math.abs(dA)<1e-10||Math.abs(dB)<1e-10){
    ctx.beginPath();ctx.moveTo(pa.sx,pa.sy);ctx.lineTo(pb.sx,pb.sy);
    ctx.strokeStyle=color;ctx.lineWidth=width;ctx.stroke();return;
  }
  /* Center of the orthogonal circle */
  var det=ax*by-ay*bx;
  if(Math.abs(det)<1e-10){
    /* Points are collinear with origin: geodesic is a straight line */
    ctx.beginPath();ctx.moveTo(pa.sx,pa.sy);ctx.lineTo(pb.sx,pb.sy);
    ctx.strokeStyle=color;ctx.lineWidth=width;ctx.stroke();return;
  }
  var ux=(by*dA-ay*dB)/(2*det);
  var uy=(ax*dB-bx*dA)/(2*det);
  var cr=Math.sqrt((ax-ux)*(ax-ux)+(ay-uy)*(ay-uy));
  /* Convert center to screen */
  var cs=diskToScreen(ux,uy);
  var screenCR=cr*diskR*diskScale;
  /* Compute angles */
  var ang1=Math.atan2(pa.sy-cs.sy,pa.sx-cs.sx);
  var ang2=Math.atan2(pb.sy-cs.sy,pb.sx-cs.sx);
  /* Determine short arc */
  var dang=ang2-ang1;
  while(dang>Math.PI)dang-=2*Math.PI;
  while(dang<-Math.PI)dang+=2*Math.PI;
  ctx.beginPath();
  if(dang>0){
    ctx.arc(cs.sx,cs.sy,screenCR,ang1,ang1+dang,false);
  } else {
    ctx.arc(cs.sx,cs.sy,screenCR,ang1,ang1+dang,true);
  }
  ctx.strokeStyle=color;
  ctx.lineWidth=width;
  ctx.stroke();
}

/* -- Node visual radius -- */
function nodeVisualRadius(n){
  var hx=n.hx,hy=n.hy;
  var r2=hx*hx+hy*hy;
  var conformal=1-r2; /* conformal factor: big at center, tiny at edge */
  if(conformal<0.01) conformal=0.01;
  var base=Math.max(4,Math.log2(n.docs+1)*4);
  return Math.max(4,base*conformal*diskScale+2);
}

function applyFilters(){
  nodes=[];edges=[];
  var hostSet=new Set();
  var idMap={};
  rawNodes.forEach(function(n){
    if(n.docs<minDocs)return;
    if(!tldEnabled[n.tld])return;
    var nn={id:nodes.length,origId:n.id,host:n.host,docs:n.docs,tld:n.tld,keywords:n.keywords,
            hx:0,hy:0,origHx:0,origHy:0};
    idMap[n.id]=nn.id;
    hostSet.add(n.id);
    nodes.push(nn);
  });
  rawEdges.forEach(function(e){
    if(hostSet.has(e.source)&&hostSet.has(e.target)){
      edges.push({source:idMap[e.source],target:idMap[e.target],weight:e.weight});
    }
  });
  /* Build tree and layout */
  if(nodes.length>0){
    var tree=buildSpanningTree();
    layoutHyperbolic(tree);
    /* Reset origin */
    originRe=0;originIm=0;
  }
  updateStats();
}

function updateStats(){
  var totalDocs=0;
  nodes.forEach(function(n){totalDocs+=n.docs});
  document.getElementById("ts-hosts").textContent=nodes.length;
  document.getElementById("ts-edges").textContent=edges.length;
  document.getElementById("ts-docs").textContent=totalDocs.toLocaleString();
  document.getElementById("ts-focus").textContent=selectedNode?selectedNode.host:"--";
}

function buildTldFilters(){
  var tlds={};
  rawNodes.forEach(function(n){
    tlds[n.tld]=(tlds[n.tld]||0)+1;
  });
  var sorted=Object.keys(tlds).sort(function(a,b){return tlds[b]-tlds[a]});
  var container=document.getElementById("tf-tld-filters");
  container.innerHTML="";
  sorted.forEach(function(tld){
    if(typeof tldEnabled[tld]==="undefined")tldEnabled[tld]=true;
    var lbl=document.createElement("label");
    lbl.className="topo-tld-chk";
    var dot=document.createElement("span");
    dot.className="topo-tld-dot";
    dot.style.background=getTldColor(tld);
    var chk=document.createElement("input");
    chk.type="checkbox";
    chk.checked=tldEnabled[tld];
    chk.onchange=function(){tldEnabled[tld]=this.checked;applyFilters()};
    lbl.appendChild(chk);
    lbl.appendChild(dot);
    lbl.appendChild(document.createTextNode("."+tld+" ("+tlds[tld]+")"));
    container.appendChild(lbl);
  });
}

window.updateFilter=function(){
  var slider=document.getElementById("tf-min-docs");
  minDocs=parseInt(slider.value)||1;
  document.getElementById("tf-min-docs-val").textContent=minDocs;
  applyFilters();
};

window.refreshTopology=function(){
  document.getElementById("topo-loading").style.display="block";
  document.getElementById("topo-stats").style.display="none";
  closeInfo();
  loadTopology(true);
};

window.closeInfo=function(){
  document.getElementById("topo-info").style.display="none";
  selectedNode=null;
  updateStats();
};

function changeLang(v){
  document.cookie="condo-lang="+v+";path=/;max-age=31536000";
  localStorage.setItem("condo-lang",v);
}
window.changeLang=changeLang;

function showInfo(n){
  selectedNode=n;
  document.getElementById("ti-host").textContent=n.host;
  var tldEl=document.getElementById("ti-tld");
  tldEl.textContent="."+n.tld;
  tldEl.style.background=getTldColor(n.tld);
  tldEl.style.color="#fff";
  document.getElementById("ti-docs").textContent=n.docs;
  var kwEl=document.getElementById("ti-keywords");
  kwEl.innerHTML="";
  (n.keywords||[]).slice(0,20).forEach(function(kw){
    var sp=document.createElement("span");
    sp.textContent=kw;
    kwEl.appendChild(sp);
  });
  var connEl=document.getElementById("ti-connections");
  connEl.innerHTML="";
  var connected=[];
  edges.forEach(function(e){
    if(e.source===n.id&&nodes[e.target])connected.push({node:nodes[e.target],weight:e.weight});
    else if(e.target===n.id&&nodes[e.source])connected.push({node:nodes[e.source],weight:e.weight});
  });
  connected.sort(function(a,b){return b.weight-a.weight});
  connected.slice(0,20).forEach(function(c){
    var d=document.createElement("div");
    d.className="topo-info-conn";
    d.textContent=c.node.host+" ("+c.weight+" shared)";
    d.onclick=function(){
      recenterOnNode(c.node);
      showInfo(c.node);
    };
    connEl.appendChild(d);
  });
  var linksEl=document.getElementById("ti-links");
  linksEl.innerHTML="";
  var openLink=document.createElement("a");
  openLink.href="https://"+n.host;
  openLink.target="_blank";
  openLink.textContent="Open Site";
  linksEl.appendChild(openLink);
  var xrayLink=document.createElement("a");
  xrayLink.href="/xray?url="+encodeURIComponent("https://"+n.host);
  xrayLink.textContent="X-Ray";
  linksEl.appendChild(xrayLink);
  var addLink=document.createElement("a");
  addLink.href="#";
  addLink.textContent="Add to Directory";
  addLink.onclick=function(ev){
    ev.preventDefault();
    fetch("/api/staging/add",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({url:"https://"+n.host})})
    .then(function(r){return r.json()})
    .then(function(d){
      if(d.error)alert("Error: "+d.error);
      else alert("Staged for review: "+n.host);
    })
    .catch(function(e){alert("Failed: "+e)});
  };
  linksEl.appendChild(addLink);
  document.getElementById("topo-info").style.display="block";
  updateStats();
}

/* -- Recenter: animate Mobius transform to bring node to center -- */
function recenterOnNode(n){
  animFromRe=originRe;
  animFromIm=originIm;
  /* Target: the original position of this node */
  animToRe=n.origHx;
  animToIm=n.origHy;
  animStart=performance.now();
  animating=true;
}

function easeInOutCubic(t){
  return t<0.5?4*t*t*t:1-Math.pow(-2*t+2,3)/2;
}

function stepAnimation(now){
  if(!animating) return;
  var elapsed=now-animStart;
  var t=Math.min(elapsed/animDur,1);
  t=easeInOutCubic(t);
  var curRe=animFromRe+(animToRe-animFromRe)*t;
  var curIm=animFromIm+(animToIm-animFromIm)*t;
  applyMobiusOrigin(curRe,curIm);
  if(t>=1) animating=false;
}

/* -- Draw -- */
function draw(now){
  stepAnimation(now);
  ctx.clearRect(0,0,W,H);
  /* Light background */
  ctx.fillStyle="#fafafa";
  ctx.fillRect(0,0,W,H);

  var sr=diskR*diskScale;

  /* Disk fill -- soft white circle */
  ctx.beginPath();
  ctx.arc(CX,CY,sr,0,Math.PI*2);
  ctx.fillStyle="#fff";
  ctx.fill();

  /* Disk boundary */
  ctx.beginPath();
  ctx.arc(CX,CY,sr,0,Math.PI*2);
  ctx.strokeStyle="rgba(0,0,0,0.08)";
  ctx.lineWidth=1.5;
  ctx.stroke();

  /* Subtle edge fade */
  var grad=ctx.createRadialGradient(CX,CY,sr*0.85,CX,CY,sr);
  grad.addColorStop(0,"rgba(0,0,0,0)");
  grad.addColorStop(1,"rgba(0,0,0,0.03)");
  ctx.fillStyle=grad;
  ctx.fill();

  /* Draw edges as geodesic arcs */
  for(var e=0;e<edges.length;e++){
    var edge=edges[e];
    var a=nodes[edge.source],b=nodes[edge.target];
    if(!a||!b)continue;
    var highlighted=selectedNode&&(edge.source===selectedNode.id||edge.target===selectedNode.id);
    if(highlighted){
      drawGeodesic(a.hx,a.hy,b.hx,b.hy,"rgba(37,99,235,0.3)",1.5);
    } else {
      var alpha=Math.min(0.06+edge.weight*0.012,0.15);
      drawGeodesic(a.hx,a.hy,b.hx,b.hy,"rgba(0,0,0,"+alpha+")",0.5);
    }
  }

  /* Draw nodes */
  var labelNodes=[];
  for(var i=0;i<nodes.length;i++){
    var n=nodes[i];
    var p=diskToScreen(n.hx,n.hy);
    /* Skip if outside disk */
    var ddx=p.sx-CX,ddy=p.sy-CY;
    if(ddx*ddx+ddy*ddy>(sr+20)*(sr+20)) continue;
    var r=nodeVisualRadius(n);
    var color=getTldColor(n.tld);
    var isHovered=hoveredNode&&hoveredNode.id===n.id;
    var isSelected=selectedNode&&selectedNode.id===n.id;
    var isConnected=false;
    if(selectedNode&&!isSelected){
      for(var e2=0;e2<edges.length;e2++){
        var ed=edges[e2];
        if((ed.source===selectedNode.id&&ed.target===n.id)||(ed.target===selectedNode.id&&ed.source===n.id)){
          isConnected=true;break;
        }
      }
    }
    /* Glow effect */
    if(r>2){
      var glowR=r*2.5;
      var glow=ctx.createRadialGradient(p.sx,p.sy,r*0.2,p.sx,p.sy,glowR);
      if(isHovered||isSelected){
        glow.addColorStop(0,hexToRgba(color,0.3));
        glow.addColorStop(1,hexToRgba(color,0));
      } else {
        glow.addColorStop(0,hexToRgba(color,0.15));
        glow.addColorStop(1,hexToRgba(color,0));
      }
      ctx.beginPath();
      ctx.arc(p.sx,p.sy,glowR,0,Math.PI*2);
      ctx.fillStyle=glow;
      ctx.fill();
    }
    /* Node circle */
    ctx.beginPath();
    ctx.arc(p.sx,p.sy,Math.max(r,0.8),0,Math.PI*2);
    if(selectedNode&&!isSelected&&!isConnected){
      ctx.fillStyle=hexToRgba(color,0.2);
    } else {
      ctx.fillStyle=color;
    }
    ctx.fill();
    /* Border for selected/hovered */
    if(isSelected){
      ctx.strokeStyle="#171717";
      ctx.lineWidth=2;
      ctx.stroke();
    } else if(isHovered){
      ctx.strokeStyle="rgba(0,0,0,0.3)";
      ctx.lineWidth=1;
      ctx.stroke();
    }
    /* Collect labels */
    if(r>3||isHovered||isSelected){
      labelNodes.push({n:n,p:p,r:r,isHovered:isHovered,isSelected:isSelected});
    }
  }
  /* Draw labels */
  for(var l=0;l<labelNodes.length;l++){
    var item=labelNodes[l];
    var nd=item.n,pt=item.p,rad=item.r;
    var fontSize=Math.max(8,Math.min(13,rad*1.1));
    if(item.isHovered||item.isSelected)fontSize=Math.max(fontSize,12);
    ctx.font="500 "+fontSize+"px Inter,sans-serif";
    ctx.textAlign="center";
    ctx.textBaseline="top";
    var label=nd.host;
    if(item.isHovered||item.isSelected)label+=" ("+nd.docs+")";
    var tm=ctx.measureText(label);
    var lx=pt.sx-tm.width/2-4;
    var ly=pt.sy+rad+3;
    ctx.fillStyle="rgba(255,255,255,0.85)";
    ctx.fillRect(lx,ly,tm.width+8,fontSize+4);
    ctx.fillStyle=item.isHovered||item.isSelected?"#171717":"#666";
    ctx.fillText(label,pt.sx,ly+2);
  }

  /* Use setTimeout as RAF fallback for background tabs */
  if(document.hidden){
    setTimeout(function(){draw(performance.now())},100);
  } else {
    requestAnimationFrame(draw);
  }
}

function hexToRgba(hex,alpha){
  if(hex.charAt(0)==="#"){
    if(hex.length===4){hex="#"+hex[1]+hex[1]+hex[2]+hex[2]+hex[3]+hex[3]}
    var r=parseInt(hex.slice(1,3),16);
    var g=parseInt(hex.slice(3,5),16);
    var b=parseInt(hex.slice(5,7),16);
    return"rgba("+r+","+g+","+b+","+alpha+")";
  }
  return hex;
}

/* -- Mouse interaction -- */
canvas.addEventListener("mousedown",function(e){
  if(e.button!==0)return;
  dragStartX=e.clientX;
  dragStartY=e.clientY;
  dragMoved=false;
  dragging=true;
  dragStartAngle=Math.atan2(e.clientY-CY,e.clientX-CX);
  rotationStart=rotation;
  canvas.style.cursor="grabbing";
});

canvas.addEventListener("mousemove",function(e){
  if(dragging){
    var dx=e.clientX-dragStartX,dy=e.clientY-dragStartY;
    if(Math.abs(dx)>3||Math.abs(dy)>3) dragMoved=true;
    var ang=Math.atan2(e.clientY-CY,e.clientX-CX);
    rotation=rotationStart+(ang-dragStartAngle);
    return;
  }
  /* Hit test */
  var dk=screenToDisk(e.clientX,e.clientY);
  var dm=Math.sqrt(dk.hx*dk.hx+dk.hy*dk.hy);
  hoveredNode=null;
  if(dm<=1.05){
    var bestDist=Infinity;
    for(var i=0;i<nodes.length;i++){
      var n=nodes[i];
      var p=diskToScreen(n.hx,n.hy);
      var ddx=e.clientX-p.sx, ddy=e.clientY-p.sy;
      var d2=ddx*ddx+ddy*ddy;
      var hr=Math.max(nodeVisualRadius(n),4)+3;
      if(d2<hr*hr&&d2<bestDist){
        bestDist=d2;
        hoveredNode=n;
      }
    }
  }
  canvas.style.cursor=hoveredNode?"pointer":"grab";
});

canvas.addEventListener("mouseup",function(e){
  if(dragging&&!dragMoved){
    /* Click, not drag -- check for node click */
    var best=null, bestDist=Infinity;
    for(var i=0;i<nodes.length;i++){
      var n=nodes[i];
      var p=diskToScreen(n.hx,n.hy);
      var ddx=e.clientX-p.sx, ddy=e.clientY-p.sy;
      var d2=ddx*ddx+ddy*ddy;
      var hr=Math.max(nodeVisualRadius(n),4)+3;
      if(d2<hr*hr&&d2<bestDist){
        bestDist=d2;
        best=n;
      }
    }
    if(best){
      recenterOnNode(best);
      showInfo(best);
    }
  }
  dragging=false;
  canvas.style.cursor=hoveredNode?"pointer":"grab";
});

canvas.addEventListener("mouseleave",function(){
  dragging=false;
  hoveredNode=null;
  canvas.style.cursor="grab";
});

canvas.addEventListener("wheel",function(e){
  e.preventDefault();
  var factor=e.deltaY<0?1.08:0.92;
  var ns=diskScale*factor;
  if(ns<0.3||ns>5)return;
  diskScale=ns;
},{passive:false});

function loadTopology(bustCache){
  var url="/api/topology";
  if(bustCache)url+="?bust="+Date.now();
  fetch(url).then(function(r){return r.json()}).then(function(data){
    if(data.error){
      document.getElementById("topo-loading").innerHTML="<div style=\\"color:#f85149;font-size:14px;font-weight:600;\\">Error: "+data.error+"</div>";
      return;
    }
    rawNodes=data.nodes||[];
    rawEdges=data.edges||[];
    var maxDoc=1;
    rawNodes.forEach(function(n){if(n.docs>maxDoc)maxDoc=n.docs});
    var slider=document.getElementById("tf-min-docs");
    slider.max=Math.min(maxDoc,500);
    buildTldFilters();
    applyFilters();
    document.getElementById("topo-loading").style.display="none";
    document.getElementById("topo-stats").style.display="block";
    /* Start draw loop -- setTimeout fallback for background tabs */
    requestAnimationFrame(draw);
    setTimeout(function(){draw(performance.now())},100);
  }).catch(function(e){
    document.getElementById("topo-loading").innerHTML="<div style=\\"color:#f85149;font-size:14px;font-weight:600;\\">Failed to load: "+e+"</div>";
  });
}

loadTopology(false);
})();
</script>
</body>
</html>'''


# -- Main -------------------------------------------------------

def _run_snapshot_cycle():
    """Background job: check each saved comparison, take snapshots when due,
    generate notifications for trend changes and new matches."""
    try:
        comparisons = user_mgmt.get_all_saved_comparisons()
        if not comparisons:
            return
        directory = compute_directory()
        now = datetime.now(timezone.utc)

        for comp in comparisons:
            cid = comp['id']
            uid = comp['user_id']
            interval = comp.get('interval_days', 49)
            pinned = comp['pinned_hosts']

            # Check if a snapshot is due
            latest = user_mgmt.get_latest_snapshot(cid)
            if latest:
                snap_time = datetime.fromisoformat(latest['snapshot_at'])
                if snap_time.tzinfo is None:
                    snap_time = snap_time.replace(tzinfo=timezone.utc)
                days_since = (now - snap_time).days
                if days_since < interval:
                    continue  # not due yet

            # Take snapshot
            user_mgmt.add_snapshot(cid, json.dumps(directory))

            if not latest:
                continue  # first snapshot, nothing to compare

            prev_data = latest['data']

            # Build lookup by hostname
            prev_map = {d['hostname']: d for d in prev_data} if isinstance(prev_data, list) else {}
            curr_map = {d['hostname']: d for d in directory}

            # Check trend changes for pinned hosts
            for host in pinned:
                old = prev_map.get(host)
                new = curr_map.get(host)
                if old and new:
                    old_rating = old.get('rating', 0)
                    new_rating = new.get('rating', 0)
                    delta = new_rating - old_rating
                    if abs(delta) >= 1.0:
                        direction = 'increased' if delta > 0 else 'decreased'
                        msg = f'{host} rating {direction}: {old_rating:.1f} → {new_rating:.1f}'
                        user_mgmt.create_notification(uid, cid, 'trend_change', msg,
                            {'host': host, 'old_rating': old_rating, 'new_rating': new_rating})

            # Check for new matches (non-pinned domains that now match > 20%)
            pin_set = set(pinned)
            for d in directory:
                if d['hostname'] in pin_set:
                    continue
                # Compute similarity to pinned hosts
                d_kw = set(d.get('keywords', []))
                d_cats = set(d.get('categories', []))
                for ph in pinned:
                    pe = curr_map.get(ph)
                    if not pe:
                        continue
                    p_kw = set(pe.get('keywords', []))
                    p_cats = set(pe.get('categories', []))
                    kw_inter = len(p_kw & d_kw)
                    kw_union = len(p_kw | d_kw)
                    kw_sim = kw_inter / kw_union if kw_union else 0
                    cat_inter = len(p_cats & d_cats)
                    cat_union = len(p_cats | d_cats)
                    cat_sim = cat_inter / cat_union if cat_union else 0
                    match_pct = round((kw_sim * 0.7 + cat_sim * 0.3) * 100)

                    if match_pct >= 20:
                        # Check if this is new (wasn't matching before)
                        prev_d = prev_map.get(d['hostname'])
                        was_matching = False
                        if prev_d:
                            prev_kw = set(prev_d.get('keywords', []))
                            prev_cats = set(prev_d.get('categories', []))
                            old_kw_i = len(p_kw & prev_kw)
                            old_kw_u = len(p_kw | prev_kw)
                            old_kw_s = old_kw_i / old_kw_u if old_kw_u else 0
                            old_cat_i = len(p_cats & prev_cats)
                            old_cat_u = len(p_cats | prev_cats)
                            old_cat_s = old_cat_i / old_cat_u if old_cat_u else 0
                            old_pct = round((old_kw_s * 0.7 + old_cat_s * 0.3) * 100)
                            was_matching = old_pct >= 20

                        if not was_matching:
                            msg = f'New match: {d["hostname"]} matches {ph} at {match_pct}%'
                            user_mgmt.create_notification(uid, cid, 'new_match', msg,
                                {'new_host': d['hostname'], 'pinned_host': ph, 'match_pct': match_pct})

        print(f'[SNAPSHOT] Cycle complete, checked {len(comparisons)} comparisons', flush=True)
    except Exception as e:
        print(f'[SNAPSHOT] Error: {e}', flush=True)


def _snapshot_thread():
    """Daemon thread that runs snapshot cycles. Checks every hour if any
    comparison is due for a snapshot."""
    CHECK_INTERVAL = 3600  # check every hour
    while True:
        time.sleep(CHECK_INTERVAL)
        _run_snapshot_cycle()


if __name__ == '__main__':
    user_mgmt.init_db()

    # Start UDP discovery responder (for mobile app auto-discovery)
    import socket as _sock
    def _discovery_responder():
        s = _sock.socket(_sock.AF_INET, _sock.SOCK_DGRAM)
        s.setsockopt(_sock.SOL_SOCKET, _sock.SO_REUSEADDR, 1)
        s.bind(('0.0.0.0', 8788))
        # Get our local IP
        probe = _sock.socket(_sock.AF_INET, _sock.SOCK_DGRAM)
        try:
            probe.connect(('8.8.8.8', 80))
            local_ip = probe.getsockname()[0]
        except:
            local_ip = '127.0.0.1'
        finally:
            probe.close()
        print(f'[DISCOVER] UDP responder on :8788, advertising http://{local_ip}:{PORT}')
        while True:
            data, addr = s.recvfrom(1024)
            if data.strip() == b'CONDO_DISCOVER':
                resp = f'CONDO_SERVER:http://{local_ip}:{PORT}'.encode('utf-8', errors='replace')
                s.sendto(resp, addr)
    threading.Thread(target=_discovery_responder, daemon=True).start()

    # Start background snapshot thread
    t = threading.Thread(target=_snapshot_thread, daemon=True)
    t.start()
    print(f'[SNAPSHOT] Background thread started (checking hourly)')

    # Start discovery worker thread
    discovery.start_worker()

    # Start email worker
    mailer.start_worker()
    print(f'[DISCOVERY] Worker started (discover every {discovery.DISCOVERY_INTERVAL}s, batch every {discovery.BATCH_INTERVAL}s)')

    print(f'.condo running on http://localhost:{PORT}')
    print(f'Sites config: {SITES_FILE}')
    print(f'YaCy backend: {YACY_URL}')
    class ThreadingServer(ThreadingMixIn, HTTPServer):
        daemon_threads = True
    server = ThreadingServer(('0.0.0.0', PORT), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nStopped')