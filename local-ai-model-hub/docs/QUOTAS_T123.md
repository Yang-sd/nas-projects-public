# T-123 request and usage quotas

Date: 2026-08-22

`QuotaState` checks per-request bytes, concurrent jobs, UTC-day jobs and stored
Artifact bytes. It raises stable `quota_exceeded:*` reasons and prevents
negative counters. Persistence and distributed rate limiting remain gateway
integration work.
