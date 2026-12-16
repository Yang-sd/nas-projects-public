# AI News Phase A Decision

Decision date: 2026-08-16

## Evidence

- Production stores 1,101 article metadata records.
- 140 evaluated AI interpretations have structured source citations across 13
  sources and three detected language labels; 7 of 147 evaluated attempts were
  deferred (95.24% success). The current public sample contains 86 cited
  interpretations, exceeding the required 20.
- Four human reviews average 4.25/5.
- AI processing p95 is 153,774 ms. This is acceptable for asynchronous private
  gray use, but not for a synchronous interaction promise.
- 291,246 local-model tokens have an estimated provider cost of USD 0.00. Cloud
  research remains an explicit user action and must keep a separate budget.
- The registry contains 75 candidates across 40 countries, while all 75 remain
  provisional and zero are represented as legally verified.

## Risks and controls

- Copyright and terms interpretation remains the primary release risk. Default
  collection stores metadata/excerpts only; full text is exposed solely for an
  explicit allowlist, with source and terms links.
- Source outages and format changes are contained by bounded responses,
  persistent health/backoff state, pausing, alerts, and the non-AI fallback.
- AI errors are contained by direct citations, visible uncertainty, human
  scoring, deterministic retry, and an immediate AI kill switch.
- SSRF and hostile-feed risks are contained by public HTTPS validation, redirect
  revalidation, MIME and size limits, sanitization, and untrusted-data prompt
  boundaries.
- Seven-day stability and dated human source reviews are still open and must not
  be inferred from the current one-day sample.

## Decision

**GO for continued private gray development. NO-GO for general public release or
unrestricted source expansion.** The service has crossed the MVP data, quality,
and cost thresholds, but legal source review and seven-day observation remain
hard gates.
