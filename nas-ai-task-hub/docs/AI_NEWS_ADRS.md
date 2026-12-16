# AI News Architecture Decisions

## ADR-001: Metadata-first collection

Status: accepted. Store title, canonical URL, source and supplied excerpt by
default. Archive full text only when a dated policy explicitly permits storage
and display. This keeps technical access separate from reuse permission.

## ADR-002: PostgreSQL authoritative, Redis disposable

Status: accepted for multi-host production. PostgreSQL owns business state;
Redis may accelerate queues, leases, rate limits and caches only. SQLite remains
the supported single-NAS gray implementation and must migrate without loss.

## ADR-003: Immutable versions and hash-bound analyses

Status: accepted. A changed article creates an ArticleVersion. An Analysis binds
to exact article/version hashes, prompt version, model and citations. New input
creates a new result instead of overwriting history.

## ADR-004: Cursor APIs and versioned events

Status: accepted. Collection and public lists use opaque stable cursors rather
than page numbers. Events carry `schemaVersion`, `eventId`, `occurredAt`, entity
identity, attempt, idempotency key, trace ID and typed data. Consumers reject an
unsupported major version.

## ADR-005: AI is asynchronous and optional

Status: accepted. The current measured p95 is longer than an interactive request
budget. API acceptance returns a job identity immediately; readers always retain
the source excerpt and citation when models fail or the kill switch is off.
