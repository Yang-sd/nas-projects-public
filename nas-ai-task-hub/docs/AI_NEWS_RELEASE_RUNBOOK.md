# AI News production release runbook

## Scope and authority

The operator must have Docker and backup permissions on the NAS. Source-file
synchronization is not a release. A release is complete only after the built
image digest, schema migration, health checks, and rollback exercise are recorded
in `docs/evidence/ai-news/deployment-record.template.json`.

## Preflight

1. Freeze the release candidate and record the exact file manifest and hashes.
2. Run `python3 scripts/test-all.py` and preserve its result.
3. Run `python3 scripts/ai-news-release-check.py` for public health and deployment checks.
4. Create and restore-verify the PostgreSQL backup before changing the service.
5. Record the current `ai-news` image ID, container configuration, database size,
   article count, and public `/healthz` result.

## Migration and activation

1. Build a new immutable image without replacing the running container.
2. Restore the production backup into an isolated path and execute every schema
   migration against that copy. Require `PRAGMA integrity_check=ok` and unchanged
   article/removal counts.
3. Stop the scheduler, take a final online backup, then apply the same migration
   once to production. SQLite DDL remains inside one explicit transaction.
4. Start the new image at 0% source rollout and 0% AI rollout. Verify health,
   schema, public list/detail/search, administrator authentication, and audit log.
5. Increase source rollout through 10%, 25%, 50%, and 100%; increase AI rollout
   separately. Hold or reverse a stage when SLO, error, or budget gates fail.

For PostgreSQL search activation, run `scripts/ai-news-postgres.py plan`,
`migrate`, `verify` and a representative `smoke` sample using a DSN supplied
only through `AI_NEWS_POSTGRES_SEARCH_DSN`. Require PostgreSQL 16, matching
migration checksums, valid/ready GIN and cursor indexes, complete visible-row
indexing and a recorded p95 before setting the DSN on a canary. Removing the DSN
and restarting the canary is the read-path rollback; it must be rehearsed before
expanding traffic.

## Rollback

1. Set source and AI rollout to 0 and stop the scheduler.
2. Stop the new container and retain its database and logs as incident evidence.
3. Restore the pre-release database backup atomically and verify integrity and
   article/removal counts.
4. start the recorded prior image digest, verify `/healthz`, search, detail,
   administrator access, and one read-only database query.
5. Record rollback time, data-loss window, approver, and whether forward repair
   is still required. Never overwrite the failed database copy.

## Completion evidence

Release completion requires the real deployment ID and image digest, successful
migration ID, dated rollback exercise, named approval, seven distinct days of
operations data, and completed privacy, copyright, source-license, and monthly AI
reviews. Missing evidence remains an explicit blocker.
