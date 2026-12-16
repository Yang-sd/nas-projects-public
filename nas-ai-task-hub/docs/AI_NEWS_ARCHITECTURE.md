# AI News Architecture

## Context and flows

```text
Public feeds/APIs -> Scheduler -> Fetch queue -> Collector/Parser -> Article store
                                                       |              |
                                                       v              v
                                                Object archive   Search index
                                                                      |
Reader -> Web/API -> cached feed/detail/search -----------------------+
                  -> Analysis queue -> local/cloud worker -> cited Analysis
Admin  -> Source policy, health, replay, audit and cost controls
```

The collection and analysis paths are independent. A source outage, model
failure, or disabled AI channel must not stop readers from receiving previously
stored policy-allowed metadata and excerpts. Every queue request has an
idempotency key; every durable result binds to input and content hashes.

## Runtime boundaries

- **Web** serves the responsive reader and admin surfaces. It never owns source
  credentials or executes collectors.
- **API** validates filters, cursors, authorization, source policies, and stable
  response contracts. It exposes no storage paths.
- **Scheduler** calculates due feeds and emits fetch commands; it does not fetch
  content itself.
- **Workers** claim leases, heartbeat, fetch/parse or analyze, and commit a
  terminal event. A lost lease is retryable and cannot create a second version.
- **PostgreSQL** is the production system of record for registry, articles,
  versions, clusters, analyses, audit, subscriptions, and feedback. The current
  SQLite gray store implements the same ownership boundaries for one host.
- **Redis** holds only queues, leases, rate counters, and short-lived cache. A
  Redis loss may delay work but cannot delete authoritative records.
- **Object storage** holds explicitly permitted raw payloads and large derived
  artifacts by content hash. Database rows retain checksums, media type,
  retention, and policy references.

## Failure boundaries

Source failures update per-source backoff and circuit state. Parse failures keep
the raw hash and parser version. Queue loss is rebuilt from non-terminal database
records. Model failures retain the article and citation and fall back to the
non-AI summary. PostgreSQL or object storage unavailability stops writes and
returns an explicit degraded state; it never silently acknowledges work.
