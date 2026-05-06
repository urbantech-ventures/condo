
# Terminal

`/terminal` is a Bloomberg-style dark-theme finance dashboard. It shares the
same data layer as the rest of `.condo` and pairs every quote with cross-links
back into the directory.

## Layout

The page is one search bar and a 2-column grid of panels:

| Panel | What it shows |
|-------|---------------|
| **Quote** | Symbol, company name, price, change, volume, 52-week high/low, exchange, currency |
| **Chart** | Price chart with period buttons (5D / 1M / 6M / 1Y / 5Y) |
| **Watchlist** | Saved tickers (in `localStorage`); click any to load, click X to remove |
| **Rising from 52-week low** | Watchlist tickers sorted by gain off their 52-week low |
| **Related in .condo** | Directory sites whose hostname/keywords match the loaded ticker's company name |
| **Similar companies** | Other tickers sharing words with the loaded company's name |
| **Compare** | Multi-ticker overlay chart + per-ticker quote cards (full row) |

## Sub-modules

The top nav bar exposes the related dashboards as colored pills:

| Pill | Route | Purpose |
|------|-------|---------|
| `.search` | `/search` | Free-text site search |
| `.terminal` | `/terminal` | This page |
| `.news` | `/news` | Briefing for watchlist tickers (uses Groq) |
| `.heatmap` | `/heatmap` | Sector heatmap |
| `.compare` | `/compare` | Multi-ticker comparison view |
| `.orbit` | `/orbit` | Visualisation of related sites |
| `.xray` | `/xray` | Per-site analyzer |
| `.watcher` | `/watchdog` | Site change watcher |
| `.dossier` | `/dossier` | Auto-generated company dossier |
| `.dispatch` | `/dispatch` | AI-generated newsletter |
| `.mesh` | `/mesh` | Site graph view |

## Data source

Yahoo Finance is the primary feed. **No API key is needed.** The server proxies
three Yahoo endpoints:

```
https://query2.finance.yahoo.com/v1/finance/search    →  ticker search
https://query2.finance.yahoo.com/v8/finance/chart/{s} →  quote + OHLCV
https://query2.finance.yahoo.com/v7/finance/quote     →  multi-quote
```

Responses are cached in-memory for **5 minutes** (`CACHE_TTL = 300` in
`finance.py`). The same cache backs `/api/finance/search`, `/quote`, `/chart`,
and `/compare`.

For Japanese-market data the server can also call J-Quants (12-week-delayed
free tier), gBizINFO, NTA Corporate Number, and EDINET. These each need their
own API key set in `.env`. Cache TTL for SMB/corporate data is 1 hour
(`CACHE_TTL_LONG = 3600`).

## Watchlist

The watchlist is **client-side only** --- it lives in `localStorage` under the
key `condo-watchlist`. There is no server-side watchlist storage. Pressing
**GO** on a ticker adds it; the X button removes it. The list survives reloads
and is unique per browser/profile.

## Rising panel

Sorts watchlist quotes by `(price - low52) / (high52 - low52) * 100` --- i.e.
how far each ticker has climbed from its 52-week low towards its 52-week high.
Higher = closer to the top of the range.

## Related in .condo

Calls `GET /api/finance/related?symbol=...`. The server pulls the company name
from Yahoo, splits it into words (dropping `inc`, `ltd`, `corp`), and:

1. Finds directory sites whose keywords or hostname share any of those words.
2. Searches Yahoo for similar tickers using the longest 2 name words and
   returns up to 4 quotes.

Results render as compact cards with hostname, title, matched terms, and the
top-3 categories.

## Multi-ticker compare

The bottom-row Compare panel takes 2+ tickers from the watchlist (or use the
add field) and overlays their normalized 6-month charts. Each line is colored
per ticker; per-ticker quote cards sit above the canvas.

The endpoint is `GET /api/finance/compare?symbols=AAPL,MSFT,TSLA` (max 5).
Returns quotes + 6-month daily chart for each.

## Match sites to tickers

Logged-in users get an extra panel on `/profile` (and via
`GET /api/finance/match-sites`) that walks the user's interest-matched sites,
extracts a probable company name from each hostname, and looks up the ticker on
Yahoo. Equity matches are returned with a `matched_host` field so the UI can
show which directory site each card came from.

## Endpoints used by the page

- `/api/finance/search?q=...`
- `/api/finance/quote?symbol=...`
- `/api/finance/chart?symbol=...&period=...&interval=...`
- `/api/finance/compare?symbols=...`
- `/api/finance/related?symbol=...`
- `/api/finance/match-sites`

See [API reference](api.md) for response shapes.

:::{tip}
The terminal page is keyboard-friendly: type a ticker or company name in the
top bar, hit Enter, and press the period buttons (5D / 1M / 6M / 1Y / 5Y) to
flip the chart. The watchlist sticks around even after closing the browser.
:::
