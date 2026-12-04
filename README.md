# Document Intelligence & Search

A local document library with CRUD, ranked keyword search and a natural-language query endpoint. All 15 sample documents are fictional.

## Run

Requires Python 3.9 or newer. No packages or API keys to install.

```bash
python3 -m app.server
```

Run from this project directory and open http://127.0.0.1:8000. On Windows, use `python` if `python3` is unavailable. First startup creates `data/documents.db` and seeds the documents. Later runs preserve changes, including deletions.

```bash
python3 -m app.server --port 8001
python3 -m unittest discover -s tests -v
```

Use `--db /path/to/library.db` or `DOCUMENT_DB` to change the database location. Stop with Ctrl+C. To reset the sample data, stop the server, delete `data/documents.db`, then restart. This removes local edits.

## Stack and architecture

SQLite fits the small dataset and avoids a database service. Python's standard HTTP server keeps setup simple for a local assignment. Plain JavaScript is enough for the single-screen interface. This server is intended for local use.

```text
app/database.py        SQLite schema, connections and one-time seeding
app/search.py          tokenization, query expansion and ranking
app/server.py          HTTP routes, validation and errors
static/                search interface, reader, create/edit forms
sample_documents.json  15 fictional documents across 8 categories
tests/test_app.py      ranking and real HTTP integration tests
```

The handler validates a request, reads or updates SQLite, and delegates search to the ranking function. The browser calls these APIs; it does not duplicate search logic.

## Database structure

`documents` contains `id` (integer primary key), `name` (required, case-insensitively unique), `category`, `description`, `content`, `created_at` and `updated_at`. All text fields are required. Timestamps are UTC ISO strings. Updates preserve creation time. SQLite's NOCASE uniqueness covers ASCII case folding only.

The `metadata` table records whether samples have been seeded, so deleting every document does not make them reappear. Each request has its own connection; writes commit in a transaction. SQL uses bound parameters.

## API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/documents` | List document metadata |
| POST | `/documents` | Create |
| GET | `/documents/{id}` | Read full document |
| PUT | `/documents/{id}` | Replace editable fields |
| DELETE | `/documents/{id}` | Delete |
| GET | `/documents/search?q=database` | Keyword search |
| POST | `/documents/query` | Natural-language retrieval |
| GET | `/health` | Check server and database |

POST and PUT require `Content-Type: application/json`. Creating or updating requires exactly these four fields:

```json
{
  "name": "Database Notes",
  "category": "Databases",
  "description": "Notes on relational tables.",
  "content": "Use primary keys and foreign keys to model relationships."
}
```

```bash
curl -X POST http://127.0.0.1:8000/documents/query \
  -H 'Content-Type: application/json' \
  -d '{"query":"Where can I find information about database design?"}'
```

Search responses contain `query`, processed `terms`, `expanded_terms`, `count` and `results`. Each result has `id`, `name`, `category`, `description`, `score`, `snippet`, `matched_terms` and `explanation`. Expanded terms map added words to their original query words. `count` is the returned count, capped at 10, rather than the total number of matches.

Errors use `{"error":"Readable explanation"}`:

| Status | Case |
| --- | --- |
| 400 | Malformed JSON or invalid ID |
| 404 | Missing document or endpoint |
| 405 | Unsupported method on a known route |
| 409 | Duplicate document name |
| 413 | Request body exceeds 256 KB |
| 415 | Body is not application/json |
| 422 | Missing, invalid or oversized fields/query |
| 503 | Database failure |
| 500 | Unexpected server failure |

A valid search with no matches returns 200 and an empty list. Internal failures are logged without exposing details in responses. Queries must be 2–500 characters and include a searchable token of at least two characters. Fields are trimmed and must be non-empty strings: name up to 160 characters, category 80, description 500 and content 50,000.

## Search approach

1. Lowercase text and tokenize English letters/numbers. Remove query stop words and duplicate terms.
2. In Question mode, expand a small explicit synonym map, for example `db → database` and `login → authentication`. Added terms get weight 0.6. Keyword mode does not expand terms.
3. Compute BM25 per field with `k1=1.2` and `b=0.75`. Term frequency saturates and field length is normalized, so long documents do not win just by repeating words.
4. Use document-wide inverse document frequency: `ln(1 + (N - df + 0.5) / (df + 0.5))`.
5. Sum weighted field scores: name **3**, description **2**, category **1.5**, content **1**. Multiply by `0.7 + 0.3 × fraction of original terms matched` to favor query coverage.
6. Keep documents matching at least one original or expanded token. Sort by score descending, then ID ascending for ties, and return at most 10.

This is a field-weighted BM25 variant. Scores measure text relevance, not confidence, and depend on the current corpus. Explanations list matching fields and identify synonym matches. Snippets are taken near the first content match where possible.

Question processing follows query → clean/expand → retrieve → rank → explain. It retrieves documents rather than generating an answer. I kept the synonym map explicit instead of requiring an external model for this dataset.

| Sample query | Expected result |
| --- | --- |
| `database design` | Database Design Basics first |
| `Where can I find information about database design?` | Same document first in Question mode |
| `database` | Multiple ranked results |
| `db schema` | Question mode retrieves database notes through expansion |
| `quantum zebras` | No results |
| `the and` | Validation error: no searchable terms |

## Assumptions and limitations

- Local, trusted, single-user application. Authentication, deployment and production infrastructure are outside scope.
- English tokenization with a small synonym map. No general stemming, typo correction, multilingual support or embeddings.
- OR-based matching means partial matches can appear. The coverage multiplier favors broader coverage, but a token match does not guarantee semantic relevance.
- Search scans all documents per request. This is readable for the sample dataset but does not scale. No pagination.
- SQLite serializes writes. Lock failures after its five-second timeout produce a controlled 503.
- No file uploads; documents are entered as text. Stored text is displayed with text nodes rather than inserted as HTML.
- Concurrent updates use last-write-wins. No history or lost-update protection.

## Tests and improvements

Tests cover expected ranking, field weighting, stable ties, question handling, synonyms, empty matches, CRUD, committed persistence, case-insensitive duplicates, invalid input, missing IDs, body limits, method errors, one-time seeding and a simulated database outage.

With more time I would first add a labeled query set and measure ranking quality, then introduce SQLite FTS5 for indexed retrieval, pagination and optimistic locking for edits. I would consider embeddings if evaluation shows important paraphrases being missed.
