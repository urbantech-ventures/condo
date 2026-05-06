
# Categories & Keywords

The .condo admin panel at `http://localhost:8787` manages two things: **categories**
(high-level groups) and **sites** (individual URLs with keywords).

## Categories

Each category has:

- **Slug** --- URL-friendly identifier (e.g. `documentation`, `tools`).
  Auto-generated from the name: lowercased, spaces replaced with hyphens.
- **Description** --- free text explaining what the category covers.
- **Keywords** --- terms associated with this category.  These are matched
  against site keywords to compute per-category scores.

Categories appear in the sidebar of the search page.  Clicking one or more
filters the directory to show only matching sites (AND logic).

## Sites

Each site has:

- **URL** --- the root URL.  The hostname is extracted for domain grouping.
- **Title** --- display name shown in the directory card.
- **Priority** --- 1--10, used as a tiebreaker when scores are equal.
- **Categories** --- which categories this site belongs to (checkboxes).
- **Keywords** --- free-form tags describing the site's content.

## How They Interact

A site's score in a given category depends on three factors:

1. **Keyword overlap** --- how many of the site's keywords match the
   category's keywords, weighted by the quadratic formula.
2. **Explicit membership** --- whether the site is directly assigned to the
   category (adds a bonus).
3. **Keyword rarity** --- keywords shared by many sites contribute less
   (quadratic diminishing returns).

:::{tip}
For best results, give each site 3--8 specific keywords.  Generic
keywords like "website" add noise.  Specific keywords like "billing",
"crm", or "kanban" produce sharper category distinctions.
:::

## Managing via the .condo Admin Panel

### Adding a site

1. Open `http://localhost:8787`
2. Fill in URL, Title, and Priority
3. Check the relevant categories
4. Type keywords one at a time, pressing Enter after each
5. Click "Save Site"

The site is automatically submitted to YaCy for crawling.

### Adding a category

1. Switch to the "Categories" tab
2. Enter a slug (e.g. `infrastructure`) and description
3. Add keywords that define this category
4. Click "Add Category"

### Crawling

Click "Crawl All Sites in YaCy" on the Sites tab to resubmit all registered
sites to YaCy's crawler.  For individual crawls, use YaCy's built-in crawler
at `http://localhost:8090/Crawler_p.html`.

## Data Storage

All site and category data is stored in `sites.json` in the project directory.
The file is plain JSON and can be edited directly if needed.  The .condo console
reads and writes it on every request --- no caching, no database.

Sites added by the [discovery pipeline](discover.md) carry an extra
`_dormant: true` flag until their TF-IDF keywords confirm a category match;
the search/home page hides dormant sites. Discovered entries also carry
`_discovered: true` and `_source: 'wikidata' | 'realestate' | 'yacy'`.

```json
{
  "categories": {
    "tools": {
      "description": "Internal tools and admin panels",
      "description_ja": "内部ツールと管理パネル",
      "slug_ja": "物の具",
      "keywords": ["admin", "dashboard", "panel"],
      "keywords_ja": {"admin": "アドミン", "dashboard": "前板"}
    }
  },
  "sites": [
    {
      "url": "https://example.com",
      "title": "Example",
      "categories": ["tools"],
      "keywords": ["admin", "dashboard"],
      "keywords_ja": {"admin": "アドミン", "dashboard": "前板"},
      "priority": 8
    }
  ]
}
```

### Auto-Translation Fields

When a site or category is created through the admin panel API, several
additional fields are automatically populated using the JMdict dictionary:

| Field | Stored On | Description |
|-------|-----------|-------------|
| `keywords_ja` | Sites and categories | Map of English keyword to its best Japanese translation |
| `slug_ja` | Categories | Japanese translation of the category slug |
| `description_ja` | Categories | Japanese translation of the category description |

These translations are returned in the `/api/directory` response and used by
the search page JavaScript to display Japanese labels when the language is set
to JA.  See [Internationalization](i18n.md) for details on how translations are
used at render time.

## Best Practices

### Keyword Selection

- Use 3--8 specific keywords per site.  Too few means the site scores poorly;
  too many dilutes each keyword's contribution via the per-site quadratic
  penalty.
- Avoid generic keywords like "website" or "page" --- they match too broadly
  and add noise.
- Use domain-specific terms like "billing", "crm", "kanban", "dns" that
  sharply distinguish what a site is about.

### Category Design

- Define categories around broad functional areas (e.g., "tools",
  "documentation", "infrastructure") rather than individual technologies.
- Give each category 4--8 keywords that capture the essence of the group.
- A site can belong to multiple categories.  This is useful for tools that
  span domains (e.g., a CI system that is both "development" and
  "infrastructure").

### Priority Guidance

Priority (1--10) is used as a tiebreaker when two sites have equal scores.

| Priority Range | Guidance |
|---------------|----------|
| 9--10 | Core tools used daily (main portal, documentation) |
| 6--8 | Important but not primary (task boards, monitoring) |
| 3--5 | Supplementary or rarely used tools |
| 1--2 | Archived or deprecated sites kept for reference |
