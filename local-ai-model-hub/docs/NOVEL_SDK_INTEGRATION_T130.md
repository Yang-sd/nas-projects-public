# T-130 AI Novel Studio SDK integration

Date: 2026-08-22

`sdk/python/novel_integration.py` maps story planning and chapter continuation
to text Jobs with project/chapter context and caller-supplied idempotency keys.
The adapter returns the hub Job envelope so the novel app can poll/SSE and keep
model/prompt provenance.

No real provider result or migration cutover is claimed; the current model gate
and external runtime dependencies remain prerequisites.
