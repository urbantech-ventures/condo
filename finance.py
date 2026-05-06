"""
finance.py — Financial data module for .condo

Multi-provider financial data:
  - Yahoo Finance (global, free, no API key)
  - J-Quants (JPX official, Japanese listed stocks)
  - gBizINFO (METI, Japanese SMB business indicators)
  - Corporate Number API (NTA 法人番号, entity lookup)
  - EDINET (FSA, financial statements for listed filers)
"""

import json
import os
import time
import urllib.request
import urllib.parse
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# ── Provider Configuration ────────────────────────────────────
# API keys are read from environment or a .env file next to this script.

_ENV_FILE = Path(__file__).parent / '.env'
_env_loaded = False

def _load_env():
    """Load .env file once (KEY=VALUE lines)."""
    global _env_loaded
    if _env_loaded:
        return
    _env_loaded = True
    if _ENV_FILE.exists():
        for line in _ENV_FILE.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip())

def _env(key, default=''):
    _load_env()
    return os.environ.get(key, default)


# Yahoo Finance (free, no key)
YAHOO_SEARCH = 'https://query2.finance.yahoo.com/v1/finance/search'
YAHOO_CHART = 'https://query2.finance.yahoo.com/v8/finance/chart'
YAHOO_QUOTE = 'https://query2.finance.yahoo.com/v7/finance/quote'

# J-Quants (JPX)
JQUANTS_BASE = 'https://api.jquants.com/v1'

# gBizINFO (METI)
GBIZ_BASE = 'https://info.gbiz.go.jp/hojin/v1'

# Corporate Number (NTA)
CORPNUM_BASE = 'https://api.houjin-bangou.nta.go.jp/4'

# EDINET (FSA)
EDINET_BASE = 'https://api.edinet-fsa.go.jp/api/v2'


HEADERS = {'User-Agent': 'condo/1.0'}

# In-memory cache: {key: (timestamp, data)}
_cache = {}
CACHE_TTL = 300        # 5 minutes for quotes/search
CACHE_TTL_LONG = 3600  # 1 hour for SMB/corporate data (changes rarely)

def _cached(key, fn, ttl=None):
    """Return cached result or call fn and cache it."""
    if ttl is None:
        ttl = CACHE_TTL
    now = time.time()
    if key in _cache:
        ts, data = _cache[key]
        if now - ts < ttl:
            return data
    data = fn()
    _cache[key] = (now, data)
    return data


def search_ticker(query, max_results=5):
    """Search Yahoo Finance for tickers matching a query."""
    return _cached(f'search:{query}:{max_results}', lambda: _search_ticker(query, max_results))

def _search_ticker(query, max_results=5):
    try:
        params = urllib.parse.urlencode({
            'q': query,
            'quotesCount': max_results,
            'newsCount': 0,
            'listsCount': 0,
        })
        req = urllib.request.Request(f'{YAHOO_SEARCH}?{params}', headers=HEADERS)
        resp = urllib.request.urlopen(req, timeout=10)
        data = json.loads(resp.read())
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
    except Exception as e:
        print(f'[FINANCE] Search failed: {e}', flush=True)
        return []


def get_quote(symbol):
    """Get current quote data for a ticker via chart endpoint metadata."""
    return _cached(f'quote:{symbol}', lambda: _get_quote(symbol))

def _get_quote(symbol):
    try:
        params = urllib.parse.urlencode({
            'range': '5d',
            'interval': '1d',
            'includePrePost': 'false',
        })
        req = urllib.request.Request(f'{YAHOO_CHART}/{symbol}?{params}', headers=HEADERS)
        resp = urllib.request.urlopen(req, timeout=10)
        data = json.loads(resp.read())
        result = data.get('chart', {}).get('result', [{}])[0]
        meta = result.get('meta', {})
        closes = result.get('indicators', {}).get('quote', [{}])[0].get('close', [])
        volumes = result.get('indicators', {}).get('quote', [{}])[0].get('volume', [])

        price = meta.get('regularMarketPrice', 0)
        prev_close = meta.get('chartPreviousClose', meta.get('previousClose', 0))
        change = price - prev_close if prev_close else 0
        change_pct = (change / prev_close * 100) if prev_close else 0

        # Get 52-week range from 1y chart
        high52 = meta.get('fiftyTwoWeekHigh', 0)
        low52 = meta.get('fiftyTwoWeekLow', 0)

        return {
            'symbol': meta.get('symbol', symbol),
            'name': meta.get('shortName', meta.get('longName', symbol)),
            'price': round(price, 2),
            'change': round(change, 2),
            'changePct': round(change_pct, 2),
            'volume': volumes[-1] if volumes and volumes[-1] else 0,
            'marketCap': 0,  # not available via chart
            'pe': 0,
            'eps': 0,
            'high52': high52,
            'low52': low52,
            'avgVolume': 0,
            'exchange': meta.get('exchangeName', ''),
            'sector': '',
            'industry': '',
            'currency': meta.get('currency', 'USD'),
        }
    except Exception as e:
        print(f'[FINANCE] Quote failed for {symbol}: {e}', flush=True)
        return None


def get_chart(symbol, period='6mo', interval='1d'):
    """Get price history for a ticker."""
    return _cached(f'chart:{symbol}:{period}:{interval}', lambda: _get_chart(symbol, period, interval))

def _get_chart(symbol, period='6mo', interval='1d'):
    try:
        params = urllib.parse.urlencode({
            'range': period,
            'interval': interval,
            'includePrePost': 'false',
        })
        req = urllib.request.Request(f'{YAHOO_CHART}/{symbol}?{params}', headers=HEADERS)
        resp = urllib.request.urlopen(req, timeout=10)
        data = json.loads(resp.read())
        result = data.get('chart', {}).get('result', [{}])[0]
        timestamps = result.get('timestamp', [])
        closes = result.get('indicators', {}).get('quote', [{}])[0].get('close', [])
        volumes = result.get('indicators', {}).get('quote', [{}])[0].get('volume', [])
        points = []
        for i, ts in enumerate(timestamps):
            if i < len(closes) and closes[i] is not None:
                points.append({
                    't': ts,
                    'c': round(closes[i], 2),
                    'v': volumes[i] if i < len(volumes) and volumes[i] else 0,
                })
        return points
    except Exception as e:
        print(f'[FINANCE] Chart failed for {symbol}: {e}', flush=True)
        return []


def get_multi_quotes(symbols):
    """Get quotes for multiple tickers."""
    results = []
    for sym in symbols[:10]:
        q = get_quote(sym)
        if q:
            results.append(q)
    return results


def find_rising(quotes, threshold=10):
    """Identify rising stocks from a list of quotes.
    Returns quotes with >threshold% gain from 52-week low."""
    rising = []
    for q in quotes:
        low = q.get('low52', 0)
        price = q.get('price', 0)
        if low > 0 and price > 0:
            gain = ((price - low) / low) * 100
            q['gainFrom52Low'] = round(gain, 1)
            if gain >= threshold:
                rising.append(q)
    rising.sort(key=lambda x: x.get('gainFrom52Low', 0), reverse=True)
    return rising


def compare_tickers(symbols):
    """Compare multiple tickers: quotes + 6mo charts for overlay."""
    quotes = get_multi_quotes(symbols)
    charts = {}
    for sym in symbols[:5]:  # limit to 5 for performance
        charts[sym] = get_chart(sym, period='6mo', interval='1d')
    return {'quotes': quotes, 'charts': charts}


# ══════════════════════════════════════════════════════════════
# J-Quants — JPX Official API (Japanese listed stocks)
# ══════════════════════════════════════════════════════════════
# Free tier: 12-week delayed data. Set JQUANTS_EMAIL + JQUANTS_PASSWORD
# in .env to authenticate. Tokens are auto-refreshed.

_jquants_id_token = None
_jquants_id_token_expiry = 0

def _jquants_configured():
    return bool(_env('JQUANTS_EMAIL') and _env('JQUANTS_PASSWORD'))

def _jquants_auth():
    """Get a valid J-Quants ID token, refreshing if needed."""
    global _jquants_id_token, _jquants_id_token_expiry
    now = time.time()
    if _jquants_id_token and now < _jquants_id_token_expiry:
        return _jquants_id_token

    # Step 1: Get refresh token
    body = json.dumps({
        'mailaddress': _env('JQUANTS_EMAIL'),
        'password': _env('JQUANTS_PASSWORD'),
    }).encode()
    req = urllib.request.Request(
        f'{JQUANTS_BASE}/token/auth_user',
        data=body,
        headers={**HEADERS, 'Content-Type': 'application/json'},
    )
    try:
        resp = urllib.request.urlopen(req, timeout=15)
        refresh_token = json.loads(resp.read()).get('refreshToken', '')
    except Exception as e:
        print(f'[JQUANTS] Auth failed: {e}', flush=True)
        return None

    # Step 2: Exchange for ID token
    req2 = urllib.request.Request(
        f'{JQUANTS_BASE}/token/auth_refresh?refreshtoken={refresh_token}',
        headers=HEADERS,
    )
    try:
        resp2 = urllib.request.urlopen(req2, timeout=15)
        _jquants_id_token = json.loads(resp2.read()).get('idToken', '')
        _jquants_id_token_expiry = now + 82800  # 23 hours
        return _jquants_id_token
    except Exception as e:
        print(f'[JQUANTS] Token refresh failed: {e}', flush=True)
        return None


def _jquants_get(path, params=None):
    """Make authenticated GET to J-Quants API."""
    token = _jquants_auth()
    if not token:
        return None
    qs = f'?{urllib.parse.urlencode(params)}' if params else ''
    req = urllib.request.Request(
        f'{JQUANTS_BASE}{path}{qs}',
        headers={**HEADERS, 'Authorization': f'Bearer {token}'},
    )
    try:
        resp = urllib.request.urlopen(req, timeout=15)
        return json.loads(resp.read())
    except Exception as e:
        print(f'[JQUANTS] GET {path} failed: {e}', flush=True)
        return None


def jquants_search(query, max_results=10):
    """Search J-Quants listed info for Japanese stocks by name or code."""
    def _fetch():
        data = _jquants_get('/listed/info')
        if not data:
            return []
        q_lower = query.lower()
        matches = []
        for item in data.get('info', []):
            name = item.get('CompanyName', '')
            name_en = item.get('CompanyNameEnglish', '')
            code = item.get('Code', '')
            if (q_lower in name.lower() or q_lower in name_en.lower()
                    or q_lower in code):
                matches.append({
                    'code': code,
                    'name': name,
                    'name_en': name_en,
                    'sector17': item.get('Sector17CodeName', ''),
                    'sector33': item.get('Sector33CodeName', ''),
                    'market': item.get('MarketCodeName', ''),
                    'scale': item.get('ScaleCategory', ''),
                    'provider': 'jquants',
                })
                if len(matches) >= max_results:
                    break
        return matches
    return _cached(f'jq:search:{query}:{max_results}', _fetch, CACHE_TTL_LONG)


def jquants_quote(code):
    """Get latest daily quote for a Japanese stock code (e.g. '7203')."""
    def _fetch():
        # Ensure 5-digit code (J-Quants uses 5-digit with trailing 0)
        c = code.strip()
        if len(c) == 4:
            c += '0'
        data = _jquants_get('/prices/daily_quotes', {'code': c, 'pagination_key': ''})
        if not data or not data.get('daily_quotes'):
            return None
        # Get most recent entry
        quotes = sorted(data['daily_quotes'], key=lambda x: x.get('Date', ''), reverse=True)
        q = quotes[0]
        prev_close = q.get('PreviousClose', 0) or 0
        close = q.get('Close', 0) or 0
        change = close - prev_close if prev_close else 0
        change_pct = (change / prev_close * 100) if prev_close else 0
        return {
            'code': q.get('Code', code),
            'date': q.get('Date', ''),
            'open': q.get('Open', 0),
            'high': q.get('High', 0),
            'low': q.get('Low', 0),
            'close': close,
            'volume': q.get('Volume', 0),
            'turnover': q.get('TurnoverValue', 0),
            'change': round(change, 2),
            'changePct': round(change_pct, 2),
            'adjustmentClose': q.get('AdjustmentClose', 0),
            'currency': 'JPY',
            'provider': 'jquants',
        }
    return _cached(f'jq:quote:{code}', _fetch)


def jquants_financials(code):
    """Get financial statements for a Japanese stock code."""
    def _fetch():
        c = code.strip()
        if len(c) == 4:
            c += '0'
        data = _jquants_get('/fins/statements', {'code': c})
        if not data or not data.get('statements'):
            return []
        results = []
        for s in data['statements'][-4:]:  # last 4 periods
            results.append({
                'code': s.get('LocalCode', code),
                'date': s.get('DisclosedDate', ''),
                'period': s.get('TypeOfCurrentPeriod', ''),
                'revenue': s.get('NetSales', 0),
                'operatingProfit': s.get('OperatingProfit', 0),
                'ordinaryProfit': s.get('OrdinaryProfit', 0),
                'netIncome': s.get('Profit', 0),
                'eps': s.get('EarningsPerShare', 0),
                'bps': s.get('BookValuePerShare', 0),
                'totalAssets': s.get('TotalAssets', 0),
                'equity': s.get('Equity', 0),
                'equityRatio': s.get('EquityToAssetRatio', 0),
                'roe': s.get('ReturnOnEquity', 0),
                'currency': 'JPY',
                'provider': 'jquants',
            })
        return results
    return _cached(f'jq:fins:{code}', _fetch, CACHE_TTL_LONG)


# ══════════════════════════════════════════════════════════════
# gBizINFO — METI (Japanese SMB Business Indicators)
# ══════════════════════════════════════════════════════════════
# Free API. Set GBIZ_API_TOKEN in .env.
# Covers ~4-5M corporations: employees, capital, industry, subsidies.

def _gbiz_configured():
    return bool(_env('GBIZ_API_TOKEN'))

def _gbiz_get(path, params=None):
    """Make authenticated GET to gBizINFO API."""
    token = _env('GBIZ_API_TOKEN')
    if not token:
        return None
    qs = f'?{urllib.parse.urlencode(params)}' if params else ''
    req = urllib.request.Request(
        f'{GBIZ_BASE}{path}{qs}',
        headers={**HEADERS, 'X-hojinInfo-api-token': token, 'Accept': 'application/json'},
    )
    try:
        resp = urllib.request.urlopen(req, timeout=15)
        return json.loads(resp.read())
    except Exception as e:
        print(f'[GBIZ] GET {path} failed: {e}', flush=True)
        return None


def gbiz_search(query, max_results=10):
    """Search gBizINFO for companies by name."""
    def _fetch():
        data = _gbiz_get('/hojin', {
            'name': query,
            'page': 1,
            'limit': max_results,
        })
        if not data or not data.get('hojin-infos'):
            return []
        results = []
        for h in data['hojin-infos']:
            results.append(_gbiz_normalize(h))
        return results
    return _cached(f'gbiz:search:{query}:{max_results}', _fetch, CACHE_TTL_LONG)


def gbiz_by_corporate_number(corp_number):
    """Look up a company by corporate number (法人番号) in gBizINFO."""
    def _fetch():
        data = _gbiz_get(f'/hojin/{corp_number}')
        if not data or not data.get('hojin-infos'):
            return None
        return _gbiz_normalize(data['hojin-infos'][0])
    return _cached(f'gbiz:corp:{corp_number}', _fetch, CACHE_TTL_LONG)


def _gbiz_normalize(h):
    """Normalize a gBizINFO hojin-info record into a clean dict."""
    return {
        'corporateNumber': h.get('corporate_number', ''),
        'name': h.get('name', ''),
        'nameKana': h.get('kana', ''),
        'nameEn': h.get('name_en', ''),
        'location': h.get('location', ''),
        'postalCode': h.get('postal_code', ''),
        'status': h.get('status', ''),
        'capital': h.get('capital_stock', 0),
        'employeeTotal': h.get('employee_number', 0),
        'representativeName': h.get('representative_name', ''),
        'representativePosition': h.get('representative_position', ''),
        'companyUrl': h.get('company_url', ''),
        'dateOfEstablishment': h.get('date_of_establishment', ''),
        'businessSummary': h.get('business_summary', ''),
        'businessItems': h.get('business_items', []),
        'industry': h.get('sector', ''),
        'closingMonth': h.get('close_cause', ''),
        # Supplemental data
        'subsidies': [s.get('title', '') for s in h.get('subsidy', [])[:5]],
        'certifications': [c.get('title', '') for c in h.get('certification', [])[:5]],
        'patents': h.get('patent_count', 0),
        'procurement': [p.get('title', '') for p in h.get('procurement', [])[:5]],
        'provider': 'gbiz',
    }


# ══════════════════════════════════════════════════════════════
# Corporate Number API (NTA 法人番号)
# ══════════════════════════════════════════════════════════════
# Free API. Set CORPNUM_APP_ID in .env.
# Universal key linking gBizINFO, EDINET, and e-Stat.

def _corpnum_configured():
    return bool(_env('CORPNUM_APP_ID'))

def corpnum_search(query, max_results=10):
    """Search NTA Corporate Number API by company name."""
    def _fetch():
        app_id = _env('CORPNUM_APP_ID')
        if not app_id:
            return []
        params = urllib.parse.urlencode({
            'id': app_id,
            'name': query,
            'type': 12,  # JSON response
            'mode': 2,   # partial match
            'kind': '01',  # national and local public entities + corporations
        })
        req = urllib.request.Request(
            f'{CORPNUM_BASE}/name?{params}',
            headers=HEADERS,
        )
        try:
            resp = urllib.request.urlopen(req, timeout=15)
            data = json.loads(resp.read())
        except Exception as e:
            print(f'[CORPNUM] Search failed: {e}', flush=True)
            return []

        corps = data.get('corporations', [])
        results = []
        for c in corps[:max_results]:
            results.append({
                'corporateNumber': c.get('corporateNumber', ''),
                'name': c.get('name', ''),
                'nameKana': c.get('furigana', ''),
                'prefecture': c.get('prefectureName', ''),
                'city': c.get('cityName', ''),
                'address': c.get('streetNumber', ''),
                'kind': c.get('kind', ''),  # 101=national, 201=local, 301=corp, 401=other
                'updateDate': c.get('updateDate', ''),
                'changeDate': c.get('changeDate', ''),
                'assignmentDate': c.get('assignmentDate', ''),
                'provider': 'corpnum',
            })
        return results
    return _cached(f'corpnum:search:{query}:{max_results}', _fetch, CACHE_TTL_LONG)


def corpnum_lookup(corporate_number):
    """Look up entity by exact corporate number."""
    def _fetch():
        app_id = _env('CORPNUM_APP_ID')
        if not app_id:
            return None
        params = urllib.parse.urlencode({
            'id': app_id,
            'number': corporate_number,
            'type': 12,
        })
        req = urllib.request.Request(
            f'{CORPNUM_BASE}/num?{params}',
            headers=HEADERS,
        )
        try:
            resp = urllib.request.urlopen(req, timeout=15)
            data = json.loads(resp.read())
        except Exception as e:
            print(f'[CORPNUM] Lookup failed: {e}', flush=True)
            return None

        corps = data.get('corporations', [])
        if not corps:
            return None
        c = corps[0]
        return {
            'corporateNumber': c.get('corporateNumber', ''),
            'name': c.get('name', ''),
            'nameKana': c.get('furigana', ''),
            'prefecture': c.get('prefectureName', ''),
            'city': c.get('cityName', ''),
            'address': c.get('streetNumber', ''),
            'kind': c.get('kind', ''),
            'updateDate': c.get('updateDate', ''),
            'provider': 'corpnum',
        }
    return _cached(f'corpnum:num:{corporate_number}', _fetch, CACHE_TTL_LONG)


# ══════════════════════════════════════════════════════════════
# EDINET — FSA Financial Statements
# ══════════════════════════════════════════════════════════════
# Free API. Set EDINET_API_KEY in .env.
# Full XBRL financial statements for ~5,000 listed filers.

def _edinet_configured():
    return bool(_env('EDINET_API_KEY'))

def edinet_search_filings(date_str=None, doc_type='120'):
    """Search EDINET for filings on a given date.
    doc_type: '120'=annual securities report, '140'=quarterly report."""
    def _fetch():
        api_key = _env('EDINET_API_KEY')
        if not api_key:
            return []
        if not date_str:
            # Default to today
            d = datetime.now(timezone.utc).strftime('%Y-%m-%d')
        else:
            d = date_str
        params = urllib.parse.urlencode({
            'date': d,
            'type': 2,  # include metadata
            'Subscription-Key': api_key,
        })
        req = urllib.request.Request(
            f'{EDINET_BASE}/documents.json?{params}',
            headers=HEADERS,
        )
        try:
            resp = urllib.request.urlopen(req, timeout=20)
            data = json.loads(resp.read())
        except Exception as e:
            print(f'[EDINET] Search failed: {e}', flush=True)
            return []

        results = []
        for doc in data.get('results', []):
            if doc_type and doc.get('docTypeCode') != doc_type:
                continue
            results.append({
                'docId': doc.get('docID', ''),
                'edinetCode': doc.get('edinetCode', ''),
                'secCode': doc.get('secCode', ''),
                'filerName': doc.get('filerName', ''),
                'fundCode': doc.get('fundCode', ''),
                'docTypeCode': doc.get('docTypeCode', ''),
                'docDescription': doc.get('docDescription', ''),
                'submitDateTime': doc.get('submitDateTime', ''),
                'periodStart': doc.get('periodStart', ''),
                'periodEnd': doc.get('periodEnd', ''),
                'provider': 'edinet',
            })
        return results
    return _cached(f'edinet:filings:{date_str}:{doc_type}', _fetch, CACHE_TTL_LONG)


def edinet_company_filings(edinet_code):
    """Get recent filings for a specific company by EDINET code."""
    def _fetch():
        api_key = _env('EDINET_API_KEY')
        if not api_key:
            return []
        # Search last 30 days
        results = []
        from datetime import timedelta
        now = datetime.now(timezone.utc)
        for i in range(30):
            d = (now - timedelta(days=i)).strftime('%Y-%m-%d')
            day_filings = edinet_search_filings(d, doc_type=None)
            for f in day_filings:
                if f.get('edinetCode') == edinet_code:
                    results.append(f)
            if len(results) >= 10:
                break
        return results[:10]
    return _cached(f'edinet:company:{edinet_code}', _fetch, CACHE_TTL_LONG)


# ══════════════════════════════════════════════════════════════
# Unified Multi-Provider Interface
# ══════════════════════════════════════════════════════════════

def providers_status():
    """Return which providers are configured and available."""
    return {
        'yahoo': True,  # always available (no key needed)
        'jquants': _jquants_configured(),
        'gbiz': _gbiz_configured(),
        'corpnum': _corpnum_configured(),
        'edinet': _edinet_configured(),
    }


def unified_search(query, max_results=10, providers=None):
    """Search across all configured providers in parallel.
    Returns results grouped by provider."""
    status = providers_status()
    if providers:
        status = {k: v for k, v in status.items() if k in providers}

    results = {'yahoo': [], 'jquants': [], 'gbiz': [], 'corpnum': []}

    with ThreadPoolExecutor(max_workers=4) as ex:
        futures = {}
        if status.get('yahoo'):
            futures['yahoo'] = ex.submit(search_ticker, query, max_results)
        if status.get('jquants'):
            futures['jquants'] = ex.submit(jquants_search, query, max_results)
        if status.get('gbiz'):
            futures['gbiz'] = ex.submit(gbiz_search, query, max_results)
        if status.get('corpnum'):
            futures['corpnum'] = ex.submit(corpnum_search, query, max_results)

        for provider, future in futures.items():
            try:
                results[provider] = future.result(timeout=20)
            except Exception as e:
                print(f'[FINANCE] {provider} search failed: {e}', flush=True)
                results[provider] = []

    return results


def company_profile(identifier, provider=None):
    """Get a comprehensive company profile from all available sources.
    identifier: stock code, corporate number, or company name.
    Tries to cross-reference across providers."""
    profile = {
        'identifier': identifier,
        'yahoo': None,
        'jquants': None,
        'gbiz': None,
        'corpnum': None,
        'edinet': None,
    }

    # If it looks like a Japanese stock code (4-5 digits)
    is_jp_code = identifier.strip().isdigit() and len(identifier.strip()) in (4, 5)
    # If it looks like a corporate number (13 digits)
    is_corp_num = identifier.strip().isdigit() and len(identifier.strip()) == 13

    with ThreadPoolExecutor(max_workers=5) as ex:
        futures = {}

        if is_corp_num:
            if _corpnum_configured():
                futures['corpnum'] = ex.submit(corpnum_lookup, identifier)
            if _gbiz_configured():
                futures['gbiz'] = ex.submit(gbiz_by_corporate_number, identifier)
        elif is_jp_code:
            if _jquants_configured():
                futures['jquants_quote'] = ex.submit(jquants_quote, identifier)
                futures['jquants_fins'] = ex.submit(jquants_financials, identifier)
            # Also try Yahoo with .T suffix
            futures['yahoo'] = ex.submit(get_quote, f'{identifier}.T')
        else:
            # Name search — try Yahoo ticker search + gBizINFO
            futures['yahoo_search'] = ex.submit(search_ticker, identifier, 1)
            if _gbiz_configured():
                futures['gbiz'] = ex.submit(gbiz_search, identifier, 1)
            if _corpnum_configured():
                futures['corpnum'] = ex.submit(corpnum_search, identifier, 1)

        for key, future in futures.items():
            try:
                result = future.result(timeout=20)
                if key == 'yahoo_search' and result:
                    profile['yahoo'] = get_quote(result[0]['symbol'])
                elif key == 'jquants_quote':
                    profile['jquants'] = result
                elif key == 'jquants_fins':
                    profile['jquants_financials'] = result
                elif key == 'corpnum' and isinstance(result, list) and result:
                    profile['corpnum'] = result[0]
                elif key == 'gbiz' and isinstance(result, list) and result:
                    profile['gbiz'] = result[0]
                else:
                    base_key = key.split('_')[0] if '_' in key else key
                    if base_key in profile:
                        profile[base_key] = result
            except Exception as e:
                print(f'[FINANCE] Profile {key} failed: {e}', flush=True)

    return profile


# ── Standalone test ───────────────────────────────────────────

if __name__ == '__main__':
    import sys
    if len(sys.argv) > 1:
        cmd = sys.argv[1]

        if cmd == 'status':
            print('Provider status:')
            for k, v in providers_status().items():
                print(f'  {k}: {"✓" if v else "✗"}')

        elif cmd == 'search' and len(sys.argv) > 2:
            query = ' '.join(sys.argv[2:])
            print(f'Unified search: {query}')
            results = unified_search(query)
            for provider, items in results.items():
                if items:
                    print(f'\n  [{provider}]')
                    for r in items:
                        name = r.get('name', r.get('name_en', ''))
                        code = r.get('symbol', r.get('code', r.get('corporateNumber', '')))
                        print(f'    {code} — {name}')

        elif cmd == 'profile' and len(sys.argv) > 2:
            ident = sys.argv[2]
            print(f'Company profile: {ident}')
            p = company_profile(ident)
            for k, v in p.items():
                if v:
                    print(f'\n  [{k}]')
                    if isinstance(v, dict):
                        for dk, dv in v.items():
                            if dv:
                                print(f'    {dk}: {dv}')
                    elif isinstance(v, list):
                        for item in v[:3]:
                            print(f'    {item}')

        elif cmd == 'yahoo' and len(sys.argv) > 2:
            query = ' '.join(sys.argv[2:])
            print(f'Yahoo search: {query}')
            results = search_ticker(query)
            for r in results:
                print(f'  {r["symbol"]} — {r["name"]} ({r["type"]}, {r["exchange"]})')
                q = get_quote(r['symbol'])
                if q:
                    print(f'    ${q["price"]} ({q["changePct"]:+.2f}%)')

        elif cmd == 'jquants' and len(sys.argv) > 2:
            query = ' '.join(sys.argv[2:])
            if query.isdigit():
                print(f'J-Quants quote: {query}')
                q = jquants_quote(query)
                if q:
                    for k, v in q.items():
                        print(f'  {k}: {v}')
                fins = jquants_financials(query)
                if fins:
                    print(f'\n  Financial statements ({len(fins)} periods):')
                    for f in fins:
                        print(f'    {f["date"]}: rev={f["revenue"]:,} op={f["operatingProfit"]:,}')
            else:
                print(f'J-Quants search: {query}')
                results = jquants_search(query)
                for r in results:
                    print(f'  {r["code"]} — {r["name"]} ({r["name_en"]}) [{r["market"]}]')

        elif cmd == 'gbiz' and len(sys.argv) > 2:
            query = ' '.join(sys.argv[2:])
            print(f'gBizINFO search: {query}')
            results = gbiz_search(query)
            for r in results:
                emp = r.get('employeeTotal', 0)
                cap = r.get('capital', 0)
                print(f'  {r["corporateNumber"]} — {r["name"]}')
                print(f'    employees={emp} capital=¥{cap:,} industry={r.get("industry","")}')

        elif cmd == 'corpnum' and len(sys.argv) > 2:
            query = sys.argv[2]
            if query.isdigit() and len(query) == 13:
                print(f'Corporate Number lookup: {query}')
                r = corpnum_lookup(query)
                if r:
                    for k, v in r.items():
                        print(f'  {k}: {v}')
            else:
                query = ' '.join(sys.argv[2:])
                print(f'Corporate Number search: {query}')
                results = corpnum_search(query)
                for r in results:
                    print(f'  {r["corporateNumber"]} — {r["name"]} ({r["prefecture"]}{r["city"]})')

        else:
            print('Usage:')
            print('  python3 finance.py status')
            print('  python3 finance.py search <query>')
            print('  python3 finance.py profile <code|corp_number|name>')
            print('  python3 finance.py yahoo <query>')
            print('  python3 finance.py jquants <code|query>')
            print('  python3 finance.py gbiz <query>')
            print('  python3 finance.py corpnum <number|query>')
    else:
        print('Usage: python3 finance.py <command> [args]')
        print('Commands: status, search, profile, yahoo, jquants, gbiz, corpnum')
