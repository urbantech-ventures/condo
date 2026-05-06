
# .condo API

The .condo console at `http://localhost:8787` exposes a JSON API used by the
admin panel, the public pages (terminal, profile, register), the injected
JavaScript on YaCy's search pages, and the native clients.

All JSON endpoints respond with `Access-Control-Allow-Credentials: true` and
`Access-Control-Allow-Origin` set to the request `Origin` if it is `localhost`,
an RFC1918 LAN IP, or listed in `CONDO_ALLOWED_ORIGINS`. See
[Setup → Extra CORS origins](setup.md).

Endpoints requiring authentication look for the `session` cookie. Endpoints
marked **admin** additionally require `role == 'admin'`.

## Directory

### `GET /api/directory`

Returns all registered domains with computed scores.

**Parameters:**

| Name | Type | Description |
|------|------|-------------|
| `q` | string | Keyword query (AND logic across terms) |
| `category` | string | Comma-separated category slugs (AND logic) |
| `pin` | string | Comma-separated hostnames to pin for comparison |

**Response:**

```json
{
  "directory": [
    {
      "hostname": "example.com",
      "title": "Example",
      "url": "https://example.com",
      "pages": 1,
      "keywords": ["docs", "guide"],
      "categories": ["documentation"],
      "cat_scores": {"documentation": 3.6, "tools": 0.0},
      "rating": 3.6,
      "query_score": 2.5,
      "pinned": false,
      "match_pct": 30,
      "match_per_pin": {"docs.example.com": 30},
      "best_match": 1
    }
  ]
}
```

`query_score`, `pinned`, `match_pct`, `match_per_pin`, `best_match` only appear
when the relevant params are used.

### `GET /api/search`

Same as `/api/directory` but returns a flatter shape used by the desktop
client and the simple `/search` page.

| Name | Type | Description |
|------|------|-------------|
| `q` | string | Free-text query |
| `category` | string | Single category slug |

## Sites

| Endpoint | Method | Auth | Body | Purpose |
|----------|--------|------|------|---------|
| `/api/sites` | GET | none | --- | Full `sites.json` (sites + categories) |
| `/api/sites/add` | POST | session | site object | Append a site, submit to YaCy |
| `/api/sites/update` | POST | session | `{index, site}` | Replace site at index |
| `/api/sites/delete` | POST | session | `{index}` | Delete site at index |

## Categories

| Endpoint | Method | Auth | Body | Purpose |
|----------|--------|------|------|---------|
| `/api/categories` | GET | none | --- | Full categories dict (slug → object) |
| `/api/categories/add` | POST | session | `{slug, description, keywords}` | Add or update |
| `/api/categories/delete` | POST | session | `{slug}` | Delete |
| `/api/categories/realestate-db` | GET | none | --- | Curated real-estate seed categories |
| `/api/user/categories` | GET | session | --- | Current user's custom categories |
| `/api/user/categories/save` | POST | session | `{name, keywords}` | Save user category |
| `/api/user/categories/update` | POST | session | `{id, name, keywords}` | Update |
| `/api/user/categories/delete` | POST | session | `{id}` | Delete |

## Crawling

| Endpoint | Method | Body | Purpose |
|----------|--------|------|---------|
| `/api/crawl-all` | GET | --- | Resubmit every site to YaCy |
| `/api/crawl` | POST | `{url, depth}` | Submit one URL |
| `/api/crawl-status` | GET | --- | Active crawl jobs in YaCy |
| `/api/crawl-stop` | POST | --- | Terminate all active crawls |

## Discovery (admin)

All discovery endpoints require `role == 'admin'`.

| Endpoint | Method | Body | Purpose |
|----------|--------|------|---------|
| `/api/discovery/status` | GET | --- | Pipeline counts (Solr hosts, queue, cap) |
| `/api/discovery/seed` | POST | `{url, depth}` | Submit seed URL for deep crawl (depth 1-5) |
| `/api/discovery/run` | POST | --- | Force one `run_discovery_cycle()` |
| `/api/discovery/batch` | POST | --- | Force one `run_batch_cycle()` |
| `/api/discover/auto` | POST | see below | Full automated pipeline (UI button) |
| `/api/discover/search` | POST | `{keywords, max_results}` | YaCy P2P search only |
| `/api/discover/import` | POST | `{urls, sites, category, keywords, depth, use_peers}` | Import + crawl |
| `/api/discover/sync` | POST | `{keywords, count}` | Pull peer index into local cache |
| `/api/discover/translate` | POST | `{category, keywords}` | AI translate one category |
| `/api/discover/save-translations` | POST | `{category, translations}` | Persist reviewed translations |
| `/api/discover/ai-keywords` | POST | `{category, keywords}` | Suggest 20 more keywords (Groq) |
| `/api/discover/status` | GET | `?category=...` | Queue + crawl status for a category |

`/api/discover/auto` body:

```json
{
  "category": "renewable-energy",
  "keywords": ["solar", "wind", "battery"],
  "max_sites": 500,
  "sources": ["wikidata", "yacy", "realestate"]
}
```

Response includes `category`, `seed_keywords`, `ai_keywords`, `all_keywords`,
`sites_found`, `sites_added`, `sources_used`, `source_counts`, and current
`translations`.

### Staging (admin-only manual approval queue)

| Endpoint | Method | Body | Purpose |
|----------|--------|------|---------|
| `/api/staging` | GET | --- | List staged sites pending review |
| `/api/staging/add` | POST | `{url}` | Stage one URL (background analysis) |
| `/api/staging/approve` | POST | `{hostname}` | Promote staged → directory |
| `/api/staging/reject` | POST | `{hostname}` | Drop staged entry |
| `/api/staging/reanalyze` | POST | `{hostname}` | Re-run analysis on staged entry |

## Authentication

### `POST /api/auth/login`

Body: `{username, password, remember?}`. On success returns
`{ok: true, user: {...}}` and sets the `session` cookie. Default lifetime is
7 days; `remember: true` extends it.

### `POST /api/auth/logout`

Invalidates the current session, clears the cookie.

### `GET /api/auth/me`

Returns `{id, username, role}` for the current user, or 401.

### `GET /api/auth/provider`

Returns the auth provider name (`local` or `workos`).

### Email-verified registration

Two-step flow used by `/register`.

#### `POST /api/auth/send-code`

Body:

```json
{
  "username": "alice",
  "password": "long-enough-password",
  "email": "user@example.com",
  "interests": ["renewable-energy", "machine-learning"],
  "email_freq": "weekly"
}
```

- Validates username unused, password ≥ 8 chars, email present.
- Generates 6-digit code, stashes in-memory with 10-minute expiry.
- Emails the code via `mailer.verification_email()`.

Response: `{"ok": true, "message": "Verification code sent"}`.

The frontend self-imposes a 30-second cooldown before allowing resend.

#### `POST /api/auth/register`

Body: `{email, code}`.

Verifies the code matches the pending record and has not expired. On success
creates the user (`user_mgmt.create_user`), saves the profile (interests +
`email_freq`), issues a session cookie, and clears the pending record.

Response: `{ok: true, user: {...}}` + `Set-Cookie: session=...; Max-Age=604800`.

## Users (admin)

| Endpoint | Method | Body | Purpose |
|----------|--------|------|---------|
| `/api/users` | GET | --- | List users (id, username, role, created_at) |
| `/api/users/add` | POST | `{username, password, role}` | Create |
| `/api/users/update` | POST | `{id, username, role}` | Update |
| `/api/users/password` | POST | `{id, password}` | Change password |
| `/api/users/delete` | POST | `{id}` | Delete (cascades) |

## Invite Codes & Feature Gates (admin)

| Endpoint | Method | Body | Purpose |
|----------|--------|------|---------|
| `/api/invites` | GET | `?all=1` | List invite codes |
| `/api/invites/create` | POST | `{features, max_uses, expires_days}` | Create |
| `/api/invites/delete` | POST | `{id}` | Delete |
| `/api/invites/validate` | GET | `?code=...` | Validate (public) |
| `/api/invites/redeem` | POST | `{code}` | Redeem for current user |
| `/api/features` | GET | --- | Current user's features + all available |
| `/api/features/user` | GET | `?user_id=N` | Specific user's features (admin) |
| `/api/features/set` | POST | `{user_id, features}` | Replace feature set (admin) |

Available features: `search`, `finance`, `comparisons`, `discovery`, `email`,
`categories`. See [User Management](users.md).

## Profile

| Endpoint | Method | Auth | Body | Purpose |
|----------|--------|------|------|---------|
| `/api/profile` | GET | session | --- | Current user's profile + top-5 recs per interest |
| `/api/profile` | POST | session | `{email, interests, email_freq}` | Save profile |

`GET` response shape:

```json
{
  "user_id": 1, "username": "alice", "role": "user",
  "email": "user@example.com",
  "interests": ["machine-learning", "renewable-energy"],
  "email_freq": "weekly",
  "last_email": "2026-04-29T12:00:00+00:00",
  "recommendations": {
    "machine-learning": [
      {"hostname": "example.com", "title": "...", "url": "...", "match": 4, "categories": [...]}
    ]
  }
}
```

## Email (admin)

| Endpoint | Method | Body | Purpose |
|----------|--------|------|---------|
| `/api/email/config` | GET | --- | Current SMTP settings |
| `/api/email/config` | POST | partial settings dict | Save SMTP settings |
| `/api/email/test` | POST | `{to}` | Send the welcome template to a test address |

Config keys: `smtp_host`, `smtp_port`, `smtp_user`, `smtp_pass`, `smtp_tls`,
`from_addr`, `enabled`. See [Email & Notifications](email.md).

## Saved Comparisons

| Endpoint | Method | Auth | Body | Purpose |
|----------|--------|------|------|---------|
| `/api/comparisons` | GET | session | --- | List user's comparisons |
| `/api/comparisons/save` | POST | session | `{name, pinned_hosts}` | Save + initial snapshot |
| `/api/comparisons/snapshot` | POST | session | `{id}` | Take a fresh snapshot |
| `/api/comparisons/interval` | POST | session | `{id, interval_days}` | Schedule snapshots |
| `/api/comparisons/delete` | POST | session | `{id}` | Delete |
| `/api/comparisons/history` | GET | session | `?id=N` | All snapshots for a comparison |

## Notifications

| Endpoint | Method | Auth | Body | Purpose |
|----------|--------|------|------|---------|
| `/api/notifications` | GET | session | --- | Recent notifications (most-recent-first) |
| `/api/notifications/count` | GET | session | --- | `{unread: N}` |
| `/api/notifications/read` | POST | session | `{id}` or `{all: true}` | Mark read |

## Locales & Translation

### `GET /api/locales`

Returns the entire `locales.json` (EN/JA/ZH UI strings; FR/IT/DE/KO/ES partial).

### `GET /api/translate?q=term`

Returns EN/JA translations from `dictionary.db`:

```json
{"term": "billing", "translations": ["かきん", "課金"]}
```

## CSV Export / Import

| Endpoint | Method | Body | Purpose |
|----------|--------|------|---------|
| `/api/export` | GET | --- | Download `sites.csv` (url, title, categories, keywords, priority) |
| `/api/import` | POST | `{csv, mode}` | `mode = "add"` or `"replace"` |

## Finance

Yahoo Finance is always available (no key). Japanese providers (J-Quants,
gBizINFO, Corporate Number, EDINET) require keys in `.env`. Quotes/charts are
cached for 5 minutes; SMB/corporate data for 1 hour.

### `GET /api/finance/providers`

```json
{"yahoo": true, "jquants": false, "gbiz": true, "corpnum": true, "edinet": false}
```

### Yahoo Finance (global)

#### `GET /api/finance/search?q=...`

Search tickers by name or symbol.

#### `GET /api/finance/quote?symbol=...`

Single quote.

```json
{
  "symbol": "AAPL", "name": "Apple Inc.", "price": 185.43,
  "change": 2.50, "changePct": 1.37, "volume": 42000000,
  "high52": 199.62, "low52": 164.08,
  "exchange": "NASDAQ", "currency": "USD"
}
```

#### `GET /api/finance/chart?symbol=...&period=...&interval=...`

Periods: `5d`, `1mo`, `3mo`, `6mo`, `1y`, `5y`. Intervals: `15m`, `1d`, `1wk`,
`1mo`. Returns OHLCV array of `{t, c, v}`.

#### `GET /api/finance/compare?symbols=AAPL,MSFT,TSLA`

Comma-separated, max 5. Returns quotes + 6-month daily charts for each.

#### `GET /api/finance/match-sites`

**Auth required.** Walks the user's interest-matched, non-dormant sites and
returns Yahoo equity quotes for each, tagged with `matched_host`. Optional
`?hosts=h1,h2` overrides the auto-pick.

#### `GET /api/finance/related?symbol=...`

Returns:

```json
{
  "sites": [
    {"hostname": "...", "title": "...", "url": "...",
     "categories": [...], "matched": ["word1", "word2"]}
  ],
  "similar": [/* up to 4 similar quotes */]
}
```

### Unified multi-provider

#### `GET /api/finance/unified-search?q=...&providers=yahoo,jquants,gbiz,corpnum&max_results=10`

Returns results grouped by provider:

```json
{
  "yahoo":   [{"symbol": "7203.T", "name": "Toyota", ...}],
  "jquants": [{"code": "72030", "name": "トヨタ自動車", ...}],
  "gbiz":    [{"corporateNumber": "...", "name": "...", ...}],
  "corpnum": [{"corporateNumber": "...", "name": "...", ...}]
}
```

#### `GET /api/finance/profile?q=...&provider=...`

Aggregates across all available providers for one company.

### J-Quants

| Endpoint | Params | Purpose |
|----------|--------|---------|
| `/api/finance/jquants/search` | `q` | Search by name or 4-5 digit stock code |
| `/api/finance/jquants/quote` | `code` | Latest daily quote |
| `/api/finance/jquants/financials` | `code` | Up to 4 most recent statements |

### gBizINFO

| Endpoint | Params | Purpose |
|----------|--------|---------|
| `/api/finance/gbiz/search` | `q` | Search by name |
| `/api/finance/gbiz/company` | `corporate_number` | Lookup by 13-digit number |

### Corporate Number (NTA)

| Endpoint | Params | Purpose |
|----------|--------|---------|
| `/api/finance/corpnum/search` | `q` | Partial-name search |
| `/api/finance/corpnum/lookup` | `number` | Exact 13-digit lookup |

### EDINET

| Endpoint | Params | Purpose |
|----------|--------|---------|
| `/api/finance/edinet/filings` | `date`, `doc_type` | Filings on a date (`120` annual, `140` quarterly) |
| `/api/finance/edinet/company` | `edinet_code` | Recent filings for one filer |

## Trading (Alpaca)

Optional, requires `ALPACA_API_KEY`, `ALPACA_SECRET_KEY`, `ALPACA_BASE_URL`.

| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `/api/trading/status` | GET | session | Whether Alpaca keys are configured |
| `/api/trading/account` | GET | session | Account info (cash, buying power) |
| `/api/trading/positions` | GET | session | Current positions |
| `/api/trading/orders` | GET | session | Open + recent orders |
| `/api/trading/place-order` | POST | session | `{symbol, qty, side, type, time_in_force}` |
| `/api/trading/cancel-order` | POST | session | `{order_id}` |
| `/api/trading/configure` | POST | admin | Update Alpaca credentials |

## News, Watchdog, Topology, Dossier, Dispatch, X-ray

These power the terminal sub-modules. Most are admin-or-session gated.

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/api/news/briefing?symbols=...` | GET | Groq-generated briefing for a watchlist |
| `/api/watchdog/check?url=...&hostname=...&hash=...` | GET | Snapshot a single site |
| `/api/watchdog/check-all` | POST | Snapshot every directory site (admin) |
| `/api/watchdog/history` | GET | Watcher history |
| `/api/watchdog/trends?hosts=...` | GET | Trends across given hosts |
| `/api/topology` | GET | Directory + Solr topology graph (admin) |
| `/api/xray/analyze` | POST | `{url}` --- per-site analysis |
| `/api/dispatch/generate` | POST | AI-generated newsletter |
| `/api/dossier/build` | POST | `{symbol or hostname}` --- multi-source dossier |

## Documentation

### `GET /docs`

Redirects to `/docs/en/`.

### `GET /docs/{lang}/{page}`

Serves a Sphinx-built page. Languages: `en`, `ja`, `zh`, `fr`, `it`, `de`,
`ko`, `es`. Sphinx static assets at `/_static/`, `/_sources/` are also served.

## Pages (HTML)

| Route | Auth | Page |
|-------|------|------|
| `/` | none | Animated landing |
| `/login` | none | User sign-in |
| `/admin/login` | none | Admin sign-in (red banner) |
| `/admin` | admin | Admin panel |
| `/register` | none | 4-step registration wizard |
| `/profile` | session | User dashboard |
| `/terminal` | session | Finance terminal |
| `/results?hosts=h1,h2` | none | Render specific hostnames as cards |
| `/search`, `/news`, `/heatmap`, `/compare`, `/orbit`, `/xray`, `/watchdog`, `/dossier`, `/dispatch`, `/mesh`, `/topology` | varies | Terminal sub-modules |
| `/whitepaper` | none | `whitepaper.pdf` if present |
| `/favicon.ico`, `/favicon.svg` | none | Inline SVG favicon |

## Error responses

```json
{"error": "description of what went wrong"}
```

| Status | Meaning |
|--------|---------|
| `200` | Success |
| `400` | Bad request (invalid JSON, missing required fields) |
| `401` | Not authenticated |
| `403` | Forbidden (non-admin on admin endpoint, feature-gated) |
| `404` | Endpoint or page not found |
| `500` | Server error (logged to stderr) |

## CORS

Origin is allowed if any of:

- `http://localhost:NNNN` or `http://127.0.0.1:NNNN`
- RFC1918: `10.x.x.x`, `172.16-31.x.x`, `192.168.x.x` (with or without port)
- Exact match against `CONDO_ALLOWED_ORIGINS` (comma-separated env var)

Otherwise the response carries `Access-Control-Allow-Origin: http://localhost:8787`.

`OPTIONS` preflight returns `204` with `Allow-Methods: GET, POST, OPTIONS`,
`Allow-Headers: Content-Type`, `Allow-Credentials: true`.

## Auto-discovery

Outside of HTTP, the server binds **UDP port 8788** and replies
`CONDO_SERVER:http://<lan-ip>:8787` to any datagram containing `CONDO_DISCOVER`.
This lets native clients pre-fill their setup screen. See
[Native Clients](clients.md).
