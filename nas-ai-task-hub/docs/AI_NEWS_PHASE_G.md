# AI News Phase G: API, search, and administration

## Delivered surface

- `/api/articles` supports opaque cursor pagination, deterministic ordering, text query, source, country, language, source kind, category, AI status, and ISO-8601 time filters.
- `/api/articles/{id}`, `/api/analyses/{id}`, `/api/events`, `/api/events/{id}`, `/api/sources`, `/api/countries`, and `/api/categories` expose the public domain model.
- Cacheable public GET responses use strong ETags and short `Cache-Control` lifetimes. Mutable and administrative responses remain `no-store`.
- `/admin` and `/api/admin/*` cover source configuration and immutable dated
  license reviews, source pause/resume, collection runs, failed examples,
  retries, manual reparsing, model/cost/queue/storage metrics, and audit records.
- A source can enter `verified` only through the confirmed license-review
  endpoint described in `AI_NEWS_LICENSE_REVIEW.md`; ordinary source edits are
  fail-closed and cannot bypass that gate.

## Security boundary

Administrator requests require a dedicated bearer token read from
`/run/secrets/ai_news_admin_token`. Production must not reuse the AI Hub token.
Every successful mutation stores actor, action, target, request ID, remote
address, timestamp, and structured detail in `admin_audit_log`.

License verification, source pause, collection runs, retries, and manual
reparsing require the exact `X-Confirm-Action` value returned by the UI flow.
Missing or mismatched confirmation fails closed.

## Search backends

The current single-NAS SQLite store provides a parameterized compatibility
query so the API and user experience can be exercised now. It reports
`searchBackend=sqlite_compat`; it is not accepted as completion of P-057.

`docs/migrations/001` through `003` define the PostgreSQL 16 generated
`tsvector`, weighted title/body/entity/source document, entity/alias maintenance
triggers, GIN index and stable feed cursor index. `PostgresArticleSearch`
implements the same filters and cursor using parameterized
`websearch_to_tsquery`; `scripts/ai-news-postgres.py` plans, checksum-locks,
applies and verifies the migrations, then runs measured smoke queries. See
`docs/AI_NEWS_POSTGRES_SEARCH.md`. P-057 remains in progress until this path is
executed and measured on the real PostgreSQL deployment.

## Verification

`tests/test_news_search_admin.py` covers cursor continuity, combined filters,
event membership, invalid cursors, ETag 304 behavior, administrator rejection,
high-risk confirmation, source editing, audit persistence, and manual reparse
state reset.
PostgreSQL contract tests additionally cover non-interpolated hostile query
text, combined filters, row decoding, backend reporting, migration ordering,
checksums and SQL splitting across dollar-quoted trigger functions.
