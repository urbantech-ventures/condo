---
title: ".condo"
---

# .condo

.condo is a local-first business directory, search engine, and finance terminal.
It runs entirely on your own machine: a Python admin/API server on port 8787 and
a YaCy P2P search node on port 8090. Nothing is shipped with API keys, user
accounts, or test data --- the source tree includes only three Wikipedia seed
sites and twelve seed categories, just enough to exercise the pipeline.

Out of the box you get domain-level grouping with quadratic scoring, category
and keyword filters, a Bloomberg-style finance terminal backed by Yahoo Finance
(no key needed), an automatic discovery worker that pulls hostnames from the
YaCy P2P network and categorizes them with batched AI calls, optional email
digests for new sites in your interest categories, trilingual UI (EN/JA/ZH), and
native clients for Android, Apple platforms, and the Windows/macOS/Linux
desktop. Every external service (Groq, Alpaca, J-Quants, gBizINFO, EDINET,
WorkOS, SMTP) is optional; missing keys disable the related feature instead of
crashing the server.

## Architecture

```
                    UDP :8788 (auto-discovery)
              ┌────────────────────────────────┐
              │                                │
   ┌──────────┴──────────┐    ┌──────────┐  ┌──┴──────────────┐
   │ Browser :8787/:8090 │    │ Android  │  │ iOS / macOS / TV│
   │  (admin + search)   │    │ (Compose)│  │     (SwiftUI)   │
   └──────────┬──────────┘    └────┬─────┘  └────┬────────────┘
              │                    │             │
              └────────────────────┼─────────────┘
                                   │
                          ┌────────┴────────┐    ┌────────────────┐
                          │ .condo  :8787   │←──→│ External APIs  │
                          │ (server.py)     │    │ Yahoo, Groq,   │
                          │  +discovery.py  │    │ Alpaca, J-     │
                          │  +mailer.py     │    │ Quants, etc.   │
                          │  +finance.py    │    └────────────────┘
                          └─┬──────┬──────┬─┘
                            │      │      │
                ┌───────────┘      │      └────────────┐
                ▼                  ▼                   ▼
          ┌──────────┐       ┌──────────┐       ┌────────────┐
          │ users.db │       │sites.json│       │  YaCy 8090 │
          │ (SQLite) │       │locales,  │       │ (Solr+P2P) │
          │          │       │ dict.db  │       │ DHT in/out │
          └──────────┘       └──────────┘       └────────────┘
```

Two background workers run inside `server.py`:

- **Discovery worker** (`discovery.py`) --- every 10 min pulls new hostnames out
  of YaCy's Solr index, runs local TF-IDF for keywords, every 1 hr batches up
  to 50 sites per Groq call for category + JA/ZH translation, every 2 hr
  refreshes keywords for existing sites and "wakes" dormant sites whose
  extracted keywords match their assigned category.
- **Email worker** (`mailer.py`) --- once an hour checks `user_profiles` for
  users due a digest by their selected frequency (daily / weekly / monthly) and
  sends an HTML email of new sites in their interests.

A UDP discovery responder on port 8788 lets native clients on the same LAN
auto-detect the server: they broadcast `CONDO_DISCOVER` and the server replies
`CONDO_SERVER:http://<lan-ip>:8787`.

## Pages

| Route | Purpose |
|-------|---------|
| `/` | Animated landing page (`landing.html`) |
| `/login` | User sign-in |
| `/admin/login` | Separate admin sign-in (red banner) |
| `/admin` | Admin panel: Sites, Categories, Discover, Users tabs |
| `/register` | 4-step wizard: account → verify email code → interests → frequency |
| `/profile` | Searchable interests, frequency, top-5 recs per interest, finance insights |
| `/terminal` | Bloomberg-style finance terminal (search, quote, chart, watchlist, related) |
| `/results?hosts=h1,h2` | Clean rendered list of specific directory hostnames |
| `/news`, `/heatmap`, `/compare`, `/orbit`, `/xray`, `/watcher`, `/dossier`, `/dispatch`, `/mesh`, `/topology` | Terminal sub-modules |
| `/api/*` | JSON API (see [API reference](api.md)) |
| `/docs/{en,ja,zh,...}/...` | This documentation |

## Components

- **YaCy** (port 8090, Java) --- Solr-based crawler/index, DHT enabled
  (`crawlOrder=on`, `indexReceiveBlockBlacklist=false`) so peer index updates
  flow into the local Solr automatically. See [YaCy Configuration](yacy-config.md).

- **.condo server** (port 8787, Python `server.py`) --- HTTP server, admin
  panel, API, all HTML, scoring logic, finance proxy, discovery & email
  workers.

- **Discovery worker** (`discovery.py`) --- TF-IDF keyword extraction, batched
  AI categorization, peer index sync, dormant-site activation. See
  [Discovery Pipeline](discover.md).

- **Mailer** (`mailer.py`) --- verification codes, welcome email, periodic
  digests. See [Email & Notifications](email.md).

- **Finance** (`finance.py`) --- Yahoo Finance quote/chart/search; optional
  J-Quants, gBizINFO, Corporate Number, EDINET adapters.

- **User management** (`users.py`) --- SQLite-backed auth, sessions, profiles,
  saved comparisons, invite codes, feature gates, notifications.

- **Native clients** (`android/`, `apple/`, `desktop/`) --- Kotlin+Compose,
  Swift Package, Electron. UDP auto-discovery on first launch. See
  [Native Clients](clients.md).

- **i18n** (`locales.json`) --- EN/JA/ZH UI strings; `dictionary.db` provides
  JMdict + CC-CEDICT for query expansion. See [Internationalization](i18n.md).

## Key Files

| File | Purpose |
|------|---------|
| `server.py` | Main HTTP server, admin/API/HTML, scoring, all page routes |
| `discovery.py` | TF-IDF keyword extraction, batched AI categorization, P2P sync |
| `finance.py` | Yahoo Finance + J-Quants/gBiz/CorpNum/EDINET adapters |
| `mailer.py` | SMTP sender, verification/welcome/digest templates, email worker |
| `users.py` | Auth, sessions, profiles, comparisons, invites, features, notifications |
| `trading.py` | Optional Alpaca trading (paper or live) |
| `landing.html` | Animated landing page |
| `sites.json` | Seed registry (3 Wikipedia entry points + 12 categories) |
| `locales.json` | EN / JA / ZH UI strings |
| `build_dict.py` | Builds `dictionary.db` from JMdict + CC-CEDICT (one-time, ~5 min) |
| `dictionary.db` | EN↔JA / EN↔ZH translation dictionary (built locally) |
| `users.db` | SQLite: users, sessions, profiles, comparisons, invites, etc. |
| `start.sh` | Launcher: starts both .condo and YaCy; `./start.sh --stop` to halt |
| `.env.example` | All optional API key slots, with notes on what each enables |
| `android/` | Kotlin + Jetpack Compose Android client |
| `apple/` | iOS / macOS / tvOS Swift Package |
| `desktop/` | Electron desktop wrapper |
| `docs/` | Sphinx documentation source |

## Quick Start

```bash
cd ~/condo
cp .env.example .env          # all keys optional
python3 build_dict.py         # one-time, ~5 min
./start.sh                    # admin :8787, search :8090
```

First admin account is auto-seeded as `admin / admin` the moment `users.db` is
touched. Change it immediately from `/admin → Users`.

See [Setup](setup.md) for full installation, configuration, and troubleshooting.

```{toctree}
:maxdepth: 2
:caption: Guide
:hidden:

setup
discover
terminal
profile
email
clients
scoring
categories
search-ui
translation
users
i18n
ai-assistant
```

```{toctree}
:maxdepth: 2
:caption: Reference
:hidden:

api
yacy-config
```
