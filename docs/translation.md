
# Multilingual Search & Translation

.condo supports English, Japanese, and Chinese for the user interface, and
English/Japanese for search query expansion.  For the full i18n system
documentation (locale files, language toggle, UI strings), see
[Internationalization](i18n.md).

## Dictionary

The EN↔JA dictionary is built from
[JMdict](https://www.edrdg.org/wiki/index.php/JMdict-EDICT_Dictionary_Project),
the standard free Japanese-English dictionary maintained by the Electronic
Dictionary Research and Development Group (EDRDG). The EN↔ZH dictionary is
built from CC-CEDICT.

The build script (`build_dict.py`) downloads both sources and stores word
pairs in a SQLite database (`dictionary.db`). Run once on initial setup
(~5 minutes); the resulting database is ~50 MB.

```bash
python3 build_dict.py
```

If the file is missing the server still runs --- query expansion just returns
no translations.

### Dictionary stats

- ~1,050,000 word pairs total
- ~200,000 high-frequency entries (tagged `news1`, `ichi1`, `spec1`, `gai1`)
- SQLite indexes on both `en` and `ja` columns for fast lookup

### Frequency priority

JMdict marks common words with priority tags (`news1`, `ichi1`, etc.).  When
looking up translations, results are sorted by frequency so the most common
translation appears first.

## Query Expansion

When a user searches, each query term is expanded with up to 3 translations:

```
User types: "メール"
Expanded to: ["メール", "email", "mail", "e-mail"]
```

A site matches a query term if ANY of its variants match.  The AND logic
applies to the original terms — if the user searches "メール 管理", a site
must match at least one variant of "メール" AND at least one variant of "管理".

**Implementation:** `expand_query()` and `translate_term()` in `server.py`.
Called during `compute_directory()` when the `q` parameter is provided.

## Translation API

### `GET /api/translate?q=term`

Returns translations for a single term.

```json
{"term": "billing", "translations": ["かきん", "課金"]}
```

## UI Internationalization (i18n)

All user-facing strings are stored in `locales.json` with `en`, `ja`, and `zh`
keys.

### `GET /api/locales`

Returns the full locale file.  The frontend reads the browser's language
preference and applies the appropriate translations.

### Adding translations

Edit `locales.json` directly.  Keys are consistent across all three locales:

```
{
  "en": {"sites": "Sites", "categories": "Categories", ...},
  "ja": {"sites": "サイト", "categories": "カテゴリ", ...},
  "zh": {"sites": "站点", "categories": "分类", ...}
}
```

## Sidebar Translation

The search sidebar translates category names and keywords into Japanese on the
fly.  When the sidebar loads, it:

1. Fetches all categories and sites from `GET /api/sites`.
2. For each category slug, calls `GET /api/translate?q=<slug>` and picks the
   first non-ASCII result as the Japanese name.
3. For each keyword, calls `GET /api/translate?q=<keyword>` and picks the
   first non-ASCII result.
4. Caches all translations in `catTranslations` and `kwTranslations` objects.

When the language is switched to Japanese, the sidebar re-renders using the
cached translations.  When switched back to English, it uses the original
slugs and keywords.

:::{note}
The sidebar translation calls happen in parallel using `Promise.all()`.
On a typical installation with 6 categories and 30 keywords, this produces
~36 translation API calls.  Each call is a fast SQLite lookup, so the total
overhead is negligible.
:::

## Dependencies

| Component | Source | Size |
|-----------|--------|------|
| `dictionary.db` | Built from JMdict_e.gz | ~50MB |
| `JMdict_e.gz` | ftp.edrdg.org | ~10MB (download) |
| `locales.json` | Manual | <5KB |
| `build_dict.py` | Local script | ~3KB |

No external Python packages are required — the dictionary uses only
`sqlite3` (stdlib) and the build script uses `xml.etree.ElementTree`
(stdlib).

## Limitations

- The JMdict dictionary covers general Japanese vocabulary.  Domain-specific
  terms (brand names, technical acronyms, product names) may not have
  translations.
- Only EN↔JA translation is supported in query expansion.  Chinese (ZH) is
  supported in the UI strings but not in the dictionary.
- The `translate_term()` function returns at most ~10 results per direction
  and trims to the top 3 per query term.  Very long or ambiguous terms may
  get suboptimal translations.
- Single-character results are discarded to avoid noisy matches (e.g., a
  single kanji that could mean many things).
