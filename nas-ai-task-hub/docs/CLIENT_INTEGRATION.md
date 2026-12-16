# Client Integration

NAS AI Task Hub exposes two related contracts. The existing Hub service token
is for approved internal clients that need direct model calls or asynchronous
jobs. The application key is a narrower credential scoped to one registered
application, covering direct model calls and application-owned persistent chat
sessions. Register an application before distributing its key.

## Register an application

Registration and application listing are administrator operations. They require
the Hub token in either `Authorization: Bearer <hub-token>` or `X-API-Key:
<hub-token>`. The application key is returned once from `POST /v1/apps`; the
server stores only a hash, so the caller must put the returned value in a
secret manager immediately. Never put it in source control, browser code,
logs, analytics events, or a user-visible response.

```bash
HUB_TOKEN="$(cat /run/secrets/ai_hub_token)"

curl -fsS "$AI_HUB_BASE_URL/v1/apps" \
  -H "Authorization: Bearer $HUB_TOKEN" \
  -H 'Content-Type: application/json' \
  --data '{
    "name": "Example mobile assistant",
    "purpose": "Answer support questions in the mobile app",
    "clientId": "example-mobile",
    "allowedModels": ["news-fast", "news-quality"]
  }'
```

`name` and `purpose` are required. `clientId` is optional but should be a
stable identifier for the calling application. If `allowedModels` is omitted,
the configured model aliases are allowed. Save the `apiKey` from the `201`
response exactly once; subsequent responses expose only application metadata
and an optional non-secret key hint. A duplicate `clientId` returns `409`.

The application key currently grants these model and session routes:

- `GET /v1/models`
- `POST /v1/responses`
- `POST /v1/chat/completions`
- `POST /v1/simple-tasks`
- `POST /v1/sessions`
- `GET /v1/sessions`
- `GET /v1/sessions/{sessionId}`
- `POST /v1/sessions/{sessionId}/messages`

Send it as `X-AI-App-Key: <application-key>` (the preferred explicit header).
For compatibility, the same `aih_...` key is also accepted in a Bearer
`Authorization` header or `X-API-Key`. It is still a different credential from
the Hub service token and cannot call `/v1/jobs`, job result/artifact routes,
maintenance, status, metrics, or the dashboard. Direct application-key calls
are attributed to the registered `clientId` and use the Hub's normal rate and
token budgets. The `allowedModels` registration field is enforced for session
creation/messages and direct/simple requests; `GET /v1/models` returns those
authorized aliases.

Administrators can rotate or revoke an application's key:

- `POST /v1/apps/{applicationId}/rotate` returns a new key once and invalidates the old key.
- `POST /v1/apps/{applicationId}/revoke` permanently disables the application key.

Both operations require the Hub service token. A revoked application cannot be
reactivated; register a replacement application when necessary.

```bash
APPLICATION_ID="<application-id-from-registration>"

# Rotation invalidates the previous key immediately. Store the returned key.
curl -fsS -X POST "$AI_HUB_BASE_URL/v1/apps/$APPLICATION_ID/rotate" \
  -H "Authorization: Bearer $HUB_TOKEN"

# Revocation is permanent for this application.
curl -fsS -X POST "$AI_HUB_BASE_URL/v1/apps/$APPLICATION_ID/revoke" \
  -H "Authorization: Bearer $HUB_TOKEN"
```

## Create and use a session

Sessions are owned by the application key that creates them. A session has a
display name, the currently available `codex` provider, and one model alias
from the application allowlist. Claude sessions are reserved for a later
provider bridge; submitting `provider: "claude"` currently returns
`422 provider_unavailable`. The response includes `applicationId`,
`applicationName`, and `clientId`, so a web console can label the conversation
with its source application.

```bash
APP_KEY="<application-key-from-registration>"

curl -fsS "$AI_HUB_BASE_URL/v1/sessions" \
  -H "X-AI-App-Key: $APP_KEY" \
  -H 'Content-Type: application/json' \
  --data '{
    "name": "Support triage",
    "provider": "codex",
    "model": "news-quality"
  }'
```

Send a message synchronously. The Hub validates the provider response and then
persists the user and assistant messages before returning a successful result.
If the provider fails or returns a malformed response, the request returns an
error and the pending user message is not committed. A message may select
another alias from the same application allowlist.

```bash
SESSION_ID="<session-id-from-create-response>"

curl -fsS "$AI_HUB_BASE_URL/v1/sessions/$SESSION_ID/messages" \
  -H "X-AI-App-Key: $APP_KEY" \
  -H 'Content-Type: application/json' \
  --data '{
    "content": "Summarize the latest support issue.",
    "model": "news-quality"
  }'
```

Use `GET /v1/sessions` to list only the caller's sessions. Use
`GET /v1/sessions/{sessionId}` to retrieve the session and its ordered message
history. A session ID belonging to another application is not readable and
returns `404`; an invalid or revoked key returns `401`. Invalid names,
providers, models, or message content return `422`. Provider failures return
the structured error response, commonly `502`. Claude is not available through
the current session bridge; submitting `provider: "claude"` returns
`422 provider_unavailable`.

## Direct and asynchronous Hub clients

An application key can call the short, stateless direct path. Use the
registered key when the request belongs to that application:

- `POST /v1/responses`
- `POST /v1/chat/completions`
- `GET /v1/models`

```bash
curl -fsS "$AI_HUB_BASE_URL/v1/chat/completions" \
  -H "X-AI-App-Key: $APP_KEY" \
  -H 'Content-Type: application/json' \
  --data '{"model":"news-fast","messages":[{"role":"user","content":"Hello"}]}'
```

The Hub service token remains required for queue jobs and administration.

Use the asynchronous job path for research, approved files, long prompts, or
structured reports:

- `POST /v1/jobs`
- `GET /v1/jobs/{jobId}`
- `GET /v1/jobs/{jobId}/result`
- `POST /v1/jobs/{jobId}/cancel`

Every service-token request should include a stable `X-Client-ID`. Use
`X-Request-ID` for tracing and `Idempotency-Key` when retrying a job. Direct
requests use aliases such as `news-fast`, `news-quality`, and `agent-default`;
do not depend on an upstream provider model name. The Hub rewrites aliases,
applies retry/failover policy, tracks usage budgets, and returns the selected
alias and resolved model in response headers.

## Connect a NAS container

The deployment creates the stable Docker network `nas-ai-client-access`.
Attach only approved client services to it:

```yaml
services:
  application:
    networks:
      - default
      - ai_hub_clients
    environment:
      AI_HUB_BASE_URL: http://nas-ai-task-gateway:8080
    secrets:
      - ai_hub_token

networks:
  ai_hub_clients:
    external: true
    name: nas-ai-client-access

secrets:
  ai_hub_token:
    file: ./secrets/ai_hub_token
```

Do not attach a client to the runtime or provider networks. Do not copy the
upstream provider key into a client. Mount Hub and application credentials as
read-only secrets, and keep application keys server-side when a browser is
involved. A public web page should call its own backend, which adds
`X-AI-App-Key`; never embed the key in JavaScript shipped to users.

## Submit and poll a job

```bash
HUB_TOKEN="$(cat /run/secrets/ai_hub_token)"

curl -fsS "$AI_HUB_BASE_URL/v1/jobs" \
  -H "Authorization: Bearer $HUB_TOKEN" \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: news-2026-08-16-001' \
  --data '{
    "taskType": "news_research",
    "prompt": "Create a structured report from the approved input.",
    "inputFiles": [],
    "timeoutSeconds": 900,
    "priority": 0,
    "metadata": {"client": "ai-news"}
  }'
```

Poll the returned job ID until the status is terminal. Terminal states are
`succeeded`, `failed`, `cancelled`, and `timed_out`. Retrieve the structured
result and event history from `/v1/jobs/{jobId}/result`.

Use `agent_task` only from a trusted internal administration client. It also
requires `X-Agent-Token`; never mount that token into ordinary applications,
web scrapers, or email intake.

## Registration checklist

- Record the application owner, purpose, data classification, and stable `clientId`.
- Choose the smallest `allowedModels` list and document the provider used by each session.
- Store the one-time application key in a secret manager and define a replacement procedure.
- Keep Hub and application credentials out of browser bundles, prompts, logs, and analytics.
- Add fallback behavior for `401`, `404`, `422`, `429`, `502`, `503`, and timeouts.
- Send `X-Request-ID` and retain request/session IDs without retaining credentials.
- Complete a mock registration, session, cross-application isolation, and provider-error smoke test.
- Document whether the client uses session routes or service-token direct/job routes; default to session routes.
