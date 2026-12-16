# AI News PostgreSQL Search

The public article API can use PostgreSQL 16 full-text search without changing
its filters or cursor contract. With no PostgreSQL DSN, the service continues to
report `sqlite_compat`. When `AI_NEWS_POSTGRES_SEARCH_DSN` is configured, it
uses `PostgresArticleSearch` and reports `postgresql_fts`.

This is an explicit activation switch. Synchronizing source files, applying a
migration to a copy, or passing fake-connection tests does not prove a real
PostgreSQL deployment.

## Runtime Contract

- Search input is passed only as Psycopg parameters to
  `websearch_to_tsquery('simple', %s)`; it is never interpolated into SQL.
- Title, content, source and denormalized entity names use weighted `tsvector`
  fields and a GIN index.
- Country, source kind, category, language, AI state, time bounds and stable
  cursor filters remain composable with full-text search.
- Dates remain normalized UTC ISO-8601 text during the SQLite-to-PostgreSQL
  compatibility phase, so lexical cursor ordering is deterministic.
- Every query opens and closes its own bounded connection. Database errors fail
  closed; the service does not silently return incomplete SQLite results when a
  configured PostgreSQL dependency fails.

The AI News image pins `psycopg[binary]==3.2.13`. The DSN belongs in deployment
secrets or environment injection and must not be placed in evidence, logs or
command-line arguments.

## Migrations

The migration set adds the generated search document, maintains entity and
alias text through triggers, backfills existing articles, and creates the GIN
and feed cursor indexes concurrently. The runner splits SQL without breaking
quoted or dollar-quoted function bodies, serializes execution with a PostgreSQL
advisory lock, and refuses a changed checksum for an applied migration.

```bash
python3 scripts/ai-news-postgres.py plan
AI_NEWS_POSTGRES_SEARCH_DSN='postgresql://...' \
  python3 scripts/ai-news-postgres.py migrate
AI_NEWS_POSTGRES_SEARCH_DSN='postgresql://...' \
  python3 scripts/ai-news-postgres.py verify
AI_NEWS_POSTGRES_SEARCH_DSN='postgresql://...' \
  python3 scripts/ai-news-postgres.py smoke --query world --samples 40
AI_NEWS_POSTGRES_SEARCH_DSN='postgresql://...' \
  python3 scripts/ai-news-postgres.py smoke --query energy --samples 40 \
  --source gov-uk-news --category science --language en \
  --ai-status completed --limit 1
AI_NEWS_POSTGRES_SEARCH_DSN='postgresql://...' \
  python3 scripts/ai-news-postgres.py smoke --query energy --samples 40 \
  --limit 1 --verify-cursor
```

`verify` returns exit code 2 until PostgreSQL 16, both columns, valid/ready
indexes, matching migration checksums and complete visible-article indexing are
all observed. A failed `CREATE INDEX CONCURRENTLY` can leave an invalid index;
the verifier detects it and activation must stop until an operator drops and
recreates that exact invalid index.

The optional smoke filters exercise the same parameterized combination path as
the public API. `--verify-cursor` additionally requires a non-empty second page
whose article IDs do not overlap the first page; it raises an error instead of
reporting a pass when continuity cannot be demonstrated.

## PostgreSQL 16 verification

The isolated real-server verification completed on 2026-08-16 against
PostgreSQL 16.15 using the pinned Psycopg 3.2.13 runtime. All three migrations
applied, the second run skipped all three with matching checksums, both indexes
were valid and ready, and every visible fixture article had a generated search
document. Title, body, source, post-trigger entity alias, combined-filter and
two-page cursor searches all returned `postgresql_fts`; the highest measured
40-sample p95 was 34.211 ms.

The full record is
`docs/evidence/ai-news/postgres16-search-verification-20260816.json`. The
container used an isolated network with no published host port. This closes the
real PostgreSQL 16 engineering verification, but it does not claim a production
data import, canary activation, or rollback exercise.

## Activation And Rollback

1. Restore the latest production backup into an isolated PostgreSQL candidate.
2. Import articles, entities, aliases and article-entity links with unchanged
   IDs and normalized timestamps; compare row counts and deterministic hashes.
3. Run `migrate`, `verify`, multilingual query fixtures and a measured smoke
   sample. Record server version, migration checksums, index validity and p95.
4. Dual-run representative title, body, entity, source and multi-filter queries
   against SQLite and PostgreSQL. Review explained differences rather than
   requiring substring and linguistic full-text search to have identical sets.
5. Set `AI_NEWS_POSTGRES_SEARCH_DSN` only for a canary instance, verify the
   public response says `postgresql_fts`, then expand traffic gradually.
6. Roll back by removing the DSN and restarting the canary. This returns reads
   to `sqlite_compat`; it does not delete PostgreSQL data or undo migrations.

Production completion still requires a real PostgreSQL deployment, measured
search behavior, backup/restore evidence and an exercised rollback. None of
those gates are inferred from the local contract tests.
