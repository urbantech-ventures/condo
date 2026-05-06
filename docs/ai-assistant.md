
# AI Assistant

The search page includes a floating AI assistant that helps users find sites
using natural language.  It appears as a dark circular button in the
bottom-right corner of the search page.

## How It Works

The assistant is **not** a large language model.  It is a rule-based pattern
matcher that parses user questions and queries the local `.condo` directory API
to find relevant results.

```
User question → keyword extraction → API query → formatted response
```

The assistant understands these query types:

| Pattern | Example | What it does |
|---------|---------|--------------|
| "similar to X" | "similar to guide" | Pins the named site and returns top matches |
| "sites in category X" | "sites in tools" | Filters by category |
| "sites with keyword X" | "sites with billing" | Searches by keyword |
| "what categories" | "what categories exist?" | Lists all categories |
| "what keywords" | "what keywords are there?" | Lists top keywords |
| free text | "documentation" | Keyword search |

## Implementation

The assistant is implemented entirely in client-side JavaScript, appended to
`yacysearch.html`.  It consists of:

- **Floating action button** (`#ai-fab`) — fixed position, bottom-right,
  `.condo` black (`#171717`)
- **Chat popup** (`#ai-popup`) — 380px wide modal with header, message area,
  and input
- **Message parsing** — regex-based extraction of intents and parameters
- **API calls** — fetches from `http://localhost:8787/api/directory` and
  `/api/sites` with appropriate filters
- **Response formatting** — renders site cards with category chips and scores

## i18n

The assistant UI supports all three languages (EN/JA/ZH):

| Element | EN | JA | ZH |
|---------|----|----|-----|
| Title | .condo Assistant | .コンド アシスタント | .condo 助手 |
| Placeholder | Ask about sites... | サイトについて質問... | 询问站点... |
| Send | Send | 送信 | 发送 |

The language follows the global `condo-lang` setting in localStorage.

## Styling

The assistant uses `.condo`'s monochrome palette:

- Header: `#171717` (near-black)
- User messages: `#171717` background, white text
- Bot messages: `#f0f0f0` background, dark text
- Category chips: same HSL color mapping as domain cards
- Border radius: 10px on popup, 16px on messages

## Files

| File | Lines | What |
|------|-------|------|
| `yacysearch.html` | ~600-1065 | CSS and JS for the popup, appended after the directory script |

## Adding New Intents

To add a new query pattern, edit the `parseIntent()` function in the AI
script block of `yacysearch.html`.  Each intent returns an object with:

```javascript
{type: 'category', value: 'tools'}
{type: 'similar', value: 'guide.example.com'}
{type: 'keyword', value: 'billing'}
{type: 'list_categories'}
{type: 'search', value: 'free text query'}
```

The `handleIntent()` function then calls the appropriate API endpoint and
formats the response as a chat message.
