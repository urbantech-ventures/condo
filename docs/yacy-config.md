
# YaCy Configuration

YaCy provides the crawler, full-text Solr index, and the search front-end. The
.condo project drives YaCy in **active P2P mode** with DHT receive enabled, so
peer index pushes flow into the local Solr automatically and seed crawls can
be distributed to other peers. Branding, the navigation bar, and the search
UI have been replaced with .condo-themed templates.

This page documents every configuration change, every modified HTML file, the
CSS theme, the Java startup procedure, and common troubleshooting steps.

## yacy.conf Settings

The YaCy configuration file lives at
`/usr/share/yacy/DATA/SETTINGS/yacy.conf`.  The following settings differ from
default and are required for the .condo discovery pipeline to work.

### P2P / DHT --- enabled, with peer index receive

```
network.unit.dht=true
crawlOrder=true
indexReceiveBlockBlacklist=false
```

| Setting | Default | Changed To | Purpose |
|---------|---------|------------|---------|
| `network.unit.dht` | `true` | `true` | DHT stays on. We want peers to know about us and us to know about peers. |
| `crawlOrder` (form param on every seed crawl) | n/a | `on` | Distributes seed crawls to peers; they index in parallel and push results back to us via DHT. Set per-crawl by `discovery.submit_seed()`. |
| `indexReceiveBlockBlacklist` | `true` | `false` | Allows accepting index pushes from peers (the **DHT receive** half of P2P). Without this the local Solr would never gain documents from the network. |

When `discovery.run_p2p_discovery()` submits found URLs back for local
indexing, it does so with `crawlOrder=off` --- those pages are crawled and
indexed only on this node, not pushed back to peers, so we don't echo them.

:::{note}
Because DHT receive is on, the local Solr will accumulate documents that
neither this user nor the discovery worker explicitly fetched. This is
expected: those documents become candidates for the discovery cycle, which
runs TF-IDF + AI categorization on every new hostname.
:::

### Greeting / Branding

```
promoteSearchPageGreeting=
promoteSearchPageGreeting.homepage=http://localhost:8090/yacysearch.html
promoteSearchPageGreeting.useNetworkName=false
promoteSearchPageGreeting.imageAlt=.condo
promoteSearchPageGreeting.largeImage=env/grafics/condo-logo-large.svg
promoteSearchPageGreeting.smallImage=env/grafics/condo-logo-small.svg
```

| Setting | Default | Changed To | Purpose |
|---------|---------|------------|---------|
| `promoteSearchPageGreeting` | `Web Search by the People, for the People` | *(empty)* | Clears the text greeting shown on the home page below the search box. |
| `promoteSearchPageGreeting.homepage` | `https://yacy.net` | `http://localhost:8090/yacysearch.html` | The logo click destination.  Changed from the YaCy project site to the local search page. |
| `promoteSearchPageGreeting.useNetworkName` | `true` | `false` | Prevents YaCy from showing the network name ("freeworld") in the greeting area. |
| `promoteSearchPageGreeting.imageAlt` | `YaCy` | `.condo` | Alt text for the logo image on the home page. |
| `promoteSearchPageGreeting.largeImage` | `env/grafics/YaCyLogo_120ppi.png` | `env/grafics/condo-logo-large.svg` | The large logo shown on the home page.  Replaced with a custom `.condo` SVG. |
| `promoteSearchPageGreeting.smallImage` | `env/grafics/YaCyLogo_60ppi.png` | `env/grafics/condo-logo-small.svg` | The small logo shown in the search header.  Replaced with a custom `.condo` SVG. |

### Resource Mode

The standard `/yacysearch.html?query=...&resource=local` URL is what the
.condo search and home pages use --- searches hit only the local Solr index.
For active P2P discovery, `discovery.py` issues a separate
`yacysearch.json?...&resource=global` request, which contacts peers in real
time. The two paths are intentionally split.

## Favicon and Logo Replacement

Three custom SVG files replace the default YaCy branding:

| File | Location | Description |
|------|----------|-------------|
| `condo-favicon.svg` | `/usr/share/yacy/htroot/env/grafics/` | Favicon: black rounded rectangle with white ".c" monospace text.  Referenced in `metas.template`. |
| `condo-logo-large.svg` | `/usr/share/yacy/htroot/env/grafics/` | Large logo shown on the home page greeting area. |
| `condo-logo-small.svg` | `/usr/share/yacy/htroot/env/grafics/` | Small logo used in compact header contexts. |

The `metas.template` file was modified to reference the condo favicon:

```html
<link rel="icon" type="image/svg+xml" href="/env/grafics/condo-favicon.svg" />
```

The .condo console (port 8787) also serves its own inline SVG favicon at
`/favicon.ico` and `/favicon.svg` --- a black rounded rectangle with white
".c" text, generated dynamically in `server.py`.

## Modified HTML Files

The following YaCy htroot files have been modified.  If YaCy is updated, these
changes will need to be reapplied.  Each file and its modifications are
described in detail below.

### `env/templates/metas.template` (global head includes)

This template is included in the `<head>` of every YaCy page.  One line was
added at the bottom, after the existing stylesheets:

```html
<!-- .condo monochrome theme override -->
<link rel="stylesheet" type="text/css" href="/env/condo.css" />
```

And the favicon line was changed from the default YaCy icon to:

```html
<link rel="icon" type="image/svg+xml" href="/env/grafics/condo-favicon.svg" />
```

This means every YaCy admin page (Crawler, Status, Performance, etc.) loads
the condo.css theme while also getting the custom favicon.

### `env/templates/simpleSearchHeader.template` (top navigation)

The entire top navigation bar was replaced.  The original template contained:

- A "Search Interfaces" dropdown with links to various search modes
- A "?" help dropdown linking to YaCy documentation
- A login/logout display showing the current user

All of these were **removed**.  The replacement contains:

1. **Brand link** --- a `.condo` text logo (monospace, 20px, weight 800) that
   links back to `http://localhost:8090/yacysearch.html`.
2. **Language toggle** --- a button labeled "EN / JA" in the right navbar that
   calls `window._toggleLang()` to cycle through EN, JA, and ZH.

```html
<a class="navbar-brand hidden-xs" id="navbar-brand"
   href="http://localhost:8090/yacysearch.html">
  <span id="condo-logo"
        style="font-family:'Noto Sans Mono',Consolas,monospace;
               font-size:20px;font-weight:800;color:#000;
               letter-spacing:-0.04em;">.condo</span>
</a>
```

The language toggle button:

```html
<a href="#" onclick="window._toggleLang();return false;"
   id="search-lang-btn" style="font-weight:bold;font-size:11px;">
  EN / JA
</a>
```

The `_toggleLang()` function is defined in the i18n script block appended to
`yacysearch.html` (see below).  It cycles through `['en', 'ja', 'zh']`,
updates `localStorage`, and re-renders all translatable elements.

### `yacysearch.html` (search results page)

This is the main search results page.  Four blocks of custom code were added:

#### 1. P2P Element Hiding (CSS, top of file)

```css
.navbar .dropdown-menu a[href*="ConfigNetwork"],
.navbar .dropdown-menu a[href*="Network"],
.navbar .dropdown-menu a[href*="Peers"],
#sidebar .panel:has(a[href*="Network"]),
#sidebar .panel:has(a[href*="Peers"]) { display: none !important; }
```

Hides all navigation links related to P2P networking, the Peers page, and the
ConfigNetwork page.  These are irrelevant in local-only mode and would confuse
users.

#### 2. Domain Card Styles (CSS, top of file)

A comprehensive set of CSS classes for the domain card UI.  Key classes:

| Class | Purpose |
|-------|---------|
| `.domain-card` | Base card: white background, 1px border, 6px radius, hover shadow |
| `.domain-card.pinned` | Blue border (2px, `#5090D0`), light blue background |
| `.domain-card.best-match` | Green left border (4px, `#65AC2A`) |
| `.dc-header` | Flex row: site info on left, pin button on right |
| `.dc-host` | Hostname link: 14px bold, dark blue, truncated with ellipsis |
| `.dc-cat-chip` | Category badge: pill shape, colored background via HSL, white text |
| `.dc-kw` | Keyword tag: small pill, light blue background |
| `.dc-pin` | Pin button: light background, toggles to filled blue when active |
| `.dc-match` | Per-pin match percentage badge, color-coded by score |
| `.dc-best` | "#1 Best Match" badge: green text on light green background |
| `.dc-qscore` | Query relevance score: small gray text |

#### 3. Domain Directory Script (JavaScript, after the footer template)

This is the main script block (~170 lines) that replaces YaCy's default
results with domain cards.  Key behaviors:

- **`fetchDir()`** --- builds the API URL from `currentFilter` and `pinnedHosts`,
  then calls `GET /api/directory` with `q`, `category`, and `pin` parameters.
- **`render(directory)`** --- generates HTML for each domain in the directory
  response.  Pinned domains appear first, then best matches, then the rest
  sorted by match percentage or rating.
- **`renderCard(d)`** --- renders a single domain card with hostname, title,
  category chips (colored by score), keywords (up to 15), pin button, per-pin
  match badges, and best-match indicator.
- **`scoreColor(v)`** --- maps a 0-10 score to an HSL hue:
  `hsl(score * 12, 70%, 42%)`.  Score 0 = red, 5 = yellow, 10 = green.
- **`window._dirFilter(opts)`** --- callback invoked by the sidebar when
  categories or keywords are toggled.  Updates `currentFilter` and re-renders.
- **`window._dirPin(host)`** --- toggles a hostname in the `pinnedHosts` array
  and re-renders with comparison data.
- **`loadAndRender()`** --- fetches the directory, populates the translation
  cache from `keywords_ja` and `categories_ja` fields in the response, then
  renders.

The script also reads `?query=` from the URL on initial load to support search
queries.

The script listens for a `condoLangChange` CustomEvent (dispatched by the i18n
script) to re-render cards when the language is toggled.

#### URL Hook: `?show=h1,h2,...`

The search page also recognises a `show` query parameter:

```
http://localhost:8090/yacysearch.html?show=example.com,docs.example.com
```

When present, the JS filters the directory response to only the listed
hostnames, renders them, clears the search input, removes the `?show=` from
the address bar via `history.replaceState`, and shows a small "Showing N
matched sites --- Show all sites" header above the results. This is the
mechanism the `.condo` console at `/results?hosts=...` and the terminal's
"Related in .condo" panel use to deep-link directly to a curated subset.

#### 4. i18n Script (JavaScript, end of file)

A self-contained internationalization block that:

- Loads the current language from `localStorage('condo-lang')`, falling back to
  `navigator.language`.
- Maintains an `I18N_MAP` with translations for the logo, pin/unpin buttons,
  "Best Match" label, "No Results" message, and the search button --- in EN,
  JA, and ZH.
- **`applyLang()`** --- updates the logo text, search button text, language
  toggle button label (shows "EN -> JA", "JA -> ZH", or "ZH -> EN"), and any
  "No Results" paragraphs.
- **`window._toggleLang()`** --- cycles through `['en', 'ja', 'zh']`, persists
  to `localStorage`, calls `applyLang()`, notifies the sidebar via
  `window._sbApplyLang(lang)`, and dispatches the `condoLangChange` event for
  the domain card script.

### `yacysearchtrailer.html` (sidebar)

The entire original sidebar content was **replaced** with a custom two-section
filter panel.  The original sidebar showed YaCy's default navigation facets
(hosts, topics, dates, etc.).  The replacement provides:

#### Sidebar Structure

```
+---------------------------+
| Categories          [2]   |   <-- section header with active count
+---------------------------+
| [documentation]      (3)  |   <-- clickable toggle buttons
| [tools]              (5)  |
| [development]        (2)  |
|        Clear all          |   <-- reset link
+---------------------------+
| Keywords            [1]   |
+---------------------------+
| admin(3) billing(2)       |   <-- inline keyword pills
| chat(1) code(2) ...       |
|        Clear all          |
+---------------------------+
```

#### CSS (inline `<style>` block)

| Class | Description |
|-------|-------------|
| `.sb-section-head` | Gray header bar (`#ccc` background, bold 11px) |
| `.sb-cat-item` | Category button: block-level, light blue background, toggles to dark gray when active |
| `.sb-cat-count` | Right-aligned site count badge (gray, 10px) |
| `.sb-kw-item` | Keyword pill: inline, light blue, toggles to dark gray when active |
| `.sb-kw-item sup` | Frequency superscript next to keyword |
| `.sb-clear` | Centered "Clear all" link (gray, underlined, 10px) |
| `.sb-active-count` | Small pill showing how many filters are active in each section header |

#### JavaScript Logic

The sidebar script is a self-invoking function (~170 lines) with these key
components:

1. **Data loading** --- `fetch(API + '/sites')` retrieves all categories and
   sites on page load.  Categories are counted by how many sites belong to each.
   Keywords are aggregated from both site keywords and category keywords, with
   frequency counts.

2. **Translation caching** --- for each category slug and keyword, the script
   calls `GET /api/translate?q=...` to get a Japanese translation.  Translations
   are stored in `catTranslations` and `kwTranslations` objects.  Only the first
   non-ASCII translation is kept (i.e., the first one that looks Japanese or
   Chinese).

3. **Multi-select filtering** --- `selectedCats` and `selectedKws` arrays track
   active filters.  Clicking a category or keyword toggles it in/out of the
   array.  The `pushFilter()` function calls `window._dirFilter(opts)` (defined
   in `yacysearch.html`) with the current filter state as comma-separated
   categories and space-separated keywords.

4. **i18n** --- an `SB_I18N` object provides translations for "Categories",
   "Keywords", and "Clear all" in EN, JA, and ZH.  The
   `window._sbApplyLang(lang)` function (called by the page-level language
   toggle) updates section headers and re-renders categories and keywords with
   their cached translations.

5. **Re-rendering** --- `renderCategoriesWithTranslation()` and
   `renderKeywordsWithTranslation()` regenerate the sidebar HTML using the
   cached translation data.  When the language is Japanese, translated names
   are shown; otherwise the English slug/keyword is displayed.

### `index.html` (home page)

Three blocks of custom code were added to the YaCy home page:

#### 1. P2P Element Hiding (CSS, top of file)

Same CSS as `yacysearch.html` --- hides ConfigNetwork, Network, and Peers links
from the navigation.

#### 2. Category Tag Buttons (HTML + JS)

Below the search form, a row of category buttons is rendered:

```html
<div id="cat-tags" style="text-align:center;margin:10px 0;"></div>
```

The JavaScript fetches `GET /api/sites`, iterates over categories, and creates
a button for each one.  Clicking a category button fills the search input with
that category's keywords and submits the form, effectively searching for all
sites matching that category.

#### 3. Domain Directory (HTML + JS)

Below the category tags, the full domain directory is rendered:

```html
<div id="home-directory" class="dir-container"></div>
```

The JavaScript calls `GET /api/directory` (with `?pin=...` if any sites are
pinned) and renders domain cards using the same `renderCard()` function as the
search results page.  Pin/compare support is fully functional on the home page.

#### 4. Admin Link

A centered link to the .condo admin panel:

```
<a href="http://localhost:8787">Manage Sites &amp; Categories</a>
```

#### 5. Resource Mode

The hidden form field for search resource is forced to `local`:

```html
<input type="hidden" name="resource" value="local" />
```

### `condo-admin.html` (unified admin page)

A standalone HTML page at `/usr/share/yacy/htroot/condo-admin.html` that
provides a unified admin interface without leaving the YaCy port (8090).  It
replicates a subset of the .condo console functionality:

- Black header bar with `.condo` branding and tagline
- Tab navigation: Sites, Categories, Links, Users
- Site management form (add/edit/delete, keyword entry, category checkboxes)
- Category management form (slug, description, keywords)
- Links tab with quick access to YaCy admin pages (Crawler, Status, Index
  Browser, Performance)
- User management tab (add/edit/delete users, change passwords)
- CSV export and import buttons
- "Crawl All Sites" button

All API calls go to `http://localhost:8787/api/...`.  The page uses its own
inline styles (no external CSS) and includes full i18n support via the
`/api/locales` endpoint.

## condo.css Theme Override

The file `/usr/share/yacy/htroot/env/condo.css` is a comprehensive CSS override
that applies a black/monochrome theme to all YaCy admin pages **except** the
search pages.

### Scoping Mechanism

Every rule is prefixed with `body:not(#yacysearch):not(#index)` to ensure the
theme only applies to YaCy's internal admin pages (Crawler, Status,
Performance, etc.) and does **not** override the custom styles on the search
results page or home page.  This works because `yacysearch.html` adds
`id="yacysearch"` to its `<body>` tag, and `index.html` adds `id="index"`.

### What It Overrides

| Component | Default YaCy Style | .condo Override |
|-----------|--------------------|-----------------|
| Navbar | Bootstrap blue gradient | Solid black (`#000`) |
| Navbar text/links | Bootstrap defaults | White text, gray hover |
| Sidebar | Light gray | `#fafafa` with subtle border |
| Sidebar active item | Bootstrap blue | Black background, white text |
| `.btn-primary` | Bootstrap blue | Black |
| `.btn-default` | Light gray | Black |
| `.btn-success` | Green | Dark gray (`#222`) |
| `.btn-info` | Teal | Medium gray (`#444`) |
| `.btn-warning` | Orange | Dark gray (`#333`) |
| `.btn-danger` | Red | Near-black (`#111`) |
| Links | Bootstrap blue | Black |
| Panel headings | Bootstrap default | Gray background, black text, bold |
| Table headers | Bootstrap default | `#f5f5f5` background, black bold text |
| Labels/badges | Colored | Black/gray spectrum |
| Progress bars | Colored | Black/gray spectrum |
| Alerts | Colored backgrounds | Neutral gray backgrounds, black text |
| Pagination active | Bootstrap blue | Black |
| Form focus | Blue glow | Black border, subtle shadow |
| Selection highlight | Browser default | Black background, white text |

The result is that YaCy's admin interface appears as a clean, monochrome
application that visually matches the .condo branding, while the search page
retains its own distinct blue/green color scheme for category chips and match
indicators.

## Java Startup

### Use `start.sh`

The launcher script `./start.sh` starts both YaCy and the .condo Python server,
waits for both to come up, and prints status. Use `./start.sh --stop` to halt
both. The rest of this section documents what `start.sh` does internally.

### The Launcher Bug

YaCy ships with a launcher script at `/opt/yacy/yacy` (or `/usr/share/yacy/yacy`
depending on the installation).  This script has a quoting bug in how it
constructs the Java command line: it passes a literal `"-"` as an argument to
the JVM, which causes a startup error.  The exact problematic line varies by
version, but the effect is that running `./yacy` fails silently or produces
obscure Java errors. `start.sh` runs the equivalent `java` command directly to
avoid the bug.

### Manual Startup Command

Instead of using the launcher, YaCy can be started directly with the `java`
command:

```bash
cd /usr/share/yacy
CLASSPATH=$(find lib -name "*.jar" | tr '\n' ':')
sudo -u yacy java -server -Xss256k -Xmx512m \
  -Djava.net.preferIPv4Stack=true \
  -Djava.awt.headless=true \
  -classpath "$CLASSPATH" net.yacy.yacy
```

### Classpath Construction

YaCy's `lib/` directory contains dozens of JAR files (Solr, Lucene, Jetty,
etc.).  The `find lib -name "*.jar" | tr '\n' ':'` command constructs a
colon-separated classpath from all of them.  This is equivalent to what the
launcher script does, minus the quoting bug.

### JVM Flags

| Flag | Purpose |
|------|---------|
| `-server` | Uses the server JVM which optimizes for long-running processes with better JIT compilation. |
| `-Xss256k` | Sets the thread stack size to 256KB (down from the default 512KB-1MB).  YaCy creates many threads; smaller stacks reduce memory usage. |
| `-Xmx512m` | Limits the Java heap to 512MB.  Sufficient for a personal directory with a few hundred indexed pages.  Increase if indexing thousands of pages. |
| `-Djava.net.preferIPv4Stack=true` | Forces IPv4.  Prevents issues on dual-stack systems where YaCy might bind to IPv6 and become unreachable from `localhost`. |
| `-Djava.awt.headless=true` | Disables AWT/Swing GUI support.  YaCy includes some GUI code that would otherwise try to open windows on a headless server. |

### Running as the yacy User

The `sudo -u yacy` prefix runs YaCy as a dedicated `yacy` system user.  This
ensures:

- YaCy cannot read/write files outside its own directory
- The Solr index files are owned by `yacy:yacy`
- Log files and PID files have consistent ownership

### Starting the .condo Console

The companion Python server must also be running. The simplest way is the
launcher:

```bash
cd ~/condo
./start.sh             # starts both .condo (8787) and YaCy (8090)
./start.sh --stop      # halts both
```

Or run only the Python side directly:

```bash
cd ~/condo
python3 server.py &
```

This starts the .condo console on port 8787 (HTTP) and a UDP discovery
responder on port 8788 for native clients.  It serves the admin panel, the
API, the Sphinx documentation, and the public pages.

## Troubleshooting

### YaCy Dies Silently

YaCy tends to stop running after periods of inactivity without any visible
error.  There is no systemd service or watchdog in place.

**Symptoms:**

- The search page at `http://localhost:8090` returns "Connection refused"
- The .condo console still works (port 8787) but domain cards show no data
  or fail to load category chips

**Check:**

```bash
pgrep -f net.yacy.yacy
```

If this returns nothing, YaCy is not running.

**Restart:**

```bash
cd ~/condo
./start.sh                # restart both YaCy and .condo
```

**Check logs:**

```bash
tail -100 /tmp/condo-yacy.log /usr/share/yacy/DATA/LOG/yacy00.log
```

Common causes of silent death:

- Out-of-memory (increase `-Xmx` if the log shows `java.lang.OutOfMemoryError`)
- Port conflict (another process grabbed port 8090)
- Disk full (Solr index can grow large)

### Clearing the Index

If the index becomes corrupted, contains unwanted P2P data, or you want to
start fresh:

```bash
# 1. Stop YaCy
pkill -f net.yacy.yacy
sleep 3

# 2. Delete the Solr index segments
rm -rf /usr/share/yacy/DATA/INDEX/freeworld/SEGMENTS/*

# 3. Restart YaCy
cd /usr/share/yacy
CLASSPATH=$(find lib -name "*.jar" | tr '\n' ':')
sudo -u yacy java -server -Xss256k -Xmx512m \
  -Djava.net.preferIPv4Stack=true \
  -Djava.awt.headless=true \
  -classpath "$CLASSPATH" net.yacy.yacy &

# 4. Re-crawl all sites
curl http://localhost:8787/api/crawl-all
```

:::{warning}
Deleting `SEGMENTS/*` destroys the entire search index.  All sites will need
to be re-crawled.  Use the "Crawl All Sites" button in the admin panel or call
`GET /api/crawl-all` after restarting.
:::

### .condo Console Not Responding

If the admin panel at `http://localhost:8787` is down:

```bash
pgrep -f 'python3 server.py'
```

If nothing is returned, restart:

```bash
cd ~/condo
python3 server.py &
```

### Port Conflicts

| Service | Default Port | Check |
|---------|-------------|-------|
| YaCy | 8090 | `ss -tlnp \| grep 8090` |
| .condo Console | 8787 | `ss -tlnp \| grep 8787` |

If a port is in use by another process, either kill that process or change the
port:

- YaCy: edit `yacy.conf` setting `port=8090` (requires reapplying all
  `localhost:8090` references in the HTML files)
- .condo: run `python3 server.py --port 9000` (requires reapplying all
  `localhost:8787` references in the HTML files and JavaScript)

### CORS Issues

If the browser console shows CORS errors when the search page tries to fetch
from the .condo API, check that both services are running on the expected ports.
The `_json()` method in `server.py` explicitly allows cross-origin requests from
`http://localhost:8090` and `http://localhost:8787`.

## CSV Export & Import

The .condo admin panel provides CSV export and import for the site registry.

### Export

Click **Export CSV** on the Sites tab (or `GET /api/export`).  Downloads a
file with one row per site:

```
url,title,categories,keywords,priority
https://guide.example.com,Portal Usage Guide,documentation,testing;portal;guide;bugs,10
```

- Categories and keywords are semicolon-separated within their columns.

### Import

Click **Import CSV** on the Sites tab.  Select a `.csv` file.  A dialog asks
which mode to use:

- **Replace** --- wipes all existing sites and loads only the CSV data.
- **Add** --- appends new sites from the CSV.  Sites whose URL already exists
  are skipped (no duplicates).

The CSV must have a header row with columns: `url`, `title`, `categories`,
`keywords`, `priority`.

### API

- `GET /api/export` --- returns the CSV file as a download.
- `POST /api/import` --- body: `{"csv": "...csv text...", "mode": "add"|"replace"}`.
  Returns `{"ok": true, "imported": N, "mode": "..."}`.

:::{tip}
Use CSV export before making bulk changes.  If something goes wrong, re-import
the exported file in "replace" mode to restore the previous state.
:::

## Summary of All Modified Files

| File | Type | What Changed |
|------|------|--------------|
| `DATA/SETTINGS/yacy.conf` | Config | P2P disabled, branding cleared, logo paths changed |
| `htroot/env/templates/metas.template` | Template | Added `condo.css` stylesheet link, changed favicon |
| `htroot/env/templates/simpleSearchHeader.template` | Template | Replaced navigation with `.condo` logo + language toggle |
| `htroot/env/condo.css` | CSS | Black/monochrome theme for admin pages (scoped to exclude search) |
| `htroot/env/grafics/condo-favicon.svg` | Asset | Custom favicon |
| `htroot/env/grafics/condo-logo-large.svg` | Asset | Large logo for home page |
| `htroot/env/grafics/condo-logo-small.svg` | Asset | Small logo for headers |
| `htroot/yacysearch.html` | HTML+JS+CSS | Domain cards, pin/compare, i18n, P2P hiding |
| `htroot/yacysearchtrailer.html` | HTML+JS+CSS | Multi-select category/keyword sidebar with translation |
| `htroot/index.html` | HTML+JS | Home page directory, category tags, admin link |
| `htroot/condo-admin.html` | HTML+JS+CSS | Unified admin page on port 8090 |
