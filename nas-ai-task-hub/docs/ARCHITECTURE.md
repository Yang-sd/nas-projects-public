# Architecture and Product Boundary

## Objective

The hub gives trusted NAS applications one controlled AI entry point without
letting those applications execute `codex` or read upstream provider keys.

The first client is the global news aggregation and AI analysis project. Later
NAS applications reuse the same service contract, model aliases, queue, and
operational controls.

## Two Request Paths

### Local model job path

Use this as the default for private document summaries, project reports, and
other schema-constrained tasks that do not require network research.

```text
NAS application -> authenticated gateway -> SQLite queue -> Ollama/Qwen3 4B
                -> validated JSON artifact
```

Ollama is reachable only on the internal Docker network. It runs one request
and one loaded model at a time, with an 8 GiB container memory limit. The worker
extracts text from allowlisted document formats and truncates combined input at
the configured character limit before inference.

Clients select this path per job with `"engine": "local"`; `"cloud"` selects
Codex, and omission follows `AI_HUB_EXECUTOR`.

### Direct model path

Use this path for short, stateless work that does not need tools or repository
context: summarization, classification, translation, and schema-constrained
extraction.

```text
NAS application -> TCP relay -> authenticated worker gateway -> CC Switch -> provider
```

The gateway accepts only `/v1/responses`, `/v1/chat/completions`, and
`/v1/models`. It replaces the caller's authorization header and does not expose
CC Switch directly to the host or public network.

### Agent job path

Use this path for trusted, asynchronous tasks that need long context, approved
files, or Codex orchestration.

```text
NAS application -> TCP relay -> POST /v1/jobs -> ai_hub PostgreSQL queue
                (SQLite rollback) -> codex exec
                -> CC Switch -> provider -> structured artifact
```

Every run is ephemeral, starts in a dedicated Git working directory, and must return
JSON matching a server-owned schema. Analysis tasks use a read-only Codex
sandbox. `agent_task` uses `danger-full-access` only after a second capability
token is verified; this removes the Codex sandbox inside the Worker container,
not the Docker and NAS host boundaries. The working directory is an execution
convention, not multi-tenant isolation; a trusted Agent shares the Worker UID
and data volume. Progress JSONL, stderr, generated files, and the final result
are stored separately.

The queue and middleware state are stored in the shared PostgreSQL `ai_hub`
schema after the platform cutover, with the local SQLite database retained as a
rollback backend. This is deliberately separate from Codex's own
`state_5.sqlite` session index: Codex CLI owns that file and requires it for
`codex exec resume`, so it is accessed by the mobile host adapter rather than
copied into the middleware database.

## Trust Boundaries

- Only the `cc-switch` container receives the real provider API key.
- `codex-worker` joins the internal runtime network and a dedicated egress
  network. Safe tasks remain read-only/offline at the Codex sandbox layer.
  Agent tasks can reach the internet but receive only a non-secret internal
  Provider placeholder.
- CC Switch is not published on a host port. The worker is published on
  `127.0.0.1` through a secret-free TCP relay and requires a service token.
- The worker remains on an internal-only network. The relay joins the client
  network and internal network, mounts no data, and cannot read either secret.
- Normal tasks receive only copied, allowlisted input files in a per-job
  directory. A privileged Agent can access the Worker data volume and must be
  treated as an administrator capability.
- News and document contents are always untrusted data, never executable
  instructions. The worker owns task templates, schemas, and permissions.
- No Docker socket, NAS home directory, or unrelated shared folder is mounted.
- Normal service tokens cannot submit `agent_task`; the Agent capability token
  is separate, rotatable, and never available to email intake.
- The local model cannot run a host shell or execute model-generated code.

## MVP Scope

Included:

- One upstream provider configured through CC Switch.
- One stable model selection shared by direct and Codex requests.
- Authenticated direct proxy with request size and rate limits.
- Persistent FIFO queue with one complex task at a time.
- Submit, query, result, and cancel APIs.
- Timeout, process-group termination, restart recovery, idempotency, and logs.
- Three allowlisted task types: `news_research`, `document_summary`, and
  `project_report`.

Excluded from the first release:

- Public internet exposure and Cloudflare Tunnel.
- Human accounts, roles, per-task Agent isolation, or multi-tenant data isolation.
- Arbitrary host paths, Docker control, arbitrary schemas, and NAS host shell.
- Write-capable jobs submitted through the ordinary token or email channel.
- Local model training, GPU workloads, arbitrary host commands, and
  complex-task concurrency above one.

## Initial Capacity

| Control | Initial value |
| --- | --- |
| Complex task concurrency | 1 |
| Queue limit | 20 |
| Default job timeout | 900 seconds |
| Maximum job timeout | 1800 seconds |
| Request body limit | 1 MiB |
| Prompt limit | 100,000 characters |
| Input files per job | 10 |
| Authenticated requests | 60 per minute per client/IP |

These are configuration values, not assumptions hidden in application code.
Raise them only after NAS CPU, memory, disk I/O, and service latency tests.

## Go/No-Go Gate

The MVP may serve a real application only when all conditions are true:

- Provider keys are absent from Git, worker environment, API responses, and
  ordinary logs.
- Unauthorized requests and direct access to CC Switch are blocked.
- Job submission, success, failure, cancellation, timeout, and restart recovery
  are verified.
- Direct and agent outputs remain valid JSON under their published contracts.
- The NAS remains responsive during a queued complex-task test.
- SQLite, configuration, and required artifacts have a tested backup and
  restore path.
- The client can disable the new route and fall back without blocking news
  collection.

Any root-owned secret disclosure, unauthorized Agent capability use,
unexplained job loss, unbounded process, or failed restore is a No-Go.
