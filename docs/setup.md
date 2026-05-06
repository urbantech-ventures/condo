
# Setup

This page walks through a clean install on a fresh machine: dependencies,
configuration, dictionary build, first run, login, and common problems.

## Requirements

- Python 3.10+
- YaCy (Java search engine; `pacman -S yacy` on Arch, otherwise download from
  yacy.net)
- About 1 GB of free disk for the dictionary, Solr index, and logs
- A network connection for the optional API providers and YaCy P2P (the local
  parts work offline)

## Install

### Arch Linux (preferred)

```bash
sudo pacman -S yacy python python-markdown python-aiosmtpd \
  python-sphinx python-sphinx-furo python-myst-parser
```

`pacman` covers every Python module .condo needs out of the box. No `pip
install` is required.

### Other distros (pip)

```bash
pip install -r requirements.txt
```

`requirements.txt` lists the same packages.

## Layout

```
~/condo/
├── server.py             # main HTTP server
├── discovery.py          # background worker
├── mailer.py             # email worker + templates
├── finance.py            # Yahoo Finance + JP adapters
├── users.py              # auth, profiles, sessions, etc.
├── trading.py            # optional Alpaca
├── start.sh              # launcher (./start.sh / ./start.sh --stop)
├── build_dict.py         # one-time dictionary builder
├── sites.json            # seed sites (3 Wikipedia + 12 categories)
├── locales.json          # EN/JA/ZH UI strings
├── .env.example          # copy to .env and fill in keys
├── android/  apple/  desktop/   # native clients
└── docs/                 # Sphinx documentation source
```

## Configure

Copy the example file and edit it:

```bash
cd ~/condo
cp .env.example .env
$EDITOR .env
```

Every key is optional. Missing keys disable just that feature; the server still
starts and serves the rest.

| Variable | Used by | Effect if missing |
|----------|---------|-------------------|
| `GROQ_KEY` | AI keyword expansion, batched site categorization, news briefings, dispatch | Categorization stays manual; AI buttons return errors |
| `ALPACA_API_KEY` / `ALPACA_SECRET_KEY` / `ALPACA_BASE_URL` | Alpaca paper or live trading | Trading panel disabled |
| `JQUANTS_EMAIL` / `JQUANTS_PASSWORD` | JPX listed-stock data (12-week delay on free tier) | `/api/finance/jquants/*` returns "not configured" |
| `GBIZ_API_TOKEN` | METI gBizINFO (~4-5 M Japanese SMBs) | `/api/finance/gbiz/*` disabled |
| `CORPNUM_APP_ID` | NTA Corporate Number lookups | `/api/finance/corpnum/*` disabled |
| `EDINET_API_KEY` | EDINET financial filings (~5 000 listed filers) | `/api/finance/edinet/*` disabled |
| `WORKOS_API_KEY` / `WORKOS_CLIENT_ID` | Optional enterprise SSO | Falls back to password auth |
| `CONDO_ALLOWED_ORIGINS` | Extra CORS origins (comma-separated) | localhost + RFC1918 LAN ranges accepted by default |

Get a free Groq key at <https://console.groq.com>. Yahoo Finance is used for
US/global quotes and charts and **does not require any key**.

:::{note}
SMTP is configured at runtime through the admin UI, not `.env`. With no SMTP
configured, the server defaults to a local test address `127.0.0.1:2525` --- if
you run `python -m aiosmtpd -n -l 127.0.0.1:2525` on the same machine you can
inspect outgoing mail without ever sending it for real.
:::

### Extra CORS origins

By default the server accepts `Origin` headers from any `localhost` port and any
RFC1918 LAN IP (`10.x.x.x`, `172.16-31.x.x`, `192.168.x.x`). To allow another
origin (e.g. a frontend served from `https://example.com`), set:

```bash
CONDO_ALLOWED_ORIGINS="https://example.com,https://app.example.com"
```

The server reads this on every response, so you can change it without
restarting.

## Build the translation dictionary (optional, one-time)

```bash
python3 build_dict.py
```

This downloads JMdict (EN↔JA, ~10 MB) and CC-CEDICT (EN↔ZH) and produces
`dictionary.db` (~50 MB). Takes about 5 minutes on a fast connection. Skip it
if you don't need bilingual query expansion --- the server runs without
`dictionary.db`, it just won't translate keywords on the fly.

## Start everything

```bash
./start.sh                 # starts .condo on :8787 and YaCy on :8090
./start.sh --stop          # stops both
```

The launcher waits for both services to come up and prints the URLs. Logs go
to `/tmp/condo-admin.log` and `/tmp/condo-yacy.log`.

## First login

The very first time `users.db` is touched, `init_db()` seeds an admin account:

- Username: `admin`
- Password: `admin`

:::{warning}
Change the default password immediately. Visit
<http://localhost:8787/admin/login>, sign in, open the Users tab, and update the
admin user's password.
:::

The user-side login is at <http://localhost:8787/login>. Self-registration
(email-verified, 4-step wizard) is at <http://localhost:8787/register>.

## What runs where

| Process | Port | Notes |
|---------|------|-------|
| `python3 server.py` | 8787 (HTTP) | Admin, API, all HTML, docs, finance proxy |
| (same process) | 8788 (UDP) | Auto-discovery responder for native clients |
| YaCy (`net.yacy.yacy`) | 8090 (HTTP) | Crawler, Solr index, search UI |
| Local SMTP (optional) | 127.0.0.1:2525 | Default fallback if `enabled != true` |

## Troubleshooting

### Port conflict (8787 or 8090 already in use)

```bash
ss -tlnp | grep 8787
ss -tlnp | grep 8090
```

Kill whichever process is squatting, or change the port:

- **YaCy**: edit `/usr/share/yacy/DATA/SETTINGS/yacy.conf`, set `port=8090` to
  another value, restart.
- **.condo**: pass `--port` when launching `server.py`, then update the search
  page JS references to point to the new port.

### `dictionary.db` missing

Translation API endpoints (`/api/translate`, query expansion) silently return
empty results. If you want them, run `python3 build_dict.py`. It is fully
optional.

### YaCy dies silently

YaCy occasionally exits without a visible error. Check:

```bash
pgrep -f net.yacy.yacy
tail -100 /tmp/condo-yacy.log /usr/share/yacy/DATA/LOG/yacy00.log
```

Common causes: out-of-memory (raise `-Xmx` in `start.sh`), full disk (Solr
index can grow), or another process took port 8090. See
[YaCy Configuration → Troubleshooting](yacy-config.md) for the full diagnostic
flow.

### `admin / admin` is rejected

`users.db` was created earlier with a different password. Either remember the
old password, or stop the server, delete `users.db`, and restart --- the
default admin will be re-seeded:

```bash
./start.sh --stop
rm users.db
./start.sh
```

This wipes all users and data --- only do it on a fresh install.

### CORS errors in the browser console

The fetch is coming from an origin that is not localhost, RFC1918, or in
`CONDO_ALLOWED_ORIGINS`. Add it to the env var and restart, or proxy the request
through `localhost:8787`.

### Native client cannot find the server

The phone or laptop must be on the same LAN as the .condo server, with broadcast
UDP allowed. Verify:

```bash
# from the server
nc -ulp 8788          # should bind cleanly
# from the client
echo CONDO_DISCOVER | nc -u -w1 -b 255.255.255.255 8788
```

Failing that, type the URL `http://<your-server-ip>:8787` manually on the
client's setup screen.
