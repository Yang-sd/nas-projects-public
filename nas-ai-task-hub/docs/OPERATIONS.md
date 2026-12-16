# Operations Runbook

## Alert Thresholds

- Service readiness fails, including a stopped queue worker: immediate alert
  and recovery notification.
- Queue depth reaches 10: warning; hard queue limit remains 20.
- Free space falls below 2 GiB: reject new jobs with `storage_pressure`.
- Latest backup is older than 30 hours: warning.
- AI News health or the latest feed collection fails: warning and recovery notice.
- Alias/client daily or monthly token budget is exhausted: reject with a
  stable budget error.

`scripts/nas-monitor.py` stores active alert state so repeated checks do not
send duplicate email. It uses DSM's configured native notification mail
targets and sends a separate recovery message.

The Hub serializes in-process SQLite access, applies the queue limit in the
same write transaction as insertion, and retries transient external lock
contention. Remaining database errors return `503 database_busy` instead of
dropping the HTTP connection. If the queue thread exits, `/readyz` returns
`503`, the process exits, and Docker's `unless-stopped` policy recreates it.
Check for `worker.database_busy`, `http.database_busy`, and
`worker.stopped_unexpectedly` in Worker logs when investigating an alert.

## Daily Checks

1. Open `/dashboard` with username `hub` and the normal service token as the
   Basic-auth password.
2. Confirm readiness, queue depth, recent errors, free storage, and usage.
3. Confirm the latest backup manifest exists and monitor state has no alert.
4. Open the AI News page on port `8191`; check deferred articles, research jobs,
   human reviews, and the seven-day acceptance report.

## Backup And Restore

`scripts/backup.py` writes PostgreSQL custom-format dumps for `ai_hub` and
`news`, copies non-secret configuration and up to 100 registered artifacts,
writes SHA-256 hashes, and retains 14 backups by default. Set
`PLATFORM_POSTGRES_BACKUP_DATABASES` in the root cron environment to change the
database list. `scripts/restore-verify.py` checks every file hash and asks
`pg_restore` to inspect each archive; it does not restore into production.
Non-secret load, resource, and test reports from `data/worker/reports` are
included so capacity evidence remains available after recovery.

RPO is one day with the default schedule. Restore verification does not alter
production. Secrets and CC Switch state require a separate encrypted backup.

The managed host schedule is installed with `scripts/install-cron.py`. Logs
are written below `data/worker/logs`; each job uses `flock` to prevent overlap.

## Capacity

Keep complex concurrency at one. Increase direct concurrency only after the
bounded load test records acceptable P95 and NAS responsiveness. Run
`scripts/resource-baseline.py` for at least 30 minutes before and after material
resource changes.

Run the bounded queue-pressure test only during maintenance. It fills all 20
active slots, verifies overflow rejection, cancels its own jobs, and confirms
that the Worker remains ready:

```bash
sudo /usr/local/bin/docker run --rm \
  --network nas-ai-task-hub_runtime_internal \
  --entrypoint python3 \
  -v "$PWD:/workspace:ro" -w /workspace \
  nas-ai-task-hub-worker scripts/queue-pressure-test.py \
  --base-url http://worker:8080
```

After collection, generate a compact report for the deployment record:

```bash
python3 scripts/summarize-baseline.py "$(cat data/worker/reports/resource-baseline.current)" \
  --output data/worker/reports/resource-baseline-summary.json
```
