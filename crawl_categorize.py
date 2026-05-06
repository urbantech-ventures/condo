#!/usr/bin/env python3
"""crawl_categorize.py — Re-categorize real_estate_db.json sites by fetching homepages.

Workflow per site:
1. Fetch homepage (https first, then http, then existing url) with 10s timeout
2. Extract title, meta description, body text (regex-based, no bs4 hard dep)
3. Cap to 2500 chars cleaned text
4. Cache to crawl_cache.json

Then in batches of 25:
1. Send to Groq for sectors+roles JSON
2. Cache to crawl_categorize_cache.json
3. Update site categories in real_estate_db.json (preserving region tag)

Crash-safe: writes after every batch.
"""

import os
import concurrent.futures
import html
import json
import re
import signal
import sys
import time
from pathlib import Path

import urllib.request
import urllib.error
import ssl

try:
    import requests  # noqa: F401
    HAVE_REQUESTS = True
except ImportError:
    HAVE_REQUESTS = False

if HAVE_REQUESTS:
    import requests

# ── Config ─────────────────────────────────────────────────────

ROOT = Path(__file__).parent
DB_FILE = ROOT / 'real_estate_db.json'
CRAWL_CACHE = ROOT / 'crawl_cache.json'
CAT_CACHE = ROOT / 'crawl_categorize_cache.json'

GROQ_API = 'https://api.groq.com/openai/v1/chat/completions'
GROQ_KEY = os.environ.get('GROQ_KEY', '')
# Both Scout and 70b TPD exhausted; switch to 8b-instant (separate quota).
GROQ_MODEL = 'llama-3.1-8b-instant'

USER_AGENT = 'Mozilla/5.0 (compatible; condo-categorizer/1.0; +https://github.com/yourorg/condo)'
FETCH_TIMEOUT = 10
MAX_BODY_BYTES = 200 * 1024
TEXT_SNIPPET_CHARS = 2500          # what we cache from each homepage
TEXT_FOR_AI_CHARS = 350            # what we send to AI per site (TPM constraint)
MAX_WORKERS = 20
BATCH_SIZE = 8                     # sites per Groq call (~2-3K tokens with 350-char snippets)
WALL_TIME_LIMIT = 90 * 60          # 90 minutes total budget

VALID_SECTORS = {
    'residential', 'commercial', 'industrial', 'hospitality',
    'healthcare-real-estate', 'land-development', 'data-center-infra',
    'agriculture-rural',
}
VALID_ROLES = {
    'reit', 'private-equity-fund', 'investment-firm', 'property-management',
    'brokerage', 'development-construction', 'architecture-design', 'proptech',
}
VALID_REGIONS = {
    'real-estate-japan', 'real-estate-europe',
    'real-estate-asia-pacific', 'real-estate-americas',
}

# ── Globals for shutdown ───────────────────────────────────────

_interrupted = False
_db = None
_crawl_cache = None
_cat_cache = None
_start_time = 0


def _save_all():
    """Flush DB + caches to disk. Called on save points and on shutdown."""
    if _db is not None:
        DB_FILE.write_text(json.dumps(_db, ensure_ascii=False, separators=(',', ':')))
    if _crawl_cache is not None:
        CRAWL_CACHE.write_text(json.dumps(_crawl_cache, ensure_ascii=False))
    if _cat_cache is not None:
        CAT_CACHE.write_text(json.dumps(_cat_cache, ensure_ascii=False))


def _on_signal(signum, frame):
    global _interrupted
    print(f'\n[shutdown] signal {signum} — saving and exiting…', flush=True)
    _interrupted = True


signal.signal(signal.SIGINT, _on_signal)
signal.signal(signal.SIGTERM, _on_signal)


# ── Fetch ──────────────────────────────────────────────────────

def _build_ssl_ctx():
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


_SSL_CTX = _build_ssl_ctx()


def _fetch_with_requests(url):
    try:
        r = requests.get(
            url,
            headers={'User-Agent': USER_AGENT, 'Accept': 'text/html'},
            timeout=(FETCH_TIMEOUT, FETCH_TIMEOUT),
            verify=False,
            allow_redirects=True,
            stream=True,
        )
        if r.status_code >= 400:
            return None
        ctype = r.headers.get('Content-Type', '').lower()
        if 'html' not in ctype and 'text' not in ctype and ctype:
            # Skip non-HTML
            return None
        body = b''
        for chunk in r.iter_content(8192):
            body += chunk
            if len(body) >= MAX_BODY_BYTES:
                body = body[:MAX_BODY_BYTES]
                break
        return body
    except Exception:
        return None


def _fetch_with_urllib(url):
    try:
        req = urllib.request.Request(
            url,
            headers={'User-Agent': USER_AGENT, 'Accept': 'text/html'},
        )
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT, context=_SSL_CTX) as resp:
            ctype = (resp.headers.get('Content-Type') or '').lower()
            if 'html' not in ctype and 'text' not in ctype and ctype:
                return None
            return resp.read(MAX_BODY_BYTES)
    except Exception:
        return None


def _fetch(url):
    if HAVE_REQUESTS:
        return _fetch_with_requests(url)
    return _fetch_with_urllib(url)


# Suppress urllib3 warnings (insecure TLS)
if HAVE_REQUESTS:
    try:
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    except Exception:
        pass


# ── Extraction ─────────────────────────────────────────────────

_SCRIPT_RE = re.compile(r'<(script|style|noscript)\b[^>]*>.*?</\1>', re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r'<[^>]+>')
_TITLE_RE = re.compile(r'<title[^>]*>(.*?)</title>', re.IGNORECASE | re.DOTALL)
_META_DESC_RE = re.compile(
    r'<meta\s+[^>]*?(?:name|property)\s*=\s*["\']?(?:description|og:description)["\']?[^>]*?content\s*=\s*["\']([^"\']+)',
    re.IGNORECASE,
)
_META_DESC_RE2 = re.compile(
    r'<meta\s+[^>]*?content\s*=\s*["\']([^"\']+)["\'][^>]*?(?:name|property)\s*=\s*["\']?(?:description|og:description)',
    re.IGNORECASE,
)
_WS_RE = re.compile(r'\s+')


def _decode(body_bytes):
    """Decode bytes to str, trying utf-8 then fallback."""
    if not body_bytes:
        return ''
    # Try meta charset
    head = body_bytes[:4096].decode('ascii', errors='ignore')
    m = re.search(r'charset\s*=\s*["\']?([\w\-]+)', head, re.IGNORECASE)
    if m:
        try:
            return body_bytes.decode(m.group(1), errors='replace')
        except (LookupError, UnicodeDecodeError):
            pass
    for enc in ('utf-8', 'shift_jis', 'gbk', 'cp1252', 'latin-1'):
        try:
            return body_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return body_bytes.decode('utf-8', errors='replace')


def extract_text(body_bytes):
    """Return (title, description, body_text). Cleaned + truncated."""
    if not body_bytes:
        return '', '', ''
    text = _decode(body_bytes)

    # Title
    tm = _TITLE_RE.search(text)
    title = ''
    if tm:
        title = html.unescape(_TAG_RE.sub('', tm.group(1))).strip()
        title = _WS_RE.sub(' ', title)[:200]

    # Meta description
    desc = ''
    dm = _META_DESC_RE.search(text)
    if not dm:
        dm = _META_DESC_RE2.search(text)
    if dm:
        desc = html.unescape(dm.group(1)).strip()
        desc = _WS_RE.sub(' ', desc)[:400]

    # Body: strip scripts/styles, then tags
    cleaned = _SCRIPT_RE.sub(' ', text)
    cleaned = _TAG_RE.sub(' ', cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = _WS_RE.sub(' ', cleaned).strip()
    body = cleaned[:TEXT_SNIPPET_CHARS]

    return title, desc, body


# ── Per-site fetch wrapper ─────────────────────────────────────

def fetch_site(site):
    """Returns (host, success, snippet_dict). snippet_dict has title/desc/body."""
    host = site['host']
    cached = _crawl_cache.get(host)
    if cached:
        if cached.get('failed'):
            return host, False, None
        return host, True, cached

    candidates = [
        f'https://{host}/',
        f'http://{host}/',
    ]
    if site.get('url') and site['url'] not in candidates:
        candidates.append(site['url'])

    body = None
    for url in candidates:
        body = _fetch(url)
        if body:
            break

    if not body:
        # Cache the failure to skip on next run
        _crawl_cache[host] = {'failed': True, 'fetched_at': int(time.time())}
        return host, False, None

    title, desc, body_text = extract_text(body)
    snippet = {
        'title': title,
        'desc': desc,
        'body': body_text,
        'fetched_at': int(time.time()),
    }
    _crawl_cache[host] = snippet
    return host, True, snippet


# ── Groq batch categorization ──────────────────────────────────

PROMPT_TEMPLATE = (
    "You are categorizing real estate company websites. For each site below, choose 1-2 SECTORS and 1-2 ROLES.\n\n"
    "SECTORS (pick 1-2): residential, commercial, industrial, hospitality, healthcare-real-estate, land-development, data-center-infra, agriculture-rural\n"
    "ROLES   (pick 1-2): reit, private-equity-fund, investment-firm, property-management, brokerage, development-construction, architecture-design, proptech\n\n"
    "Read the actual content carefully. A \"capital\" company that invests only in apartments → residential + investment-firm. "
    "A \"trust\" focused on hotels → hospitality + reit. A site that builds office towers → commercial + development-construction.\n\n"
    "If the page text is sparse, login wall, or non-English with no clear signals, use ONLY [\"commercial\"] + [\"investment-firm\"] (one of each, not arrays of both).\n\n"
    "Return ONLY valid JSON, no markdown, no code fence, no prose explanation. "
    "Format: {\"1\": {\"sectors\": [...], \"roles\": [...]}, \"2\": {...}, ...}\n\n"
    "Sites:\n"
)


def _build_batch_prompt(batch):
    """batch = list of (idx, host, snippet_text) — idx starts at 1."""
    lines = [PROMPT_TEMPLATE]
    for idx, host, text in batch:
        # Truncate to keep TPM under control
        snippet = text[:TEXT_FOR_AI_CHARS]
        lines.append(f'{idx}. {host}: {snippet}')
    return '\n'.join(lines)


def _groq_call(prompt):
    """Returns (status, body, retry_after_seconds_or_None)."""
    payload = {
        'model': GROQ_MODEL,
        'messages': [{'role': 'user', 'content': prompt}],
        'temperature': 0.2,
        'max_tokens': 1500,
    }
    headers = {
        'Authorization': f'Bearer {GROQ_KEY}',
        'Content-Type': 'application/json',
        'User-Agent': 'condo/1.0',
    }
    if HAVE_REQUESTS:
        try:
            r = requests.post(
                GROQ_API,
                json=payload,
                headers=headers,
                timeout=(10, 60),
            )
        except Exception as e:
            return 0, str(e), None
        retry = None
        try:
            ra = r.headers.get('Retry-After')
            if ra:
                retry = float(ra)
        except Exception:
            pass
        return r.status_code, r.text, retry
    # Fallback to urllib
    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(GROQ_API, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, resp.read().decode('utf-8'), None
    except urllib.error.HTTPError as e:
        retry = None
        try:
            ra = e.headers.get('Retry-After')
            if ra:
                retry = float(ra)
        except Exception:
            pass
        return e.code, e.read().decode('utf-8', errors='replace'), retry
    except Exception as e:
        return 0, str(e), None


_JSON_OBJ_RE = re.compile(r'\{[\s\S]*\}')


def _parse_groq_response(text):
    """Extract first JSON object."""
    try:
        return json.loads(text)
    except Exception:
        pass
    m = _JSON_OBJ_RE.search(text)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


# 8b-instant TPM=6K. Batch=8 × 350 chars + prompt ≈ 1200-2400 tokens depending on language.
# Pace at 22s → 2.7 req/min × 2400 max = 6.5K, slightly over but Retry-After handles bursts.
_PACING_INTERVAL = 22.0
_last_call_time = [0.0]


def _pace():
    """Sleep so we don't exceed our target req/min rate."""
    now = time.time()
    delta = now - _last_call_time[0]
    if delta < _PACING_INTERVAL:
        time.sleep(_PACING_INTERVAL - delta)
    _last_call_time[0] = time.time()


def categorize_batch(batch):
    """Returns dict {idx_str: {sectors, roles}} or None on failure."""
    prompt = _build_batch_prompt(batch)
    for attempt in range(3):
        _pace()
        status, raw, retry_after = _groq_call(prompt)
        if status == 429 or status == 413:
            wait = retry_after if retry_after else 30
            # Trust the Retry-After value — Groq tells us when we can retry.
            # No cap; if it's long, we wait long.
            wait = wait + 1
            print(f'  [rate-limit {status}] sleeping {wait:.1f}s…', flush=True)
            time.sleep(wait)
            # Reset pacing timer since we just slept long
            _last_call_time[0] = time.time()
            continue
        if status != 200:
            print(f'  [groq] HTTP {status}: {raw[:300]}', flush=True)
            if attempt == 0:
                time.sleep(2)
                continue
            return None
        try:
            obj = json.loads(raw)
            content = obj['choices'][0]['message']['content']
        except (KeyError, json.JSONDecodeError) as e:
            print(f'  [groq] envelope parse error: {e}', flush=True)
            if attempt == 0:
                continue
            return None
        parsed = _parse_groq_response(content)
        if parsed:
            return parsed
        print('  [groq] malformed JSON content, retrying…', flush=True)
    return None


# ── Sanitize categories ────────────────────────────────────────

def _clean_cats(sectors, roles):
    s = [c for c in sectors if c in VALID_SECTORS][:2]
    r = [c for c in roles if c in VALID_ROLES][:2]
    if not s:
        s = ['commercial']
    if not r:
        r = ['investment-firm']
    return s, r


def _existing_region(site):
    for c in site.get('categories', []):
        if c in VALID_REGIONS:
            return c
    return None


# ── Main pipeline ──────────────────────────────────────────────

def main():
    global _db, _crawl_cache, _cat_cache, _start_time, _interrupted
    _start_time = time.time()

    print(f'Loading {DB_FILE}…', flush=True)
    _db = json.loads(DB_FILE.read_text())
    sites = _db['sites']
    print(f'  {len(sites)} sites', flush=True)

    if CRAWL_CACHE.exists():
        _crawl_cache = json.loads(CRAWL_CACHE.read_text())
        print(f'  loaded crawl cache: {len(_crawl_cache)} hosts', flush=True)
    else:
        _crawl_cache = {}

    if CAT_CACHE.exists():
        _cat_cache = json.loads(CAT_CACHE.read_text())
        print(f'  loaded categorize cache: {len(_cat_cache)} hosts', flush=True)
    else:
        _cat_cache = {}

    # Snapshot original distribution
    from collections import Counter
    old_cats = Counter(c for s in sites for c in s.get('categories', []))

    # ── PHASE 1: Fetch all homepages (concurrent) ──
    print('\n[phase 1] fetching homepages…', flush=True)
    fetch_ok = sum(1 for v in _crawl_cache.values() if not v.get('failed'))
    fetch_fail = sum(1 for v in _crawl_cache.values() if v.get('failed'))
    todo = [s for s in sites if s['host'] not in _crawl_cache]
    print(f'  {len(todo)} need fetching '
          f'(cached OK: {fetch_ok}, cached FAIL: {fetch_fail})', flush=True)
    # Cap fetch phase at 5 min total — most legitimate fetches finish in 1-2 min,
    # the long tail is uncatchable hangs we'd rather skip.
    PHASE1_DEADLINE = 5 * 60

    save_every = 200
    last_save = time.time()

    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futures = {ex.submit(fetch_site, s): s for s in todo}
        completed = 0
        for fut in concurrent.futures.as_completed(futures):
            if _interrupted:
                # Cancel remaining
                for f in futures:
                    f.cancel()
                break
            try:
                host, ok, _ = fut.result()
            except Exception as e:
                fetch_fail += 1
                completed += 1
                continue
            if ok:
                fetch_ok += 1
            else:
                fetch_fail += 1
            completed += 1
            if completed % 100 == 0:
                elapsed = time.time() - _start_time
                print(
                    f'  [fetch] {completed}/{len(todo)} '
                    f'(OK total: {fetch_ok}, fail: {fetch_fail}) elapsed {elapsed:.0f}s',
                    flush=True,
                )
            if time.time() - last_save > 30:
                _save_all()
                last_save = time.time()
            if time.time() - _start_time > PHASE1_DEADLINE:
                print('  [phase 1] deadline hit (15min), stopping fetches', flush=True)
                # Cancel pending so executor exits. Do NOT set _interrupted
                # because we want phase 2 to proceed.
                for f in futures:
                    f.cancel()
                break
            if time.time() - _start_time > WALL_TIME_LIMIT:
                print('  [phase 1] wall-time limit hit, stopping fetches', flush=True)
                _interrupted = True
                break

    _save_all()
    print(f'[phase 1] done. OK={fetch_ok}, FAIL={fetch_fail}, cached={len(_crawl_cache)}', flush=True)

    if _interrupted:
        print('Interrupted; partial state saved.', flush=True)
        # Continue to phase 2 with whatever we have if not fully shut down

    # ── PHASE 2: Categorize via Groq in batches of 25 ──
    if _interrupted and time.time() - _start_time > WALL_TIME_LIMIT:
        print_summary(sites, old_cats, fetch_ok, fetch_fail)
        return

    # Build list of sites that have crawl text and aren't already categorized
    pending = []
    for s in sites:
        host = s['host']
        if host in _cat_cache:
            continue  # already done
        snippet = _crawl_cache.get(host)
        if not snippet or snippet.get('failed'):
            continue  # no fetched text → leave categories alone
        # Combine title + desc + body
        text = ' | '.join(filter(None, [snippet.get('title', ''), snippet.get('desc', ''), snippet.get('body', '')]))
        text = text.strip()
        if len(text) < 30:
            # too sparse to be useful → mark as default
            _cat_cache[host] = {'sectors': ['commercial'], 'roles': ['investment-firm']}
            continue
        pending.append((s, text))

    print(f'\n[phase 2] {len(pending)} sites to categorize via AI '
          f'({len(_cat_cache)} cached)', flush=True)
    total_batches = (len(pending) + BATCH_SIZE - 1) // BATCH_SIZE

    cat_ok = 0
    cat_fail = 0

    for batch_idx in range(0, len(pending), BATCH_SIZE):
        if _interrupted:
            break
        if time.time() - _start_time > WALL_TIME_LIMIT:
            print('  [phase 2] wall-time limit, stopping', flush=True)
            break

        batch_slice = pending[batch_idx:batch_idx + BATCH_SIZE]
        # Build (idx, host, text) tuples
        batch_tuples = [(i + 1, s['host'], text) for i, (s, text) in enumerate(batch_slice)]

        result = categorize_batch(batch_tuples)
        if not result:
            cat_fail += len(batch_slice)
            print(f'  [batch {batch_idx // BATCH_SIZE + 1}/{total_batches}] FAILED, skipping', flush=True)
            continue

        for i, (s, _) in enumerate(batch_slice):
            key = str(i + 1)
            host = s['host']
            entry = result.get(key)
            if not entry:
                cat_fail += 1
                continue
            sectors = entry.get('sectors', []) or []
            roles = entry.get('roles', []) or []
            if isinstance(sectors, str):
                sectors = [sectors]
            if isinstance(roles, str):
                roles = [roles]
            sectors, roles = _clean_cats(sectors, roles)
            _cat_cache[host] = {'sectors': sectors, 'roles': roles}

            # Apply to live DB site
            region = _existing_region(s)
            new_cats = sectors + roles
            if region:
                new_cats.append(region)
            s['categories'] = new_cats
            cat_ok += 1

        # Save after every batch
        _save_all()

        bn = batch_idx // BATCH_SIZE + 1
        if bn % 5 == 0 or bn == total_batches or bn <= 3:
            elapsed = time.time() - _start_time
            print(
                f'  [batch {bn}/{total_batches}] cumulative OK={cat_ok}, FAIL={cat_fail} '
                f'(elapsed {elapsed:.0f}s)',
                flush=True,
            )

    # Apply cached categorizations to ALL sites (in case we have cache from prior runs)
    print('\n[merge] applying cached categorizations…', flush=True)
    applied = 0
    for s in sites:
        host = s['host']
        cached = _cat_cache.get(host)
        if not cached:
            continue
        region = _existing_region(s)
        sectors, roles = _clean_cats(cached.get('sectors', []), cached.get('roles', []))
        new_cats = sectors + roles
        if region:
            new_cats.append(region)
        if s.get('categories') != new_cats:
            s['categories'] = new_cats
            applied += 1
    print(f'  applied {applied} new categorizations', flush=True)

    _save_all()
    print_summary(sites, old_cats, fetch_ok, fetch_fail)


def print_summary(sites, old_cats, fetch_ok, fetch_fail):
    from collections import Counter
    elapsed = time.time() - _start_time

    new_cats = Counter(c for s in sites for c in s.get('categories', []))
    sectors_order = ['residential', 'commercial', 'industrial', 'hospitality',
                     'healthcare-real-estate', 'land-development', 'data-center-infra',
                     'agriculture-rural']
    roles_order = ['reit', 'private-equity-fund', 'investment-firm', 'property-management',
                   'brokerage', 'development-construction', 'architecture-design', 'proptech']
    regions_order = ['real-estate-japan', 'real-estate-europe',
                     'real-estate-asia-pacific', 'real-estate-americas']

    print('\n' + '=' * 60, flush=True)
    print('SUMMARY', flush=True)
    print('=' * 60, flush=True)
    print(f'Sites total:        {len(sites)}', flush=True)
    print(f'Fetched OK:         {fetch_ok}', flush=True)
    print(f'Fetch failed:       {fetch_fail}', flush=True)
    print(f'Crawl cache size:   {len(_crawl_cache)}', flush=True)
    print(f'Cat cache size:     {len(_cat_cache)}', flush=True)
    print(f'Elapsed:            {elapsed:.1f}s ({elapsed / 60:.1f}m)', flush=True)
    print('', flush=True)

    def show(label, keys):
        print(label, flush=True)
        for k in keys:
            old = old_cats.get(k, 0)
            new = new_cats.get(k, 0)
            delta = new - old
            sign = '+' if delta >= 0 else ''
            print(f'  {k:30s} old={old:5d}  new={new:5d}  ({sign}{delta})', flush=True)

    show('SECTORS:', sectors_order)
    show('ROLES:', roles_order)
    show('REGIONS:', regions_order)


if __name__ == '__main__':
    main()
