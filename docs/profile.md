
# Profile

`/profile` is the user-facing dashboard. It shows the signed-in user's email,
their selected interest categories, the digest frequency, top recommendations
per interest, financial insights for matched companies, saved comparisons,
notifications, and a floating bubble visualization of all interests.

## Layout

The page is split into two columns:

- **Left** --- vertical stack of sections (interests, digest frequency,
  recommendations, financial insights, saved comparisons, notifications,
  log-out).
- **Right** --- the floating bubble map.

## Interests

Searchable list of all categories defined in `sites.json`. Type into the search
box to filter; click a category to add it; click the X chip to remove it.
Selected interests are shown as colored pills.

The list is saved server-side (`POST /api/profile`) keyed to the user. Saving
also fires a toast and refreshes the recommendation list.

If this is the user's **first** time setting interests (i.e. their profile has
empty interests), a welcome email is sent in a background thread:

```python
threading.Thread(target=mailer.send_welcome,
    args=(user['id'], user['username'], email_addr, interests),
    daemon=True).start()
```

## Email digest frequency

A row of three pills: **Daily / Weekly / Monthly**. Click to switch.

- **Auto-saves** on click --- no separate save button.
- The same `POST /api/profile` payload carries `email_freq`.

The mailer worker (`mailer.py`) checks the user's `last_email` timestamp every
hour and sends a digest if the frequency interval has passed.

## Recommendations per interest

For each interest category, the server (`/api/profile` on `GET`) builds a top-5
list of matching directory sites:

```python
for cat_slug in profile['interests']:
    cat_kws = set(category.keywords)
    scored = []
    for site in sites:
        if site._dormant: continue
        site_cats = set(site.categories)
        site_kws = set(site.keywords)
        if cat_slug in site_cats or len(cat_kws & site_kws) > 0:
            match = len(cat_kws & site_kws)
            scored.append({hostname, title, url, match, categories})
    scored.sort(by=match, desc)
    recommendations[cat_slug] = scored[:5]
```

Dormant sites (`_dormant: true`) are skipped --- they have not been validated
yet by the discovery pipeline.

Each interest renders as its own card with up to 5 site rows.

## Financial insights

If any of the user's interest sites map to a public company, financial cards
appear under "Financial Insights". The mapping is computed by
`GET /api/finance/match-sites` (auth-required):

1. Pull every interest-matched, non-dormant site from `sites.json`.
2. For each hostname, strip `www.` and the TLD to guess the company name.
3. Search Yahoo Finance for that name via `finance.search_ticker(name)`.
4. If the top result is an `EQUITY`, fetch its quote and tag the result with
   `matched_host`.

Up to 20 hosts are checked per call. Each card shows symbol, name, price,
change, volume, 52w high/low, exchange, and a link to `/terminal` for the full
view.

## Saved comparisons

Lists comparisons the user has saved from the search/compare pages. Each row
shows the comparison name, pinned hostnames, and a "View history" link
(`GET /api/comparisons/history?id=...`). See [User Management → Saved
Comparisons](users.md).

## Notifications

Inbox for snapshot-driven alerts ("a new site `host.example.com` matched your
saved comparison X"). The badge in the navbar shows the unread count
(`/api/notifications/count`); the list is `/api/notifications`. Mark-all-read
calls `POST /api/notifications/read` with `{"all": true}`.

## Floating bubble visualization

The right column renders every selected interest as a colored circle in a
physics simulation. Each bubble:

- Is sized by the number of recommendations in that interest.
- Is colored from a fixed palette (red, blue, green, amber, violet, pink,
  teal, orange).
- Floats with a soft repulsion so they do not overlap.
- **Click** scrolls the page to that interest's recommendation card.
- Empty interests render a "Add interests to see them here" placeholder.

The simulation is plain canvas + 2D vector math --- no external library.

## API

| Endpoint | Method | Body | Returns |
|----------|--------|------|---------|
| `/api/profile` | GET | --- | `{email, interests, email_freq, last_email, recommendations: {cat: [...]}}` |
| `/api/profile` | POST | `{email, interests, email_freq}` | `{ok: true}` |
| `/api/finance/match-sites` | GET | optional `?hosts=h1,h2` | `[{symbol, name, price, ..., matched_host}]` |
| `/api/notifications` | GET | --- | recent notification rows |
| `/api/notifications/count` | GET | --- | `{unread: N}` |
| `/api/notifications/read` | POST | `{id: N}` or `{all: true}` | `{ok: true}` |
| `/api/comparisons` | GET | --- | saved comparisons for current user |

See [API reference](api.md) for full schemas.
