from __future__ import annotations

from copy import deepcopy
from typing import Any


_JOB_CONTRACT: dict[str, Any] = {
    "contractVersion": 1,
    "request": {
        "required": ["capability", "input"],
        "optional": [
            "mode",
            "modelId",
            "requiredDevice",
            "timeoutSeconds",
            "maxAttempts",
            "idempotencyKey",
        ],
        "idempotency": "same key + same normalized request reuses the original job; changed payload is a conflict",
    },
    "statuses": {
        "queued": {"terminal": False, "canCancel": True},
        "loading": {"terminal": False, "canCancel": True},
        "running": {"terminal": False, "canCancel": True},
        "saving": {"terminal": False, "canCancel": True},
        "completed": {"terminal": True, "canCancel": False},
        "failed": {"terminal": True, "canCancel": False},
        "cancelled": {"terminal": True, "canCancel": False},
        "dead_letter": {"terminal": True, "canCancel": False},
    },
    "progress": {
        "fields": ["percent", "phase", "message", "etaSeconds", "updatedAt"],
        "percent": {"minimum": 0, "maximum": 100},
        "etaSeconds": "optional non-negative integer; null when unknown",
        "monotonic": "percent does not decrease within one attempt",
    },
    "cancellation": {
        "endpoint": "POST /v1/jobs/{id}/cancel",
        "acceptedFrom": ["queued", "loading", "running", "saving"],
        "result": "cancelled",
        "workerSignal": "best_effort_cooperative; lease is cleared immediately",
    },
    "errors": [
        {"code": "invalid_input", "retryable": False},
        {"code": "policy_blocked", "retryable": False},
        {"code": "model_unavailable", "retryable": True},
        {"code": "resource_exhausted", "retryable": True},
        {"code": "worker_crash", "retryable": True},
        {"code": "lease_expired", "retryable": True},
        {"code": "timeout", "retryable": True},
        {"code": "cancelled", "retryable": False},
    ],
    "retry": {
        "retryable": "increment attempt and return to queued while attempt < maxAttempts",
        "exhausted": "dead_letter with deadLetteredAt and lastError",
        "resultCommit": "requires worker lease and a result idempotency key",
    },
    "taskProfiles": {
        "text": {"phases": ["queued", "loading", "running", "saving"], "streaming": True},
        "image": {"phases": ["queued", "loading", "running", "saving"], "streaming": False},
        "music": {"phases": ["queued", "loading", "running", "saving"], "streaming": False},
        "embedding": {"phases": ["queued", "loading", "running", "saving"], "streaming": False},
        "export": {"phases": ["queued", "saving"], "streaming": False},
    },
}

_EXECUTION_MODES: dict[str, Any] = {
    "contractVersion": 1,
    "modes": {
        "sync_light": {
            "useFor": "small, bounded local work whose result fits one response",
            "response": "200 application/json",
            "maxDurationSeconds": 30,
            "capabilities": ["embedding"],
            "cancellation": "request timeout or client disconnect",
        },
        "stream_text": {
            "useFor": "incremental text generation where partial tokens are useful",
            "response": "200 text/event-stream",
            "capabilities": ["text"],
            "events": ["job.started", "text.delta", "job.progress", "job.completed", "job.failed"],
            "reconnect": "Last-Event-ID resumes from the last durable event; duplicate events are ignored by event ID",
            "cancellation": "client sends the job cancel operation; worker stops cooperatively",
        },
        "async_heavy": {
            "useFor": "long-running or artifact-producing work",
            "response": "202 application/json with job ID",
            "capabilities": ["text", "image", "music", "embedding"],
            "poll": "GET /v1/jobs/{id}; clients may also subscribe to future event delivery",
            "cancellation": "POST /v1/jobs/{id}/cancel",
        },
    },
    "selection": "The client declares a mode; the server rejects a capability/mode mismatch instead of silently changing transport.",
}

_ARTIFACT_CONTRACT: dict[str, Any] = {
    "contractVersion": 1,
    "states": {
        "temporary": {"retention": "until job terminal + cleanup window", "download": "owner_only"},
        "result": {"retention": "application policy", "download": "owner_or_explicit_grant"},
        "archived": {"retention": "operator policy or backup retention", "download": "owner_or_explicit_grant"},
        "quarantined": {"retention": "until security review", "download": "blocked"},
        "expired": {"retention": "purge queue", "download": "blocked"},
        "deleted": {"retention": "tombstone only", "download": "blocked"},
    },
    "transitions": {
        "temporary": ["result", "quarantined", "expired", "deleted"],
        "result": ["archived", "quarantined", "expired", "deleted"],
        "archived": ["result", "expired", "deleted"],
        "quarantined": ["result", "expired", "deleted"],
        "expired": ["deleted"],
        "deleted": [],
    },
    "record": [
        "artifactId", "ownerApp", "jobId", "type", "mimeType", "byteLength",
        "sha256", "storageKey", "createdAt", "expiresAt", "sourceArtifactIds",
    ],
    "download": {
        "authorization": "owner app or explicit operator grant checked before every request",
        "url": "short-lived, single-artifact URL; never expose storageKey",
        "cache": "private, no-store",
        "range": "single HTTP byte range with 206, Content-Range and Accept-Ranges; authorization repeats for every request",
    },
    "deletion": {
        "preview": "show every job/input/output reference before deletion",
        "order": "revoke URLs -> remove bytes -> remove metadata -> retain minimal tombstone",
        "crossApp": "do not reveal whether another app has a same-hash private artifact",
    },
    "backup": {
        "include": ["metadata", "bytes", "sha256", "ownerApp", "jobId", "retention state"],
        "restore": "verify hash before making an artifact downloadable",
        "encrypted": "operator-managed backup encryption required",
    },
}

_ROUTING_CONTRACT: dict[str, Any] = {
    "contractVersion": 1,
    "routing": {
        "explicitModel": "optional modelId; still requires enabled, rollout>0, reviewed license, capability and device fit",
        "modes": ["auto", "quality", "speed", "privacy", "cost"],
        "privacy": "explicit or automatic selection must be local-only",
        "explanation": "routeExplanation records whether selection was explicit or scored",
    },
}

_APPLICATION_POLICY_CONTRACT: dict[str, Any] = {
    "contractVersion": 1,
    "identity": ["applicationId", "displayName", "owner"],
    "capabilities": {
        "allowList": "explicit list of capability values; empty means no dispatch permission",
        "modelAllowList": "optional model IDs; still subject to license and rollout gates",
        "modes": ["auto", "quality", "speed", "privacy", "cost"],
    },
    "limits": {
        "maxConcurrentJobs": {"minimum": 1, "scope": "application"},
        "maxDailyJobs": {"minimum": 1, "scope": "UTC day"},
        "maxInputBytes": {"minimum": 1, "scope": "one request"},
        "maxOutputBytes": {"minimum": 1, "scope": "one result artifact"},
        "maxArtifactBytes": {"minimum": 1, "scope": "application retained artifacts"},
        "defaultTimeoutSeconds": {"minimum": 1, "maximum": 86400},
        "maxAttempts": {"minimum": 1, "maximum": 10},
    },
    "scheduling": {
        "priority": {"values": ["low", "normal", "high"], "default": "normal"},
        "fairness": "priority cannot starve another application; scheduler records the decision",
        "overLimit": "reject with a stable quota error; do not silently downgrade or queue without a bound",
    },
    "audit": ["applicationId", "jobId", "limit", "observed", "decision", "at"],
}

_API_CONTRACT: dict[str, Any] = {
    "openapi": "3.1.0",
    "info": {
        "title": "Local AI Model Hub API",
        "version": "0.1.0",
        "description": "Draft contract for the local-first control plane; provider execution is explicit.",
    },
    "servers": [{"url": "http://127.0.0.1:8130"}],
    "paths": {
        "/healthz": {"get": {"responses": {"200": {"description": "healthy"}}}},
        "/v1/contracts/jobs": {"get": {"responses": {"200": {"description": "job contract"}}}},
        "/v1/models": {
            "get": {"responses": {"200": {"description": "model list"}}},
            "post": {"responses": {"201": {"description": "model registered"}, "422": {"description": "validation error"}}},
        },
        "/v1/router/dispatch": {
            "post": {"responses": {"202": {"description": "job created"}, "200": {"description": "idempotent reuse"}, "422": {"description": "route rejected"}}},
        },
        "/v1/jobs/claim": {"post": {"responses": {"200": {"description": "claimed job or null"}}}},
        "/v1/jobs/{id}": {"get": {"responses": {"200": {"description": "job state"}, "404": {"description": "not found"}}}},
        "/v1/jobs/{id}/lease": {"post": {"responses": {"200": {"description": "lease renewed"}, "422": {"description": "lease rejected"}}}},
        "/v1/jobs/{id}/result": {"post": {"responses": {"201": {"description": "result committed"}, "200": {"description": "duplicate result"}, "422": {"description": "result rejected"}}}},
        "/v1/jobs/{id}/cancel": {"post": {"responses": {"202": {"description": "cancelled"}}}},
    },
    "events": {
        "job": ["job.started", "job.progress", "job.lease_expired", "job.retrying", "job.completed", "job.failed", "job.cancelled"],
        "result": ["result.accepted", "result.duplicate", "result.rejected"],
        "required": ["eventId", "eventType", "jobId", "at"],
        "ordering": "eventId is unique per job; clients deduplicate and persist the last seen ID",
    },
    "errors": [
        {"code": "invalid_input", "http": 422, "retryable": False},
        {"code": "idempotency_conflict", "http": 422, "retryable": False},
        {"code": "model_not_found", "http": 422, "retryable": False},
        {"code": "model_license_not_reviewed", "http": 422, "retryable": False},
        {"code": "privacy_requires_local_model", "http": 422, "retryable": False},
        {"code": "lease_mismatch", "http": 422, "retryable": True},
        {"code": "lease_expired", "http": 422, "retryable": True},
        {"code": "result_already_submitted", "http": 422, "retryable": False},
        {"code": "quota_exceeded", "http": 429, "retryable": True},
    ],
    "sdkExamples": {
        "python": "requests.post(base + '/v1/router/dispatch', json=payload, timeout=10)",
        "typescript": "await fetch(base + '/v1/router/dispatch', {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify(payload)})",
    },
}


def job_contract() -> dict[str, Any]:
    """Return an isolated copy so callers cannot mutate the contract."""

    return deepcopy(_JOB_CONTRACT)


def execution_modes() -> dict[str, Any]:
    return deepcopy(_EXECUTION_MODES)


def artifact_contract() -> dict[str, Any]:
    return deepcopy(_ARTIFACT_CONTRACT)


def routing_contract() -> dict[str, Any]:
    return deepcopy(_ROUTING_CONTRACT)


def application_policy_contract() -> dict[str, Any]:
    return deepcopy(_APPLICATION_POLICY_CONTRACT)


def api_contract() -> dict[str, Any]:
    return deepcopy(_API_CONTRACT)
