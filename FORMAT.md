# YaCy Search — Site Configuration Format

## File: `sites.json`

The `sites.json` file defines categories and sites for the search engine to index and rank.

### Structure

```json
{
  "categories": {
    "category-slug": {
      "description": "Human-readable description",
      "keywords": ["keyword1", "keyword2", "..."]
    }
  },
  "sites": [
    {
      "url": "https://example.com",
      "title": "Site Title",
      "categories": ["category-slug1", "category-slug2"],
      "keywords": ["custom", "keywords", "for", "this", "site"],
      "priority": 10
    }
  ]
}
```

### Fields

#### Categories

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `description` | string | yes | What this category contains |
| `keywords` | array of strings | yes | Keywords that match this category |

#### Sites

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `url` | string | yes | Full URL to index (must include https://) |
| `title` | string | yes | Display name for the site |
| `categories` | array of strings | yes | Category slugs this site belongs to |
| `keywords` | array of strings | yes | Extra keywords for ranking this site |
| `priority` | integer (1-10) | yes | Ranking priority (10 = highest) |

### Adding a new site

1. Add a category to `categories` if needed
2. Add the site to the `sites` array
3. Run `yacy-manage reload` to re-index

### Adding a new category

1. Add to the `categories` object with a slug, description, and keywords
2. Assign existing or new sites to the category
3. Run `yacy-manage reload` to update

### Example: Adding a wiki

```json
{
  "url": "https://wiki.archlinux.org",
  "title": "Arch Wiki",
  "categories": ["documentation"],
  "keywords": ["arch", "linux", "pacman", "wiki", "packages"],
  "priority": 7
}
```
