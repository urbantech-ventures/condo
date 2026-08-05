# .condo

**The Internet Business Directory.** Find similar businesses, compare companies, and discover opportunities across the web. Backed by [YaCy](https://yacy.net) for peer-to-peer search and Yahoo Finance for market data, with local AI-powered keyword expansion and categorization via **Ollama**.

## What's inside

| Path | Purpose |
|------|---------|
| `server.py` | Main HTTP server, admin panel, API, all HTML templates |
| `users.py` | SQLite-backed auth, sessions, profiles, comparisons, notifications |
| `discovery.py` | Background worker: TF-IDF keyword extraction, batch AI categorization (Local LLM), peer index sync |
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

### 2. Configure Local AI (Ollama)

The platform is 100% sovereign and requires no external API keys for the AI. It uses Ollama to run the Llama 3.2 model locally.

**Install Ollama**

In a terminal, pull and run the model:

```bash
ollama run llama3.2
```

### 3. Build the translation dictionary (one time, ~5 min)

```bash
python3 build_dict.py
```

This downloads JMdict (English↔Japanese) and CC-CEDICT (English↔Chinese) and produces `dictionary.db`. Skip if you don't need bilingual search.

### 4. Start everything

Make sure YaCy is running (port 8090) and Ollama is running (port 11434). Then start the server:

```bash
python server.py
```

First admin account is created automatically the first time `users.db` is touched. Default credentials: `admin / admin`. Change immediately from the Users tab in `/admin`.

### 5. Open

- Landing page: http://localhost:8787
- Search: http://localhost:8090/yacysearch.html
- Admin: http://localhost:8787/admin/login
- Terminal (finance): http://localhost:8787/terminal
- Profile: http://localhost:8787/profile

The Android app auto-discovers the server on the local network via UDP broadcast — just install `condo.apk` (built from `android/`) on a phone on the same Wi-Fi.

## How discovery works

**Seed crawl** — submit a URL from `/admin` → Discover. YaCy starts crawling at depth 3–5 with external-link following enabled. Over hours to days the local index fills with thousands of pages.

**Background worker** — every 10 min, polls YaCy's Solr for new hostnames, runs local TF-IDF to extract keywords (no AI calls per site), and queues them for batch categorization.

**Batch AI** — every hour, sends up to 10 sites at a time to the local Ollama model for category assignment + JA / ZH translation.

**DHT receive** — when other YaCy peers update their indexes, deltas flow into the local Solr automatically. The worker re-extracts keywords from the updated content every 2 hours so `sites.json` stays fresh without re-crawling.

**Site cap** — discovery stops at 20,000 sites by default (`SITE_CAP` in `discovery.py`).

## Architecture

```
            ┌──────────────┐    UDP :8788
  Browsers →│ .condo :8787 │←─── Mobile / Desktop clients
            │  (Python)    │
            └───┬───┬──┬───┘
                │   │  └──────► Yahoo Finance, Alpaca
                │   │
       ┌────────┘   └────────┐
       ▼                     ▼
  ┌─────────┐         ┌────────────┐         ┌──────────────┐
  │ users.db│         │  YaCy :8090│         │ Ollama :11434│
  │ (SQLite)│         │ (Solr+P2P) │         │ (Local LLM)  │
  └─────────┘         └────────────┘         └──────────────┘
```

## Publishing

This tree is intentionally free of:

- Real user accounts (`users.db` is regenerated on first run)
- Generated test data
- YaCy's local index (the YaCy engine is required, but its data is per-deployment)
- Build artifacts (Android `build/`, Electron `dist/`, etc.)

`sites.json` ships with three Wikipedia entry points (English, Japanese, Chinese) and twelve seed categories — enough to exercise the directory pipeline without leaking any private data.

## License

GPLv2.