# AI News Redis Fetch Queue

`RedisFetchQueue` is the production-scale implementation of the fetch queue
contract. It uses only Python's standard library and Redis Lua scripts, so the
AI News image does not install or trust an additional client package.

The current production service remains in `sqlite_compat` mode until an
operator explicitly activates and records the Redis deployment. Source code or
Compose synchronization alone is not activation evidence.

## Queue Contract

- `enqueue` atomically binds an idempotency key, payload, bounded priority and
  maximum attempt count.
- `claim` reclaims expired leases and chooses the highest priority, oldest
  ready job atomically.
- `heartbeat` extends only a lease owned by the calling worker.
- `finish` rejects stale owners, returns retryable failures to the ready set,
  and moves exhausted failures to the dead-letter set.
- `replay_dead` is an explicit operator action that resets attempts and returns
  one dead-letter job to the ready set.
- state counts come from independent Redis sets. Redis contains no article,
  source-policy, analysis, account or audit authority.

All queue scripts execute as one Redis command. A worker that loses its lease
cannot acknowledge the replacement worker's job. Article writes remain
idempotent in the authoritative store, so a Redis reset may delay or duplicate
a fetch attempt but cannot delete an article.

## Local Integration Test

Start an isolated Redis 7 instance and provide its URL only to the integration
test process:

```bash
docker run --rm --name ai-news-redis-test -p 127.0.0.1:16379:6379 redis:7.4-alpine
AI_NEWS_TEST_REDIS_URL=redis://127.0.0.1:16379/15 \
  python3 -m unittest tests.test_news_pipeline.RedisFetchQueueIntegrationTest -v
```

The normal test suite skips these two tests when
`AI_NEWS_TEST_REDIS_URL` is absent. A skip is not a real Redis pass.

## NAS Activation

The service is isolated on the internal `news_internal` network and has no host
port. Its append-only data lives in `data/ai-news-redis`; the no-eviction policy
turns capacity exhaustion into an explicit error instead of silently dropping
leases.

```bash
docker compose --profile production-scale up -d ai-news-redis
docker compose exec ai-news-redis redis-cli INFO server
docker compose exec ai-news-redis redis-cli INFO persistence
```

Before activating workers, run the integration test from a container attached
to `news_internal`, record the Redis version and persistence state, and verify
priority, idempotency, lease takeover, stale-owner rejection, heartbeat,
dead-letter and replay behavior. Do not expose port 6379 on the NAS host.

## Fault And Recovery Drill

Use a restored database candidate first. The two-stage command records Redis
`run_id`, a leased probe and a hash of every article ID that existed at the
cutoff. It cannot pass unless the Redis process identity changes between stages.

```bash
AI_NEWS_TEST_REDIS_URL=redis://ai-news-redis:6379/0 \
  python3 scripts/ai-news-phase-m.py redis-fault-prepare \
  --database data/ai-news-candidate/news.sqlite3 \
  --redis-fault-file docs/evidence/ai-news/redis-fault-state.json

# An authorized operator now restarts the same Redis candidate and waits for
# the recorded leaseUntil timestamp to pass.

AI_NEWS_TEST_REDIS_URL=redis://ai-news-redis:6379/0 \
  python3 scripts/ai-news-phase-m.py redis-fault-verify \
  --database data/ai-news-candidate/news.sqlite3 \
  --redis-fault-file docs/evidence/ai-news/redis-fault-state.json
```

Verification requires the leased probe to survive AOF restart, a new owner to
claim it, the old owner to be rejected, the new owner to acknowledge it, and the
pre-fault article count/ID hash plus SQLite integrity to remain unchanged. Only
then is `realRedisFaultInjected=true`; the isolated probe namespace is deleted
after success. A failed or premature verify keeps the namespace for diagnosis
and retry.

### 2026-08-16 isolated NAS proof

The two real Redis integration tests passed against an unprivileged,
loopback-only Redis 6.2.20 instance on the NAS. The two-stage fault drill then
restarted that exact AOF-backed process and produced
`docs/evidence/ai-news/redis-fault-real-nas-20260816.json` with
`realRedisFaultInjected=true`. The Redis `run_id` changed, the leased probe
survived, the stale owner was rejected, the new owner acknowledged the job, and
the restored SQLite candidate retained the same 1,209 article IDs and passed
`integrity_check`.

This is real dependency and restart evidence, but it is not production
activation. The production-scale Compose profile remains Redis 7 on the
internal network and still requires an authorized container deployment.

After that proof:

1. Stop Redis and verify workers return an explicit dependency error without
   changing authoritative article state.
2. Start Redis, rebuild missing disposable jobs from authoritative non-terminal
   records, and verify processing resumes.
3. Save timestamps, Redis version, commands, queue counts, article counts and
   `integrity_check` or PostgreSQL consistency results in Phase M evidence.

If Redis remains unavailable, keep collection in the existing single-NAS
SQLite mode. Do not switch to an in-memory acknowledgement path.
