
# Quadratic Voting Score

The ranking system uses a quadratic voting-inspired formula at two levels to
prevent gaming: **cross-site** (a keyword shared by many sites contributes
less) and **per-site** (a site with many matching keywords gets diminishing
returns per keyword).

## Cross-Site Penalty

For a keyword `k` in category `c`:

```
cross_site_score(k, c) = 1 / sqrt(frequency)
```

Where `frequency` is how many sites share that keyword within the same
category.

| Sites sharing keyword | Score per site |
|-----------------------|---------------|
| 1 | 1.000 |
| 2 | 0.707 |
| 4 | 0.500 |
| 9 | 0.333 |
| 16 | 0.250 |

This prevents a keyword from being spammed across multiple sites in a
category.

**Implementation:** `quadratic_keyword_score()` in `server.py` (line ~132).
Called during `compute_directory()` when computing per-category scores for
each domain.  The frequency table is built by `keyword_frequency()` which
counts how often each keyword appears across all sites in each category.

## Per-Site Penalty

For a site with `n` keywords matching a category:

```
site_penalty(n) = 1 / sqrt(n)
```

| Matching keywords | Credit per keyword |
|-------------------|--------------------|
| 1 | 1.000 |
| 2 | 0.707 |
| 4 | 0.500 |
| 9 | 0.333 |

This prevents a single site from spamming a category by adding many keywords.

**Implementation:** `quadratic_site_penalty()` in `server.py` (line ~142).
Applied as a multiplier on each keyword's cross-site score during the
per-page scoring loop in `compute_directory()`.

## Combined Score

For each page under a domain, the score in a category is computed as:

```python
matching = [kw for kw in page_keywords if kw in category_keywords]
site_pen = 1 / sqrt(len(matching))
score = sum(
    cross_site_score(kw, category) * site_pen
    for kw in matching
)
if page is explicitly in category:
    score += len(category_keywords) * 0.3
```

:::{note}
The two penalties multiply together.  A keyword used by 4 sites on a page
with 4 matching keywords scores `0.5 × 0.5 = 0.25` — one quarter of what
it would score if it were unique to one site and that site's only match.
:::

## Domain Score Aggregation

Sites are grouped by hostname.  Subdomains are treated as separate domains
(`docs.example.com` ≠ `www.example.com`), but paths collapse to the host
(`example.com/a` and `example.com/b` both count under `example.com`). Sites
flagged `_dormant: true` (added by the discovery pipeline but not yet
validated) are excluded from `compute_directory()`.

For each domain:

1. Average all page scores → raw domain score for this category
2. **Relative normalization:** after computing raw scores for all domains,
   each category is normalized so the best-scoring domain gets **10.0** and
   all others are scaled proportionally (`raw / max_raw × 10`). Sites with
   no meaningful match score **0** and the category is hidden from their card
3. Overall rating = mean of non-zero category scores, clamped to 1--10

This means scores are always relative to the current database. If a new site
is added that better matches a category, existing scores adjust downward
automatically.

**Implementation:** `compute_directory()` in `server.py`. Raw scores are
computed per-domain, then a normalization pass finds the per-category maximum
and scales all scores to the 1--10 range.

## Color Mapping

Category scores are mapped to colors using HSL:

```
hue = score × 12    (0 = red, 60 = yellow, 120 = green)
```

A score of 0 renders red, 5 renders yellow, 10 renders green.

## Similarity (Pin & Compare)

Match percentage between two domains combines:

- **70% keyword similarity** — Jaccard index: `|A ∩ B| / |A ∪ B|`
- **30% category overlap** — same Jaccard formula on category sets

**Implementation:** computed in the `/api/directory` endpoint handler when
`pin` parameter is provided.

## AND Filtering

When multiple categories or keywords are selected:

- **Categories:** a site must belong to ALL selected categories
  (`filter_cats.issubset(site_categories)`)
- **Keywords:** a site must match ALL query terms (each term can match via
  translation — see bilingual search)

**Implementation:** filter logic in `compute_directory()` after directory
is built, before sorting.

## Query Relevance Scoring

When a search query is provided (via the `q` parameter), each domain receives a
`query_score` in addition to its category scores.  The query score is computed
as follows:

1. **Term expansion** — each query term is expanded with up to 3 JMdict
   translations (see [Bilingual Search](translation.md)).
2. **Keyword matching** — for each expanded term variant, if it matches any
   of the domain's keywords, the cross-site quadratic penalty is applied per
   category.
3. **Hostname bonus** — if any variant appears in the domain's hostname, a
   bonus of 2.0 is added.
4. **Title bonus** — if any variant appears in the domain's title, a bonus of
   1.5 is added.
5. **AND gate** — all original query terms must match at least one variant.
   Domains that fail this check are removed entirely.

After filtering, results are sorted by `(query_score, rating)` in descending
order.

## Worked Example

Consider a search for "billing" with these registered sites:

- **Site A**: keywords `[billing, invoice, payment]`, categories `[tools]`
- **Site B**: keywords `[billing, admin]`, categories `[tools]`
- **Site C**: keywords `[chat, messaging]`, categories `[communication]`

Frequency of "billing" in category "tools" = 2.

```
Site A:
  cross_site_score("billing", "tools") = 1 / sqrt(2) = 0.707
  site_penalty(3 matching) = 1 / sqrt(3) = 0.577
  keyword contribution = 0.707 * 0.577 = 0.408
  query_score ≈ 0.408

Site B:
  cross_site_score("billing", "tools") = 1 / sqrt(2) = 0.707
  site_penalty(2 matching) = 1 / sqrt(2) = 0.707
  keyword contribution = 0.707 * 0.707 = 0.5
  query_score ≈ 0.5

Site C:
  No "billing" keyword match → filtered out (AND gate fails)
```

Site B ranks higher because it has fewer total keyword matches (less dilution
from the per-site penalty).
