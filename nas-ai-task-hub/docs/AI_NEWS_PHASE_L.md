# AI News Phase L: Security, Rights, And Reliability

Phase L turns policy and operational expectations into enforced request and
collection behavior. It does not mark human license review, a production
container rebuild, or an observation window complete without real evidence.

## Collection And Content Gates

- Production collection rejects unregistered or disabled feeds.
- Each target origin's HTTPS `robots.txt` is fetched before feed or article
  access, evaluated for the configured user agent, and cached in SQLite for six
  hours. Feed and article hosts are evaluated independently when they differ.
- A missing, empty, invalid, timed-out, or disallowing robots
  response fails closed. Failures are cached for 15 minutes to avoid hammering.
- Feed and article responses require public HTTPS, port 443, public DNS results,
  bounded size, an allowed media type, `Accept-Encoding: identity`, and an
  identity response encoding. Redirects are revalidated.
- Full article bodies are fetched and displayed only when both storage and
  display permissions are enabled. Restricted sources remain excerpt-only.
- RSS, Atom, and Dublin Core author fields are stored and displayed with source,
  original URL, publication time, source identity, and attribution policy.

Dependency-injected fetchers used by unit tests may operate on synthetic,
unregistered addresses. The production constructor always enables the source
and robots gates.

## API And Secret Safety

- Sliding-window limits are separate for public, account, authenticated-user,
  and administrator traffic. Rejections return `429` and `Retry-After`.
- Repeated limits, invalid administrator tokens, missing administrator auth,
  and oversized bodies create persistent security events. Client addresses are
  stored only as truncated SHA-256 identifiers.
- Every response has an `X-Request-ID`; administrator audit records use that ID
  and an anonymized address. The HTTP server suppresses access logs and never
  writes authorization, CSRF, session, or password values.
- User sessions remain explicit headers backed by hashes in SQLite. The browser
  stores tokens in per-tab `sessionStorage`; the service does not set cookies.
- Public errors return bounded application messages or exception class names,
  never stack traces, request bodies, tokens, or environment values.
- Backups now copy `.env.example`, not `.env`. The manifest explicitly lists
  excluded secret locations.

## Rights Complaint And Removal

`POST /api/copyright/complaints` accepts an article ID or public HTTPS URL,
claimant contact details, basis, and evidence. The public response contains only
the new complaint ID and state. Contact data is visible only to administrators.

Administrators can move a complaint through `reviewing`, `accepted`, `rejected`,
or `resolved`. Accepting a complaint and removing an article are separate
confirmed actions. Removal preserves a minimal audit tombstone while clearing:

- feed and full body text, images, translations, summaries, classifications;
- normalized search text, article versions, parse overrides, and entities;
- event membership, research jobs, event analyses, usage/events, and feedback;
- user bookmarks and reading-history references.

All public list, search, facet, event, detail, processing, and digest paths omit
removed rows. Re-ingestion does not silently resurrect a removed article.

## Service Objectives

The administrator SLO endpoint reports a rolling 24-hour window:

| Objective | Target |
| --- | ---: |
| Collection success rate | >= 95% |
| Search availability | >= 99% |
| Search p95 latency | <= 750 ms |
| AI analysis success rate | >= 90% |
| AI analysis p95 latency | <= 300 s |

An objective with no samples is `measured=false` and never shown as met. Search
measurements are recorded at the HTTP boundary; collection and AI measurements
come from persisted execution results.

## Verification

`tests/test_news_phase_l.py` covers author extraction, robots allow/disallow,
cache and fail-closed behavior, independent rate classes, complaint review,
confirmed removal, derived-data purge, public hiding, anonymized security audit,
path traversal rejection, `429` behavior, and measured-versus-empty SLO output.

The production NAS exercise must retain these distinctions:

- source synchronization is not a container rebuild;
- a local migration of a production database copy is not a deployed migration;
- the Worker database backup remains blocked when the `appuser` account cannot
  access UID 10001 files; only a root cron or delegated backup capability can
  close that gate;
- an isolated restore is complete only when manifest hashes, SQLite integrity,
  row counts, and restore time are actually measured.
