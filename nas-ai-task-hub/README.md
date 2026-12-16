# NAS AI Task Hub

An internal AI middleware for a low-resource NAS. It combines a local Ollama
model, an optional CC Switch/Codex cloud path, an authenticated gateway, and a
persistent single-worker queue.

The tests use temporary SQLite databases only; NAS runtime configuration
requires the shared PostgreSQL service.

## What It Provides

- OpenAI-compatible direct requests through CC Switch.
- Local Qwen jobs through Ollama without sending document contents upstream.
- Asynchronous `codex exec` jobs with JSON Schema outputs.
- Full-access administrator Agent jobs gated by a separate capability token and container boundary.
- Text extraction from TXT, Markdown, JSON, CSV, YAML, PDF, DOCX, and XLSX.
- Schema-constrained script drafts with explicit usage, assumptions, and risks.
- Persistent queue, idempotency, cancellation, timeout, and restart recovery.
  Production uses the shared PostgreSQL ai_hub schema. SQLite is retained only
  for explicit local tests and one-time migration/restore tooling.
- Provider-key isolation through segmented Docker networks.
- Stable model aliases, bounded failover/retries, response caching, and token budgets.
- Authenticated artifacts, metrics, a lightweight dashboard, backup verification, and NAS email alerts.
- A deployable AI News client where Qwen3 4B handles fast article digests and
  Codex handles multi-source deep research, with RSS collection, fallback,
  retry, review, and acceptance tracking.
- A secret-free TCP relay for Synology-compatible localhost publishing.
- No account system and no public endpoint in the MVP.

Read [the architecture](docs/ARCHITECTURE.md) before changing permissions or
networking. NAS setup is documented in [NAS_DEPLOYMENT.md](docs/NAS_DEPLOYMENT.md),
and client onboarding is documented in
[CLIENT_INTEGRATION.md](docs/CLIENT_INTEGRATION.md). Version verification and
rollback steps are in [SUPPLY_CHAIN.md](docs/SUPPLY_CHAIN.md).
The first real client is documented in [AI_NEWS_CLIENT.md](docs/AI_NEWS_CLIENT.md).

## Local Test

The test suite uses the mock executor and a fake CC Switch endpoint, so it does
not require Docker, Codex authentication, or paid model calls.

```bash
python3 scripts/test-all.py
```

After an AI News image update, run the read-only page/API smoke test against the
deployed service. Without a session cookie it verifies service health and the
login boundary. To require the page and news data to load, save the current
`Cookie` header outside the repository and pass it with `--cookie-file`; the
test then requires a populated article feed and a recent collection run.

```bash
python3 scripts/ai-news-smoke-test.py
python3 scripts/ai-news-smoke-test.py --cookie-file /secure/path/news-cookie.txt --require-data
```

The authenticated check exits nonzero if the page is missing its news regions,
the status reports no articles, the feed API is empty, or collection is older
than three hours. Never commit the cookie file.

Phase M qualification is bounded and writes machine-readable evidence:

```bash
python3 scripts/ai-news-phase-m.py fixtures
python3 scripts/ai-news-phase-m.py stress
python3 scripts/ai-news-phase-m.py faults
python3 scripts/ai-news-phase-m.py all \
  --status-file /tmp/ai-news-status.json \
  --database-bytes 6840320 \
  --output docs/evidence/ai-news/phase-m.json
```

The beta command returns exit code `2` until ten distinct anonymous
participants each have seven dated activity days and recorded task outcomes.
An automated run cannot approve privacy, copyright, real Redis, or production
activation gates.

## API Summary

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/healthz` | Process liveness |
| `GET` | `/readyz` | Database, model dependency, and queue-worker readiness |
| `GET` | `/v1/status` | Queue and executor status |
| `GET` | `/dashboard` | Basic-auth operational dashboard |
| `GET` | `/metrics` | Prometheus-compatible metrics |
| `GET` | `/v1/models` | Provider model list |
| `POST` | `/v1/simple-tasks` | Cached, validated news summary/classification |
| `POST` | `/v1/responses` | Authenticated direct Responses request |
| `POST` | `/v1/chat/completions` | Authenticated direct chat request |
| `POST` | `/v1/jobs` | Submit a complex task |
| `GET` | `/v1/jobs/{id}` | Read task state |
| `GET` | `/v1/jobs/{id}/result` | Read terminal result and events |
| `POST` | `/v1/jobs/{id}/cancel` | Request cancellation |
| `GET` | `/v1/jobs/{id}/artifacts` | List authenticated artifacts |
| `GET` | `/v1/jobs/{id}/artifacts/{artifactId}` | Download an artifact |

The AI News client has a separate LAN page on port `8191`. It is intentionally
not a public or multi-user endpoint.

All `/v1/*` routes require `Authorization: Bearer <service-token>` or
`X-API-Key`. Health routes intentionally do not expose configuration or job
data.

Set `AI_HUB_EXECUTOR=ollama` for local jobs or `codex` for the cloud agent.
Local jobs are schema-constrained analysis tasks: the model has no Docker
socket, NAS home-directory mount, host shell, or unrestricted file access.

Production must be started with the shared-platform overlay after the platform
network and schema are ready:

    docker compose -f compose.yaml -f compose.platform.yaml up -d --build

The overlay sets AI_HUB_ENV=production, requires AI_HUB_DATABASE_URL, and
refuses a SQLite backend before the worker starts.

The Codex desktop session index (`state_5.sqlite`) is separate and is not
migrated. Codex CLI owns that file and requires it for `codex exec resume`; the
mobile bridge accesses it through a host adapter and never exposes it to the
browser.

`agent_task` is the only full-access task type. It requires both the service
token and `X-Agent-Token`, receives network and shell access inside its
Worker container, and still has no Docker socket, NAS root mount, unrelated
share, or Provider key. It can access the Worker data volume, so it is not a
multi-tenant isolation boundary. Email intake never receives this token.

Each job may override the default with `"engine": "local"` or
`"engine": "cloud"`. This lets existing cloud automations continue while
privacy-sensitive document and script-draft jobs run on Qwen3 4B.

The AI News service uses both paths explicitly: `AI_NEWS_FAST_ENGINE=local`
routes single-article `news_digest` and on-demand `news_translation` jobs to Qwen3 4B, while
`AI_NEWS_DEEP_ENGINE=cloud` routes selected multi-source `news_research` jobs
to Codex. The page records and displays the actual engine and model.
