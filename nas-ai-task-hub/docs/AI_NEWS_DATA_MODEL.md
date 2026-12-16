# AI News Data Model and Lifecycle

## Durable entities

| Entity | Ownership and invariant |
| --- | --- |
| Source | Publisher identity, country, kind, status and current policy reference |
| Feed | One machine endpoint, format, schedule, cursor and conditional request state |
| License | Dated review with fetch/store/display/commercial/attribution/retention decisions |
| Article | Stable source record keyed by source plus canonical URL |
| ArticleVersion | Immutable content hash, parser version, raw hash/summary and observed time |
| FetchRun | One leased collection attempt with counters, timings and terminal outcome |
| EventCluster | Versioned group with one representative and ordered article membership |
| Analysis | Immutable prompt/model/input binding, citations, result and terminal outcome |

`clients/ai_news/domain.py` is the executable vocabulary. `NewsStore` migrates
existing SQLite data in place and adds canonical URL/content hashes, immutable
`article_versions`, `event_clusters`, memberships and `analyses` without
discarding the existing article, run, review or research rows.

## Normalization

Canonical URLs require HTTPS, lowercase the host, remove fragments and default
port 443, collapse duplicate path separators, sort query parameters, and remove
known tracking parameters. Content hashes use normalized whitespace and SHA-256.
Published time is retained as supplied alongside a normalized UTC value in the
future PostgreSQL model; ambiguous dates remain explicit rather than guessed.

Country uses ISO 3166-1 alpha-2, language uses BCP 47, and source kind uses the
five-value registry catalog. Category is versioned with the classifier result so
a taxonomy update never rewrites historical interpretation.

## State machines

Fetch, parse and analysis work share a fail-closed lifecycle:

```text
pending -> running -> succeeded
                  -> retrying -> running | failed
                  -> failed
                  -> cancel_requested -> cancelled | failed
pending -------------------------------> cancelled
```

Terminal states cannot return to running. Manual replay creates a new attempt
linked to the prior attempt; it does not mutate the terminal record.

## Retention and recovery

- Metadata and policy/audit records are retained while the source is active and
  for the documented audit window after removal.
- Raw payloads follow the source-specific retention value; no value means raw
  content is not archived.
- Article versions are monthly partition candidates in PostgreSQL. Search and
  feed indexes cover canonical URL, publication time, country, language,
  category, source kind and analysis state.
- User deletion and copyright takedown purge public/cache/search copies first,
  then eligible storage objects; a minimal tombstone and audit event remain.
- Daily database/object manifests target RPO 24h. Quarterly isolated restore
  rehearsals target RTO 4h and verify hashes before promotion.
