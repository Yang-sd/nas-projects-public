# Client Registration Template

Complete this record before enabling an application against NAS AI Task Hub.
Do not paste a plaintext API key into this document. Record only the secret
manager reference and the non-secret key hint returned by registration.

## Application identity

| Field | Value |
| --- | --- |
| Application name | |
| Owner and support contact | |
| Purpose | |
| Data classification | |
| Stable `clientId` | |
| Registration request/approval reference | |
| Registration date | |
| Application status | `active` / `replacement pending` / `retired` |

## Credential and access

| Field | Value |
| --- | --- |
| Secret manager and reference | |
| Non-secret `apiKeyHint` | |
| Key created at | |
| Replacement/rotation procedure | Register replacement application; migrate; retire old key through administration |
| Credential exposed to browser? | Must be `No`; use a server-side proxy |
| Allowed model aliases | |
| Provider selection | `codex` (currently available; Claude bridge pending) |

Application keys are preferably sent as `X-AI-App-Key`. For compatibility they
are also accepted as a Bearer `Authorization` value or `X-API-Key` when the key
starts with `aih_`. They authorize `/v1/models`, `/v1/responses`,
`/v1/chat/completions`, `/v1/simple-tasks`, and the session routes
(`/v1/sessions`, `GET /v1/sessions/{id}`, and
`POST /v1/sessions/{id}/messages`). They are not Hub service tokens and cannot
submit jobs or access administration routes. The Hub stores only a key hash and
returns the plaintext key once during registration.

## Integration surface

| Field | Value |
| --- | --- |
| Base URL | |
| Docker network | `nas-ai-client-access` |
| Integration mode | Session API / service-token direct / service-token jobs |
| Session name convention | Include the product/workflow name; source app metadata is returned by the Hub |
| Session retention requirement | |
| Expected requests/minute | |
| Daily token/cost ceiling | |
| Prompt and message size | |
| Timeout and retry policy | |
| Idempotency key policy for jobs | |
| Fallback when Hub is unavailable | |

For service-token direct or job access, document the separate Hub token secret
and `X-Client-ID`. For application sessions, document the application key
secret and never ask a browser to hold it.

## Verification evidence

| Check | Evidence or link |
| --- | --- |
| `POST /v1/apps` registration | |
| `POST /v1/apps/{id}/rotate` and old-key rejection | |
| `POST /v1/apps/{id}/revoke` and revoked-key rejection | |
| Key is not present in logs/source/browser bundle | |
| Session creation with `X-AI-App-Key` | |
| Session response shows `applicationId`, `applicationName`, `clientId` | |
| Message send and persisted history read-back | |
| Cross-application session access returns `404` | |
| Invalid/revoked key returns `401` | |
| Disallowed model returns `422` | |
| Provider failure and timeout handling | |
| Request IDs retained without credentials | |
| Rollback/replacement drill | |

## Scope boundary

The current release exposes key rotation and revocation only to administrators;
it does not expose session archive, trash, or delete endpoints. Keep those
operations in the administrator runbook until dedicated routes are implemented.
`agent_task` remains an administrator capability requiring both the Hub service
token and `X-Agent-Token`; an application key must never be granted that
capability.
