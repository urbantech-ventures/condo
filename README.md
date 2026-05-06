# .condo

**The Internet Business Directory.** Find similar businesses, compare companies,
and discover opportunities across the web. Backed by [YaCy](https://yacy.net) for
peer-to-peer search and Yahoo Finance for market data, with optional AI-powered
keyword expansion via [Groq](https://groq.com).

## What's inside

| Path | Purpose |
|------|---------|
| `server.py` | Main HTTP server, admin panel, API, all HTML templates |
| `users.py` | SQLite-backed auth, sessions, profiles, comparisons, notifications |
| `discovery.py` | Background worker: TF-IDF keyword extraction, batch AI categorization, peer index sync |
| `finance.py` | Yahoo Finance data fetching (quotes, charts, similar tickers) — no API key |
| `mailer.py` | Email templates and SMTP-based notification worker |
| `trading.py` | Alpaca trading integration (optional, paper or live) |
| `landing.html` | Animated landing page |
| `locales.json` | EN / JA / ZH UI strings |
| `sites.json` | Seed directory (3 Wikipedia entry points + 12 categories) |
| `build_dict.py` | Builds `dictionary.db` from JMdict + CC-CEDICT (run once on setup) |
| `start.sh` | Starts both the .condo server and YaCy |
| `android/` | Native Android client (Kotlin + Jetpack Compose) |
| `apple/` | iOS / macOS / tvOS client (Swift Package) |
| `desktop/` | Electron desktop wrapper |
| `docs/` | Sphinx documentation source |

## Quick start

### 1. Install dependencies

```sh
# Arch Linux (preferred)
sudo pacman -S yacy python python-markdown python-aiosmtpd \
  python-sphinx python-sphinx-furo python-myst-parser

# Or pip
pip install -r requirements.txt
```

### 2. Configure

```sh
cp .env.example .env
$EDITOR .env   # add a GROQ_KEY for AI features (free tier at console.groq.com)
```

The server runs without any keys — AI categorization and trading just stay
disabled until you provide them.

### 3. Build the translation dictionary (one time, ~5 min)

```sh
python3 build_dict.py
```

This downloads JMdict (English↔Japanese) and CC-CEDICT (English↔Chinese)
and produces `dictionary.db`. Skip if you don't need bilingual search.

### 4. Start everything

```sh
./start.sh                 # admin on :8787, YaCy search on :8090
./start.sh --stop          # stop both
```

First admin account is created automatically the first time `users.db`
is touched. Default credentials: `admin / admin`. Change immediately
from the Users tab in `/admin`.

### 5. Open

- Landing page: <http://localhost:8787>
- Search: <http://localhost:8090/yacysearch.html>
- Admin: <http://localhost:8787/admin/login>
- Terminal (finance): <http://localhost:8787/terminal>
- Profile: <http://localhost:8787/profile>

The Android app auto-discovers the server on the local network via UDP
broadcast — just install `condo.apk` (built from `android/`) on a phone
on the same Wi-Fi.

## How discovery works

1. **Seed crawl** — submit a URL from `/admin` → Discover. YaCy starts
   crawling at depth 3–5 with external-link following enabled. Over hours
   to days the local index fills with thousands of pages.
2. **Background worker** — every 10 min, polls YaCy's Solr for new
   hostnames, runs **local TF-IDF** to extract keywords (no AI calls
   per site), and queues them for batch categorization.
3. **Batch AI** — every hour, sends up to 50 sites at a time to Groq for
   category assignment + JA / ZH translation. Cheaper than per-site calls
   by ~50×.
4. **DHT receive** — when other YaCy peers update their indexes, deltas
   flow into the local Solr automatically. The worker re-extracts
   keywords from the updated content every 2 hours so `sites.json` stays
   fresh without re-crawling.
5. **Site cap** — discovery stops at 20,000 sites by default
   (`SITE_CAP` in `discovery.py`).

## Architecture

```
            ┌──────────────┐    UDP :8788
  Browsers →│ .condo :8787 │←─── Mobile / Desktop clients
            │  (Python)    │
            └───┬───┬──┬───┘
                │   │  └──────► Yahoo Finance, Groq, Alpaca, etc.
                │   │
       ┌────────┘   └────────┐
       ▼                     ▼
  ┌─────────┐         ┌────────────┐
  │ users.db│         │  YaCy :8090│
  │ (SQLite)│         │ (Solr+P2P) │
  └─────────┘         └────────────┘
```

## Publishing

This tree is intentionally free of:
- Hardcoded API keys (`GROQ_KEY` is read from the environment)
- Real user accounts (`users.db` is regenerated on first run)
- Generated test data (5 000+ fake sites used during development)
- YaCy's local index (the YaCy *engine* is required, but its data is
  per-deployment)
- Build artifacts (Android `build/`, Electron `dist/`, etc.)

`sites.json` ships with three Wikipedia entry points
(English, Japanese, Chinese) and twelve seed categories — enough to
exercise the directory pipeline without leaking any private data.

## License

Code: MIT (or your choice — drop a `LICENSE` file alongside this README).
YaCy itself is GPLv2.
