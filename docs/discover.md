
# Discovery Pipeline

The discovery pipeline grows the directory automatically. Admins seed a category
with a few keywords; the pipeline searches the YaCy P2P network for matching
sites, imports them as dormant entries, lets YaCy peers crawl them in the
background, then runs local TF-IDF and batched AI categorization to fill in
keywords, categories, and translations.

The whole flow runs as a background worker (`discovery.py`) inside `server.py`.
You can also drive it manually from the admin UI or the JSON API.

## Stages

1. **Pick a category and seed keywords** in `/admin → Discover`. The category
   may already exist or be brand new.

2. **AI keyword expansion** *(optional, requires `GROQ_KEY`)*. Click "Expand
   with AI" and Groq returns ~20 single-word lowercase keywords related to
   your seeds. They are merged into the category.

3. **Pick a target site count**: 100 / 500 / 1 000 / 2 000 / 5 000.

4. **Source selection**. Any combination of:
   - **YaCy P2P** --- live search of the YaCy peer network.
   - **Wikidata** --- SPARQL + Wikidata entity API for verified companies.
   - **Real-estate DB** --- a local curated list of ~5 500 property/REIT/
     capital-firm sites (`real_estate_db.json`).

5. **Import as dormant**. Matching hosts are appended to `sites.json` with
   `_dormant: true` and `_discovered: true`. Dormant sites do not appear on
   the search/home page.

6. **YaCy crawls them** in the background. Because `crawlOrder=on` is set in
   `yacy.conf`, peers also help index the URLs and push the resulting Solr
   docs back via DHT receive.

7. **Local TF-IDF keyword extraction**. Every 10 minutes the discovery worker
   pulls all hostnames out of YaCy's Solr index, finds new ones, and runs
   TF-IDF over their indexed content (`extract_keywords_tfidf`) to produce up
   to 30 keywords per site. No AI calls per site --- this step is free.

8. **Batched AI categorization**. Every 1 hour, up to 50 queued sites are sent
   to Groq in a single call (`batch_categorize`) which returns categories,
   `keywords_ja`, `keywords_zh`, plus FR/IT/DE/KO/ES translations. This is
   ~50× cheaper than per-site calls.

9. **Keyword refresh + dormant wake**. Every 2 hours the worker:
   - Re-extracts TF-IDF keywords for existing sites whose Solr content has
     changed (peer index pushes update the local Solr automatically).
   - Looks at every site marked `_dormant`. If its extracted keywords overlap
     with its assigned category's keywords, the dormant flag is removed and
     the site joins the live directory.

10. **Site cap**. Discovery stops once `sites.json` reaches **20 000 sites**
    (`SITE_CAP` in `discovery.py`). The worker logs a "site cap reached"
    message and skips further imports until you delete sites or raise the cap.

## Worker timing

| Constant | Value | What runs |
|----------|-------|-----------|
| `P2P_INTERVAL` | 1800 s (30 min) | `run_p2p_discovery()` --- search peers using category keywords, submit found URLs for local crawl |
| `DISCOVERY_INTERVAL` | 600 s (10 min) | `run_discovery_cycle()` --- pull new hosts from Solr, TF-IDF, queue for AI |
| `BATCH_INTERVAL` | 3600 s (1 hr) | `run_batch_cycle()` --- send up to `BATCH_SIZE = 50` queued sites to Groq |
| `REFRESH_INTERVAL` | 7200 s (2 hr) | `refresh_keywords_from_solr()` + `wake_dormant_sites()` |

These run inside a single daemon thread started by `discovery.start_worker()`
when `server.py` boots.

## Manual seed crawl

Skip the P2P step and submit a specific URL for a deep crawl:

```bash
curl -X POST -H 'Content-Type: application/json' -b 'session=<admin>' \
  http://localhost:8787/api/discovery/seed \
  -d '{"url":"https://example.com","depth":3}'
```

Or from the CLI:

```bash
python3 discovery.py seed https://example.com 3
```

`depth` is 1-5. The crawl follows external links (`crawlingQ=true`) but stays
local-only (`crawlOrder=off` for seeds).

## Manual cycles

```bash
# Inside the admin UI: "Run discovery" / "Run batch" buttons.
# Or via API (admin auth required):
curl -X POST -b 'session=<admin>' http://localhost:8787/api/discovery/run
curl -X POST -b 'session=<admin>' http://localhost:8787/api/discovery/batch

# Or standalone:
python3 discovery.py discover    # one discovery cycle
python3 discovery.py batch       # one batch categorization
python3 discovery.py status      # show pipeline status
python3 discovery.py tfidf <host>  # debug TF-IDF on one host
```

## Status dashboard

`GET /api/discovery/status` (admin-only) returns:

```json
{
  "solr_hosts": 8421,        // distinct hostnames in Solr
  "known_sites": 4733,        // entries in sites.json
  "site_cap": 20000,
  "new_in_solr": 312,         // hostnames in Solr but not yet in sites.json
  "queue_pending": 47,        // entries waiting for AI categorization
  "queue": [ ... first 20 ... ]
}
```

The admin Discover tab polls this every few seconds and renders progress.

## Queue file

The categorization queue is persisted to `discovery_queue.json` in the project
directory. Each entry looks like:

```json
{
  "hostname": "example.com",
  "title": "Example",
  "keywords": ["...", "..."],
  "added_at": "2026-05-06T12:34:56+00:00"
}
```

Discovery workers append; batch workers consume. You can edit or empty the file
between cycles --- the worker reloads it each pass.

## How matches are accepted

Not every site that turns up in P2P or Wikidata gets imported. The
`/api/discover/auto` endpoint (the "Run Discovery" button) applies a relevance
gate per site:

- **Wikidata / real-estate sources** pass if any of these holds:
  - The site already carries a category tag matching your category, or
  - 2+ category keywords appear in its TF-IDF top words, or
  - 2+ category keywords (length ≥ 5) appear in its title, or
  - 1 title hit + 1 description hit, or
  - 1 title hit + 1 keyword overlap.

- **Raw YaCy P2P** is stricter --- it needs 2+ TF-IDF keyword overlap **or** 2+
  title word hits.

Sites that fail the gate are dropped silently; nothing pollutes `sites.json`.

## P2P discovery details

`run_p2p_discovery()` builds a search-term set from every category's slug and
top 5 keywords, queries YaCy with `resource=global&maximumRecords=20`, and
collects new hostnames. Up to 50 URLs per cycle are submitted back to local
YaCy for indexing (`crawlingDepth=0`, `directDocByURL=true`,
`crawlOrder=off`) so the indexing happens on your node, not a peer's.

Peer index pushes also flow in passively because YaCy is configured with
`indexReceiveBlockBlacklist=false` --- see [YaCy Configuration](yacy-config.md).

## Translations

When the batch worker (`batch_categorize`) hands a site batch to Groq, the
prompt asks for translations in JA / ZH / FR / IT / DE / KO / ES, all in a
single call. Results are merged into each site as `keywords_ja`, `keywords_zh`,
etc., and into newly-suggested categories under their `slug_ja`, `slug_zh`, ...
fields.

Categories can also be re-translated by themselves:

```bash
curl -X POST -b 'session=<admin>' -H 'Content-Type: application/json' \
  http://localhost:8787/api/discover/translate \
  -d '{"category":"renewable-energy","keywords":["solar","wind","battery"]}'
```

## CLI reference

```bash
python3 discovery.py tfidf [hostname]   # test TF-IDF on a host
python3 discovery.py discover           # one discovery cycle
python3 discovery.py batch              # one batch categorization
python3 discovery.py seed <url> [depth] # submit seed URL
python3 discovery.py status             # pipeline status
```

## Tuning

Edit `discovery.py` at the top of the file:

```python
SITE_CAP = 20_000
BATCH_SIZE = 50
DISCOVERY_INTERVAL = 600    # 10 min
BATCH_INTERVAL = 3600       # 1 hr
P2P_INTERVAL = 1800         # 30 min
REFRESH_INTERVAL = 7200     # 2 hr
```

Restart `server.py` to pick up changes.
