
# Search Interface

The search interface runs at `http://localhost:8090`.  It is YaCy's built-in
web UI with custom JavaScript and CSS injected into three files.

## Domain Cards

Instead of showing individual page results, the search page displays
**domain cards**.  Each card represents one hostname and shows:

- **Title and hostname** --- linked to the site's URL.
- **Category chips** --- colored badges for each category the site scores in.
  Colors follow a red-to-green gradient based on the score (0 = red,
  5 = yellow, 10 = green).
- **Keywords** --- small tags showing the site's keywords (up to 15).
- **Pin button** --- pins the site for comparison.

When a search query is entered, the domain cards are filtered to show only
sites that match ALL query terms (AND logic).  Sites are sorted by query
relevance score.

## Sidebar Filters

The left sidebar (`yacysearchtrailer.html`) provides two filter modes:

### Categories

Lists all categories from the .condo admin panel.  Click to toggle.  Multiple
selections use AND logic --- only sites belonging to ALL selected categories
appear.  A count badge shows how many categories are active.

### Keywords

Lists all keywords across sites and categories, sorted by frequency.  Click to
toggle.  Multiple selections use AND logic.  Keywords are sent as a
space-separated query to the `/api/directory` endpoint.

Both sections have a "Clear all" link to reset the selection.

## Pin & Compare

Clicking "Pin" on a domain card pins it for comparison.  Multiple sites can be
pinned simultaneously.

When one or more sites are pinned:

1. Pinned cards appear at the top with a blue highlight.
2. Non-pinned cards show **per-pin match percentages** --- individual badges
   for each pinned site showing the similarity score.
3. The **top 3 best matches** (by average similarity across all pins) get a
   green "#1 Best Match" / "#2 Best Match" / "#3 Best Match" badge.
4. Non-pinned cards are sorted by match percentage (highest first).

Clicking "Unpin" removes a site from the comparison.

## How Filtering Works

The JavaScript in `yacysearch.html` maintains a `currentFilter` object:

```
currentFilter = {
  categories: "tools,development",   // from sidebar category clicks
  keywords: "billing admin",          // from sidebar keyword clicks
  query: "portal"                     // from URL ?query= parameter
}
```

On every filter change, the JS calls:

```
GET http://localhost:8787/api/directory?category=tools,development&q=billing+admin&pin=host1,host2
```

The admin API computes the filtered, scored, pinned directory and returns JSON.
The JS replaces the `#dir-results` container with rendered domain cards.

## Home Page Directory

The home page (`index.html`) shows the same domain card layout but without
search filtering.  It displays all registered sites sorted by rating, with
full pin/compare support.  Category buttons above the directory trigger
searches by submitting the category's keywords to the search form.

## Language Toggle

A language toggle button appears in the top-right corner of the navigation bar
on every search page.  It cycles through English, Japanese, and Chinese:

| Click | Transitions From | To |
|-------|------------------|----|
| 1st | English | Japanese |
| 2nd | Japanese | Chinese |
| 3rd | Chinese | English |

When the language changes, the following elements are updated in real time
(no page reload):

- The `.condo` logo text (becomes `.コンド` in Japanese)
- The search button label
- Pin / Unpin button labels on all domain cards
- "Best Match" badge text
- "No Results" message text
- Sidebar section headers ("Categories" / "Keywords")
- Sidebar category names (using cached translations from `/api/translate`)
- Sidebar keyword labels (using cached translations from `/api/translate`)
- Sidebar "Clear all" links

The current language is persisted in `localStorage` under the key
`condo-lang`, so it survives page reloads and navigation between pages.

## Data Flow

The complete data flow for a search query:

```
1. User enters "billing" in the search box
2. URL becomes: /yacysearch.html?query=billing&resource=local
3. yacysearch.html JS reads ?query= parameter
4. JS calls: GET http://localhost:8787/api/directory?q=billing
5. server.py expands "billing" → ["billing", "課金", "かきん"]
6. server.py calls compute_directory(query="billing")
7. Each domain is scored against the expanded terms
8. Domains not matching ALL terms are filtered out
9. Results sorted by (query_score, rating) descending
10. JSON response returned with scored directory
11. JS renders domain cards in the #dir-results container
12. YaCy's default #resultscontainer is hidden
```

When sidebar filters are active, the flow adds category and keyword parameters:

```
GET /api/directory?q=billing&category=tools,development&pin=host1,host2
```

## Cross-Origin Architecture

The search UI runs on port 8090 (YaCy) but fetches data from port 8787
(.condo console).  This creates a cross-origin request situation.  The .condo
console handles this by:

1. Checking the `Origin` header on each request.
2. Setting `Access-Control-Allow-Origin` to the requesting origin if it is
   `localhost:NNNN`, an RFC1918 LAN IP, or listed in `CONDO_ALLOWED_ORIGINS`.
3. Setting `Access-Control-Allow-Credentials: true` to allow session cookies.
4. Responding to `OPTIONS` preflight requests with the appropriate CORS headers.

This means the injected JavaScript in YaCy's pages can fetch from the .condo
API with credentials (for admin-only features) without browser CORS errors,
and a native client running on the LAN gets the same treatment without any
extra config.

## URL hook: `?show=h1,h2,...`

`yacysearch.html` also accepts a `show` query parameter. When present, the
JavaScript filters the directory response to only those hostnames, clears the
search input, and shows a "Showing N matched sites --- Show all sites" banner.
The .condo terminal links to `http://localhost:8090/yacysearch.html?show=...`
to deep-link curated subsets. See
[YaCy Configuration → URL Hook](yacy-config.md).
