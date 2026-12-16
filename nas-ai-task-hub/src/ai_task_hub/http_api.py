from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import re
import secrets
import threading
import time
import uuid
import base64
import binascii
from collections import defaultdict, deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .config import Settings
from .direct import DirectError, DirectGateway
from .database import is_database_error
from .service import (
    AgentAuthorizationError,
    JobService,
    QueueFullError,
    StoragePressureError,
    ValidationError,
)


JOB_PATH = re.compile(r"^/v1/jobs/([0-9a-f-]{36})$")
JOB_RESULT_PATH = re.compile(r"^/v1/jobs/([0-9a-f-]{36})/result$")
JOB_CANCEL_PATH = re.compile(r"^/v1/jobs/([0-9a-f-]{36})/cancel$")
JOB_ARTIFACTS_PATH = re.compile(r"^/v1/jobs/([0-9a-f-]{36})/artifacts$")
JOB_ARTIFACT_PATH = re.compile(
    r"^/v1/jobs/([0-9a-f-]{36})/artifacts/([0-9a-f-]{36})$"
)
REQUEST_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
CLIENT_ID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
APP_ID = re.compile(r"^[A-Za-z0-9._:-]{3,64}$")
SESSION_PATH = re.compile(r"^/v1/sessions/([0-9a-f-]{36})$")
SESSION_MESSAGES_PATH = re.compile(r"^/v1/sessions/([0-9a-f-]{36})/messages$")
APP_ACTION_PATH = re.compile(r"^/v1/apps/([0-9a-f-]{36})/(revoke|rotate)$")
DIRECT_PATHS = {"/v1/responses", "/v1/chat/completions", "/v1/models"}
HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
}
FORWARDED_RESPONSE_HEADERS = {
    "cache-control",
    "content-type",
    "openai-organization",
    "openai-processing-ms",
    "openai-version",
    "retry-after",
    "x-request-id",
    "x-ratelimit-limit-requests",
    "x-ratelimit-limit-tokens",
    "x-ratelimit-remaining-requests",
    "x-ratelimit-remaining-tokens",
    "x-ratelimit-reset-requests",
    "x-ratelimit-reset-tokens",
}


class FixedWindowRateLimiter:
    def __init__(self, limit: int):
        self.limit = limit
        self.events: dict[str, deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - 60
        with self.lock:
            events = self.events[key]
            while events and events[0] < cutoff:
                events.popleft()
            if len(events) >= self.limit:
                retry_after = max(1, int(60 - (now - events[0])))
                return False, retry_after
            events.append(now)
            return True, 0


class ApiApplication:
    def __init__(self, settings: Settings, service: JobService):
        self.settings = settings
        self.service = service
        self.rate_limiter = FixedWindowRateLimiter(settings.rate_limit_per_minute)
        self.direct = DirectGateway(settings, service.database)

    def handler(self) -> type[BaseHTTPRequestHandler]:
        application = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version = "NasAiTaskHub/0.1"

            def do_GET(self) -> None:
                self._dispatch("GET")

            def do_POST(self) -> None:
                self._dispatch("POST")

            def _dispatch(self, method: str) -> None:
                try:
                    application.handle(self, method)
                except Exception as error:
                    if not is_database_error(error):
                        raise
                    print(
                        json.dumps(
                            {
                                "event": "http.database_busy",
                                "error": type(error).__name__,
                            }
                        ),
                        flush=True,
                    )
                    application._error(
                        self,
                        HTTPStatus.SERVICE_UNAVAILABLE,
                        "database_busy",
                        "Task database is temporarily unavailable",
                        application._request_id(self),
                    )

            def do_OPTIONS(self) -> None:
                self.send_response(HTTPStatus.METHOD_NOT_ALLOWED)
                self.send_header("Allow", "GET, POST")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, format_string: str, *args: Any) -> None:
                message = {
                    "event": "http.access",
                    "client": self.client_address[0],
                    "message": format_string % args,
                }
                print(json.dumps(message, ensure_ascii=True), flush=True)

        return Handler

    def handle(self, handler: BaseHTTPRequestHandler, method: str) -> None:
        request_id = self._request_id(handler)
        path = urlsplit(handler.path).path
        if method == "GET" and path == "/healthz":
            self._json(handler, HTTPStatus.OK, {"status": "ok"}, request_id)
            return
        if method == "GET" and path == "/readyz":
            database_ready = self.service.database.healthcheck()
            proxy_ready = self._cc_switch_health()
            ollama_ready = self._ollama_health()
            worker_ready = self.service.worker_healthy()
            executor_ready = (
                ollama_ready
                if self.settings.executor_mode == "ollama"
                else proxy_ready
            )
            status = (
                HTTPStatus.OK
                if database_ready and executor_ready and worker_ready
                else HTTPStatus.SERVICE_UNAVAILABLE
            )
            self._json(
                handler,
                status,
                {
                    "status": "ready" if status == 200 else "not_ready",
                    "database": database_ready,
                    "ccSwitch": proxy_ready,
                    "ollama": ollama_ready,
                    "worker": worker_ready,
                    "executor": self.settings.executor_mode,
                },
                request_id,
            )
            return

        if method == "GET" and path == "/dashboard":
            if not self._authorized(handler):
                self._error(
                    handler,
                    HTTPStatus.UNAUTHORIZED,
                    "unauthorized",
                    "Valid API token required",
                    request_id,
                    {"WWW-Authenticate": 'Basic realm="NAS AI Task Hub"'},
                )
                return
            if not self.settings.enable_dashboard:
                self._error(
                    handler,
                    HTTPStatus.NOT_FOUND,
                    "not_found",
                    "Dashboard is disabled",
                    request_id,
                )
                return
            self._dashboard(handler, request_id)
            return

        # Applications use their own scoped key for sessions. Registration and
        # listing remain administrator-only operations guarded by the Hub token.
        if path == "/v1/apps" and method == "POST":
            if not self._authorized(handler):
                self._error(handler, HTTPStatus.UNAUTHORIZED, "unauthorized", "Valid API token required", request_id)
                return
            self._register_application(handler, request_id)
            return
        if path == "/v1/apps" and method == "GET":
            if not self._authorized(handler):
                self._error(handler, HTTPStatus.UNAUTHORIZED, "unauthorized", "Valid API token required", request_id)
                return
            self._json(handler, HTTPStatus.OK, {"applications": self.service.database.list_applications()}, request_id)
            return
        if (match := APP_ACTION_PATH.fullmatch(path)) and method == "POST":
            if not self._authorized(handler):
                self._error(handler, HTTPStatus.UNAUTHORIZED, "unauthorized", "Valid API token required", request_id)
                return
            self._application_action(handler, request_id, match.group(1), match.group(2))
            return
        application = self._application(handler)
        if application and (path == "/v1/sessions" or SESSION_PATH.fullmatch(path) or SESSION_MESSAGES_PATH.fullmatch(path)):
            rate_key = hashlib.sha256(f"{handler.client_address[0]}:{application['id']}".encode()).hexdigest()
            allowed, retry_after = self.rate_limiter.allow(rate_key)
            if not allowed:
                self._error(handler, HTTPStatus.TOO_MANY_REQUESTS, "rate_limited", "Request rate exceeded", request_id, {"Retry-After": str(retry_after)})
                return
        if path == "/v1/sessions" and application:
            if method == "POST":
                self._create_session(handler, request_id, application)
                return
            if method == "GET":
                self._json(handler, HTTPStatus.OK, {"sessions": [self._public_session(item) for item in self.service.database.list_sessions(application["id"])]}, request_id)
                return
        if (match := SESSION_PATH.fullmatch(path)) and application:
            if method == "GET":
                self._get_session(handler, request_id, application, match.group(1))
                return
        if (match := SESSION_MESSAGES_PATH.fullmatch(path)) and application and method == "POST":
            self._send_session_message(handler, request_id, application, match.group(1))
            return
        app_allowed_path = path in DIRECT_PATHS or path == "/v1/simple-tasks"
        if not self._authorized(handler) and not (application and app_allowed_path):
            self._error(handler, HTTPStatus.UNAUTHORIZED, "unauthorized", "Valid API token required", request_id)
            return
        effective_client_id = application["client_id"] if application else self._client_id(handler)
        rate_key = hashlib.sha256(
            f"{handler.client_address[0]}:{self._provided_token(handler) or handler.headers.get('X-AI-App-Key', '')}".encode()
        ).hexdigest()
        allowed, retry_after = self.rate_limiter.allow(rate_key)
        if not allowed:
            self._error(
                handler,
                HTTPStatus.TOO_MANY_REQUESTS,
                "rate_limited",
                "Request rate exceeded",
                request_id,
                {"Retry-After": str(retry_after)},
            )
            return

        if method == "GET" and path == "/v1/status":
            self._json(handler, HTTPStatus.OK, self.service.status(), request_id)
            return
        if method == "GET" and path == "/openapi.json":
            openapi_path = Path("/app/openapi.json")
            if not openapi_path.is_file():
                openapi_path = Path(__file__).parents[2] / "openapi.json"
            self._raw(
                handler,
                HTTPStatus.OK,
                openapi_path.read_bytes(),
                request_id,
                {"Content-Type": "application/json; charset=utf-8"},
            )
            return
        if method == "GET" and path == "/v1/metrics":
            self._json(
                handler,
                HTTPStatus.OK,
                self.service.database.operational_metrics(),
                request_id,
            )
            return
        if method == "GET" and path == "/metrics":
            self._prometheus(handler, request_id)
            return
        if path in DIRECT_PATHS:
            self._proxy(handler, method, request_id, effective_client_id, application)
            return
        if method == "POST" and path == "/v1/simple-tasks":
            self._simple_task(handler, request_id, effective_client_id, application)
            return
        if method == "POST" and path == "/v1/jobs":
            self._submit_job(handler, request_id)
            return
        if method == "GET" and (match := JOB_PATH.fullmatch(path)):
            job = self.service.get(match.group(1))
            if not job:
                self._error(handler, HTTPStatus.NOT_FOUND, "job_not_found", "Job not found", request_id)
                return
            self._json(handler, HTTPStatus.OK, {"job": self._public_job(job)}, request_id)
            return
        if method == "GET" and (match := JOB_RESULT_PATH.fullmatch(path)):
            data = self.service.result(match.group(1))
            if not data:
                self._error(handler, HTTPStatus.NOT_FOUND, "job_not_found", "Job not found", request_id)
                return
            if data["job"]["status"] not in {"succeeded", "failed", "cancelled", "timed_out"}:
                self._error(handler, HTTPStatus.CONFLICT, "job_not_finished", "Job has not finished", request_id)
                return
            self._json(
                handler,
                HTTPStatus.OK,
                {"job": self._public_job(data["job"], include_result=True), "events": data["events"]},
                request_id,
            )
            return
        if method == "GET" and (match := JOB_ARTIFACTS_PATH.fullmatch(path)):
            artifacts = self.service.artifacts(match.group(1))
            if artifacts is None:
                self._error(
                    handler, HTTPStatus.NOT_FOUND, "job_not_found", "Job not found", request_id
                )
                return
            self._json(
                handler,
                HTTPStatus.OK,
                {"artifacts": [self._public_artifact(item) for item in artifacts]},
                request_id,
            )
            return
        if method == "GET" and (match := JOB_ARTIFACT_PATH.fullmatch(path)):
            artifact = self.service.artifact(match.group(1), match.group(2))
            if not artifact:
                self._error(
                    handler,
                    HTTPStatus.NOT_FOUND,
                    "artifact_not_found",
                    "Artifact not found",
                    request_id,
                )
                return
            self._artifact_download(handler, artifact, request_id)
            return
        if method == "POST" and (match := JOB_CANCEL_PATH.fullmatch(path)):
            if not self._discard_optional_body(handler, request_id):
                return
            job = self.service.cancel(match.group(1))
            if not job:
                self._error(handler, HTTPStatus.NOT_FOUND, "job_not_found", "Job not found", request_id)
                return
            self._json(handler, HTTPStatus.ACCEPTED, {"job": self._public_job(job)}, request_id)
            return
        if method == "POST" and path == "/v1/maintenance/cleanup":
            if not self._discard_optional_body(handler, request_id):
                return
            self._json(
                handler,
                HTTPStatus.OK,
                self.service.cleanup_expired_artifacts(),
                request_id,
            )
            return
        self._error(handler, HTTPStatus.NOT_FOUND, "not_found", "Route not found", request_id)

    def _application(self, handler: BaseHTTPRequestHandler) -> dict[str, Any] | None:
        authorization = handler.headers.get("Authorization", "")
        provided = handler.headers.get("X-AI-App-Key", "").strip()
        if authorization.lower().startswith(("bearer ", "basic ")):
            candidate = self._provided_token(handler)
            if candidate.startswith("aih_"):
                provided = candidate
        elif handler.headers.get("X-API-Key", "").strip().startswith("aih_"):
            provided = handler.headers.get("X-API-Key", "").strip()
        if not provided.startswith("aih_"):
            return None
        digest = hashlib.sha256(provided.encode("utf-8")).hexdigest()
        application = self.service.database.get_application_by_key_hash(digest)
        if application:
            self.service.database.touch_application(application["id"], time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        return application

    def _application_action(self, handler: BaseHTTPRequestHandler, request_id: str, application_id: str, action: str) -> None:
        if not self._discard_optional_body(handler, request_id):
            return
        application = self.service.database.get_application(application_id)
        if not application:
            self._error(handler, HTTPStatus.NOT_FOUND, "application_not_found", "Application not found", request_id)
            return
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        if action == "revoke":
            if not self.service.database.revoke_application(application_id, now):
                self._error(handler, HTTPStatus.CONFLICT, "application_not_active", "Application is not active", request_id)
                return
            self._json(handler, HTTPStatus.OK, {"applicationId": application_id, "status": "revoked"}, request_id)
            return
        api_key = f"aih_{secrets.token_urlsafe(32)}"
        if not self.service.database.rotate_application(application_id, hashlib.sha256(api_key.encode()).hexdigest(), f"...{api_key[-6:]}", now):
            self._error(handler, HTTPStatus.CONFLICT, "application_not_active", "Application is not active", request_id)
            return
        self._json(handler, HTTPStatus.OK, {"applicationId": application_id, "apiKey": api_key, "apiKeyHint": f"...{api_key[-6:]}", "warning": "Store this API key now; it will not be shown again."}, request_id)

    def _register_application(self, handler: BaseHTTPRequestHandler, request_id: str) -> None:
        payload = self._read_json(handler, request_id)
        if payload is None:
            return
        name = payload.get("name")
        purpose = payload.get("purpose")
        client_id = payload.get("clientId")
        allowed = payload.get("allowedModels", list((self.settings.model_aliases or {}).keys()))
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
            self._error(handler, HTTPStatus.UNPROCESSABLE_ENTITY, "invalid_name", "name is required and must be at most 120 characters", request_id)
            return
        if not isinstance(purpose, str) or not purpose.strip() or len(purpose.strip()) > 500:
            self._error(handler, HTTPStatus.UNPROCESSABLE_ENTITY, "invalid_purpose", "purpose is required and must be at most 500 characters", request_id)
            return
        if client_id is not None and (not isinstance(client_id, str) or not APP_ID.fullmatch(client_id)):
            self._error(handler, HTTPStatus.UNPROCESSABLE_ENTITY, "invalid_client_id", "clientId is invalid", request_id)
            return
        aliases = set((self.settings.model_aliases or {}).keys())
        if not isinstance(allowed, list) or not allowed or any(item not in aliases for item in allowed):
            self._error(handler, HTTPStatus.UNPROCESSABLE_ENTITY, "invalid_models", "allowedModels must contain known model aliases", request_id)
            return
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        application_id = str(uuid.uuid4())
        client_id = client_id or f"app-{application_id[:12]}"
        api_key = f"aih_{secrets.token_urlsafe(32)}"
        try:
            self.service.database.create_application({"id": application_id, "client_id": client_id, "name": name.strip(), "purpose": purpose.strip(), "api_key_hash": hashlib.sha256(api_key.encode()).hexdigest(), "api_key_hint": f"...{api_key[-6:]}", "allowed_models": sorted(set(allowed)), "created_at": now, "updated_at": now})
        except Exception as error:
            if "UNIQUE" in str(error).upper() or "unique" in str(error).lower():
                self._error(handler, HTTPStatus.CONFLICT, "application_exists", "clientId is already registered", request_id)
                return
            raise
        self._json(handler, HTTPStatus.CREATED, {"application": {"id": application_id, "clientId": client_id, "name": name.strip(), "purpose": purpose.strip(), "allowedModels": sorted(set(allowed)), "apiKeyHint": f"...{api_key[-6:]}", "createdAt": now}, "apiKey": api_key, "warning": "Store this API key now; it will not be shown again."}, request_id)

    def _create_session(self, handler: BaseHTTPRequestHandler, request_id: str, application: dict[str, Any]) -> None:
        payload = self._read_json(handler, request_id)
        if payload is None:
            return
        name, provider, model = payload.get("name"), payload.get("provider", "codex"), payload.get("model", "news-fast")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 160:
            self._error(handler, HTTPStatus.UNPROCESSABLE_ENTITY, "invalid_name", "name is required and must be at most 160 characters", request_id)
            return
        if provider != "codex":
            self._error(handler, HTTPStatus.UNPROCESSABLE_ENTITY, "provider_unavailable", "Only the codex provider is currently available through this API", request_id)
            return
        if model not in set(application.get("allowed_models", [])):
            self._error(handler, HTTPStatus.UNPROCESSABLE_ENTITY, "model_not_allowed", "model is not allowed for this application", request_id)
            return
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        session = {"id": str(uuid.uuid4()), "application_id": application["id"], "application_name": application["name"], "application_client_id": application["client_id"], "name": name.strip(), "provider": provider, "model_alias": model, "created_at": now, "updated_at": now}
        self.service.database.create_session(session)
        self._json(handler, HTTPStatus.CREATED, {"session": self._public_session(session), "messages": []}, request_id)

    def _get_session(self, handler: BaseHTTPRequestHandler, request_id: str, application: dict[str, Any], session_id: str) -> None:
        session = self.service.database.get_session(session_id, application["id"])
        if not session:
            self._error(handler, HTTPStatus.NOT_FOUND, "session_not_found", "Session not found", request_id)
            return
        self._json(handler, HTTPStatus.OK, {"session": self._public_session(session), "messages": self.service.database.list_messages(session_id)}, request_id)

    def _send_session_message(self, handler: BaseHTTPRequestHandler, request_id: str, application: dict[str, Any], session_id: str) -> None:
        session = self.service.database.get_session(session_id, application["id"])
        if not session:
            self._error(handler, HTTPStatus.NOT_FOUND, "session_not_found", "Session not found", request_id)
            return
        payload = self._read_json(handler, request_id)
        if payload is None:
            return
        content, model = payload.get("content"), payload.get("model", session["model_alias"])
        if not isinstance(content, str) or not content.strip() or len(content) > self.settings.maximum_prompt_chars:
            self._error(handler, HTTPStatus.UNPROCESSABLE_ENTITY, "invalid_content", "content is required and within the configured limit", request_id)
            return
        if model not in set(application.get("allowed_models", [])):
            self._error(handler, HTTPStatus.UNPROCESSABLE_ENTITY, "model_not_allowed", "model is not allowed for this application", request_id)
            return
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        history = self.service.database.list_messages(session_id)
        pending_messages = [*history, {"role": "user", "content": content.strip()}]
        try:
            response = self.direct.request(method="POST", path="/v1/chat/completions", payload={"model": model, "messages": [{"role": item["role"], "content": item["content"]} for item in pending_messages]}, request_id=request_id, client_id=application["client_id"])
        except DirectError as error:
            self._error(handler, HTTPStatus(error.status), error.code, str(error), request_id)
            return
        if not 200 <= response.status < 300:
            self._raw(handler, response.status, response.body, request_id, response.headers)
            return
        try:
            upstream = json.loads(response.body)
        except (TypeError, ValueError, json.JSONDecodeError):
            self._error(handler, HTTPStatus.BAD_GATEWAY, "invalid_provider_response", "Provider returned invalid JSON", request_id)
            return
        assistant = ""
        choices = upstream.get("choices") if isinstance(upstream, dict) else None
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            message = choices[0].get("message")
            if isinstance(message, dict) and isinstance(message.get("content"), str):
                assistant = message["content"]
        if not assistant:
            self._error(handler, HTTPStatus.BAD_GATEWAY, "invalid_provider_response", "Provider response did not contain an assistant message", request_id)
            return
        self.service.database.add_message({"id": str(uuid.uuid4()), "session_id": session_id, "role": "user", "content": content.strip(), "model_alias": model, "request_id": request_id, "created_at": now})
        assistant_now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.service.database.add_message({"id": str(uuid.uuid4()), "session_id": session_id, "role": "assistant", "content": assistant, "model_alias": model, "request_id": request_id, "created_at": assistant_now})
        self.service.database.update_session_model(session_id, application["id"], model, assistant_now)
        current_session = self.service.database.get_session(session_id, application["id"]) or session
        self._json(handler, HTTPStatus.OK, {"session": self._public_session(current_session), "message": {"role": "assistant", "content": assistant, "model": model}, "upstream": upstream}, request_id)

    @staticmethod
    def _public_session(session: dict[str, Any]) -> dict[str, Any]:
        return {"id": session["id"], "name": session["name"], "provider": session["provider"], "model": session["model_alias"], "status": session.get("status", "active"), "applicationId": session["application_id"], "applicationName": session.get("application_name"), "clientId": session.get("application_client_id"), "createdAt": session["created_at"], "updatedAt": session["updated_at"]}

    def _submit_job(self, handler: BaseHTTPRequestHandler, request_id: str) -> None:
        payload = self._read_json(handler, request_id)
        if payload is None:
            return
        idempotency_key = handler.headers.get("Idempotency-Key", "").strip() or None
        try:
            job, created = self.service.submit(
                payload,
                request_id=request_id,
                idempotency_key=idempotency_key,
                agent_authorized=self._agent_authorized(handler),
            )
        except ValidationError as error:
            self._error(handler, HTTPStatus.UNPROCESSABLE_ENTITY, error.code, str(error), request_id)
            return
        except AgentAuthorizationError as error:
            self._error(
                handler,
                HTTPStatus.FORBIDDEN,
                "agent_capability_required",
                str(error),
                request_id,
            )
            return
        except StoragePressureError as error:
            self._error(
                handler,
                HTTPStatus.INSUFFICIENT_STORAGE,
                "storage_pressure",
                str(error),
                request_id,
            )
            return
        except QueueFullError:
            self._error(
                handler,
                HTTPStatus.SERVICE_UNAVAILABLE,
                "queue_full",
                "Job queue is full",
                request_id,
                {"Retry-After": "30"},
            )
            return
        self._json(
            handler,
            HTTPStatus.ACCEPTED if created else HTTPStatus.OK,
            {"created": created, "job": self._public_job(job)},
            request_id,
        )

    def _proxy(self, handler: BaseHTTPRequestHandler, method: str, request_id: str, client_id: str, application: dict[str, Any] | None = None) -> None:
        path = urlsplit(handler.path).path
        if (path == "/v1/models" and method != "GET") or (
            path != "/v1/models" and method != "POST"
        ):
            self._error(handler, HTTPStatus.METHOD_NOT_ALLOWED, "method_not_allowed", "Method not allowed", request_id)
            return
        body = b""
        if method == "POST":
            body = self._read_body(handler, request_id)
            if body is None:
                return
            try:
                parsed = json.loads(body)
            except json.JSONDecodeError:
                self._error(handler, HTTPStatus.BAD_REQUEST, "invalid_json", "Request body must be JSON", request_id)
                return
            if not isinstance(parsed, dict):
                self._error(handler, HTTPStatus.BAD_REQUEST, "invalid_json", "Request body must be a JSON object", request_id)
                return
            if application:
                requested_model = parsed.get("model", "news-fast")
                if not isinstance(requested_model, str) or requested_model not in set(application.get("allowed_models", [])):
                    self._error(handler, HTTPStatus.UNPROCESSABLE_ENTITY, "model_not_allowed", "model is not allowed for this application", request_id)
                    return

        try:
            response = self.direct.request(
                method=method,
                path=path,
                payload=parsed if method == "POST" else None,
                request_id=request_id,
                client_id=client_id,
                use_cache=handler.headers.get("X-AI-Hub-Cache", "").lower()
                in {"1", "true", "yes"},
            )
        except DirectError as error:
            self._error(
                handler,
                HTTPStatus(error.status),
                error.code,
                str(error),
                request_id,
            )
            return
        response_headers = dict(response.headers)
        response_headers["X-AI-Hub-Model-Alias"] = response.model_alias
        response_headers["X-AI-Hub-Resolved-Model"] = response.resolved_model
        response_headers["X-AI-Hub-Cache"] = "HIT" if response.cache_hit else "MISS"
        if application and path == "/v1/models" and response.status == HTTPStatus.OK:
            try:
                models_payload = json.loads(response.body)
                if isinstance(models_payload, dict) and isinstance(models_payload.get("data"), list):
                    aliases = sorted(set(application.get("allowed_models", [])))
                    models_payload["data"] = [
                        {
                            "id": alias,
                            "object": "model",
                            "owned_by": "nas-ai-task-hub",
                        }
                        for alias in aliases
                    ]
                    self._raw(
                        handler,
                        response.status,
                        json.dumps(models_payload, ensure_ascii=False).encode("utf-8"),
                        request_id,
                        response_headers,
                    )
                    return
            except (TypeError, ValueError, json.JSONDecodeError):
                pass
        self._raw(
            handler,
            response.status,
            response.body,
            request_id,
            response_headers,
        )

    def _simple_task(self, handler: BaseHTTPRequestHandler, request_id: str, client_id: str, application: dict[str, Any] | None = None) -> None:
        payload = self._read_json(handler, request_id)
        if payload is None:
            return
        if application:
            requested_model = payload.get("model", "news-fast")
            if not isinstance(requested_model, str) or requested_model not in set(application.get("allowed_models", [])):
                self._error(handler, HTTPStatus.UNPROCESSABLE_ENTITY, "model_not_allowed", "model is not allowed for this application", request_id)
                return
        try:
            result = self.direct.structured_task(
                payload,
                request_id=request_id,
                client_id=client_id,
            )
        except DirectError as error:
            self._error(
                handler, HTTPStatus(error.status), error.code, str(error), request_id
            )
            return
        self._json(handler, HTTPStatus.OK, result, request_id)

    def _cc_switch_health(self) -> bool:
        target = urlsplit(self.settings.cc_switch_base_url)
        connection_class = http.client.HTTPSConnection if target.scheme == "https" else http.client.HTTPConnection
        connection = connection_class(target.hostname, target.port, timeout=2)
        try:
            connection.request("GET", (target.path.rstrip("/") + "/health") or "/health")
            response = connection.getresponse()
            response.read()
            return response.status == HTTPStatus.OK
        except (OSError, http.client.HTTPException):
            return False
        finally:
            connection.close()

    def _ollama_health(self) -> bool:
        target = urlsplit(self.settings.ollama_base_url)
        connection_class = http.client.HTTPSConnection if target.scheme == "https" else http.client.HTTPConnection
        connection = connection_class(target.hostname, target.port, timeout=2)
        try:
            path = (target.path.rstrip("/") + "/api/tags") or "/api/tags"
            connection.request("GET", path)
            response = connection.getresponse()
            payload = json.loads(response.read())
            names = {
                model.get("name")
                for model in payload.get("models", [])
                if isinstance(model, dict)
            }
            return response.status == HTTPStatus.OK and self.settings.ollama_model in names
        except (OSError, ValueError, json.JSONDecodeError, http.client.HTTPException):
            return False
        finally:
            connection.close()

    def _read_json(self, handler: BaseHTTPRequestHandler, request_id: str) -> dict[str, Any] | None:
        body = self._read_body(handler, request_id)
        if body is None:
            return None
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            self._error(handler, HTTPStatus.BAD_REQUEST, "invalid_json", "Request body must be JSON", request_id)
            return None
        if not isinstance(payload, dict):
            self._error(handler, HTTPStatus.BAD_REQUEST, "invalid_json", "Request body must be a JSON object", request_id)
            return None
        return payload

    def _read_body(self, handler: BaseHTTPRequestHandler, request_id: str) -> bytes | None:
        raw_length = handler.headers.get("Content-Length", "")
        try:
            length = int(raw_length)
        except ValueError:
            self._error(handler, HTTPStatus.LENGTH_REQUIRED, "content_length_required", "Valid Content-Length required", request_id)
            return None
        if length <= 0:
            self._error(handler, HTTPStatus.BAD_REQUEST, "empty_body", "Request body is required", request_id)
            return None
        if length > self.settings.maximum_request_bytes:
            self._error(handler, HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "request_too_large", "Request body exceeds configured limit", request_id)
            return None
        return handler.rfile.read(length)

    def _discard_optional_body(self, handler: BaseHTTPRequestHandler, request_id: str) -> bool:
        raw_length = handler.headers.get("Content-Length", "0")
        try:
            length = int(raw_length)
        except ValueError:
            self._error(handler, HTTPStatus.BAD_REQUEST, "invalid_content_length", "Content-Length must be an integer", request_id)
            return False
        if length < 0 or length > self.settings.maximum_request_bytes:
            self._error(handler, HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "request_too_large", "Request body exceeds configured limit", request_id)
            return False
        if length:
            handler.rfile.read(length)
        return True

    def _authorized(self, handler: BaseHTTPRequestHandler) -> bool:
        provided = self._provided_token(handler)
        return bool(provided) and hmac.compare_digest(provided, self.settings.api_token)

    @staticmethod
    def _provided_token(handler: BaseHTTPRequestHandler) -> str:
        authorization = handler.headers.get("Authorization", "")
        if authorization.lower().startswith("bearer "):
            return authorization[7:].strip()
        if authorization.lower().startswith("basic "):
            try:
                decoded = base64.b64decode(authorization[6:].strip(), validate=True).decode()
                _, password = decoded.split(":", 1)
                return password
            except (binascii.Error, UnicodeDecodeError, ValueError):
                return ""
        return handler.headers.get("X-API-Key", "").strip()

    def _agent_authorized(self, handler: BaseHTTPRequestHandler) -> bool:
        provided = handler.headers.get("X-Agent-Token", "").strip()
        return bool(self.settings.agent_token and provided) and hmac.compare_digest(
            provided, self.settings.agent_token
        )

    @staticmethod
    def _client_id(handler: BaseHTTPRequestHandler) -> str:
        provided = handler.headers.get("X-Client-ID", "default").strip()
        return provided if CLIENT_ID.fullmatch(provided) else "default"

    @staticmethod
    def _request_id(handler: BaseHTTPRequestHandler) -> str:
        provided = handler.headers.get("X-Request-ID", "").strip()
        return provided if REQUEST_ID.fullmatch(provided) else str(uuid.uuid4())

    @staticmethod
    def _public_job(job: dict[str, Any], include_result: bool = False) -> dict[str, Any]:
        public = {
            "id": job["id"],
            "requestId": job["request_id"],
            "taskType": job["task_type"],
            "status": job["status"],
            "priority": job["priority"],
            "attempt": job["attempt"],
            "timeoutSeconds": job["timeout_seconds"],
            "model": job["model"],
            "metadata": {
                key: value
                for key, value in job["metadata"].items()
                if not key.startswith("_")
            },
            "promptVersion": job["metadata"].get("_promptVersion"),
            "capability": job["metadata"].get("_capability", "analysis"),
            "createdAt": job["created_at"],
            "updatedAt": job["updated_at"],
            "startedAt": job["started_at"],
            "finishedAt": job["finished_at"],
            "cancelRequested": job["cancel_requested"],
            "error": (
                {"code": job["error_code"], "message": job["error_message"]}
                if job["error_code"]
                else None
            ),
        }
        if include_result:
            public["result"] = job["result"]
        return public

    @staticmethod
    def _public_artifact(artifact: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": artifact["id"],
            "jobId": artifact["job_id"],
            "name": artifact["name"],
            "mediaType": artifact["media_type"],
            "sizeBytes": artifact["size_bytes"],
            "sha256": artifact["sha256"],
            "createdAt": artifact["created_at"],
            "expiresAt": artifact["expires_at"],
        }

    def _artifact_download(
        self,
        handler: BaseHTTPRequestHandler,
        artifact: dict[str, Any],
        request_id: str,
    ) -> None:
        root = self.settings.artifact_root.resolve()
        path = Path(artifact["path"])
        try:
            resolved = path.resolve()
            if root not in resolved.parents or not resolved.is_file() or path.is_symlink():
                raise OSError("artifact path is unavailable")
            body = resolved.read_bytes()
        except OSError:
            self._error(
                handler,
                HTTPStatus.NOT_FOUND,
                "artifact_unavailable",
                "Artifact file is unavailable",
                request_id,
            )
            return
        safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(artifact["name"]).name)
        self._raw(
            handler,
            HTTPStatus.OK,
            body,
            request_id,
            {
                "Content-Type": artifact["media_type"],
                "Content-Disposition": f'attachment; filename="{safe_name}"',
                "X-Artifact-SHA256": artifact["sha256"],
            },
        )

    def _prometheus(
        self, handler: BaseHTTPRequestHandler, request_id: str
    ) -> None:
        status = self.service.status()
        operational = status["metrics"]
        lines = [
            "# TYPE nas_ai_hub_jobs gauge",
            *[
                f'nas_ai_hub_jobs{{status="{name}"}} {value}'
                for name, value in status["jobs"].items()
            ],
            "# TYPE nas_ai_hub_storage_free_bytes gauge",
            f'nas_ai_hub_storage_free_bytes {status["storage"]["freeBytes"]}',
            "# TYPE nas_ai_hub_direct_requests_total counter",
            f'nas_ai_hub_direct_requests_total {operational["direct"]["requests"] or 0}',
            "# TYPE nas_ai_hub_direct_tokens_total counter",
            f'nas_ai_hub_direct_tokens_total {operational["direct"]["tokens"] or 0}',
            "# TYPE nas_ai_hub_direct_cache_hits_total counter",
            f'nas_ai_hub_direct_cache_hits_total {operational["direct"]["cache_hits"] or 0}',
        ]
        self._raw(
            handler,
            HTTPStatus.OK,
            ("\n".join(lines) + "\n").encode("utf-8"),
            request_id,
            {"Content-Type": "text/plain; version=0.0.4; charset=utf-8"},
        )

    def _dashboard(self, handler: BaseHTTPRequestHandler, request_id: str) -> None:
        body = b"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>NAS AI Task Hub</title>
<style>
:root{color-scheme:light;background:#f4f6f8;color:#17202a;font:14px system-ui,sans-serif}
*{box-sizing:border-box}body{margin:0}header{background:#17202a;color:#fff;padding:18px 24px}
h1{font-size:20px;margin:0;letter-spacing:0}main{max-width:1100px;margin:auto;padding:20px 24px}
.summary{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-bottom:22px}
.metric{background:#fff;border:1px solid #d9e0e6;border-radius:6px;padding:14px;min-height:86px}
.metric span{display:block;color:#5d6d7e;font-size:12px}.metric strong{display:block;font-size:24px;margin-top:8px}
section{border-top:1px solid #cdd6dd;padding:18px 0}h2{font-size:15px;margin:0 0 12px}
table{width:100%;border-collapse:collapse;background:#fff}th,td{text-align:left;padding:9px;border-bottom:1px solid #e5eaee}
.ok{color:#137333}.warn{color:#9a6700}.bad{color:#b3261e}.muted{color:#667681}
@media(max-width:720px){.summary{grid-template-columns:repeat(2,minmax(0,1fr))}main{padding:16px}table{font-size:12px}}
</style>
</head>
<body><header><h1>NAS AI Task Hub</h1></header><main>
<div class="summary">
<div class="metric"><span>Executor</span><strong id="executor">...</strong></div>
<div class="metric"><span>Queue</span><strong id="queue">...</strong></div>
<div class="metric"><span>Success</span><strong id="success">...</strong></div>
<div class="metric"><span>Free storage</span><strong id="storage">...</strong></div>
</div>
<section><h2>Runtime</h2><table><tbody id="runtime"></tbody></table></section>
<section><h2>Recent errors</h2><table><thead><tr><th>Time</th><th>Task</th><th>Code</th><th>Message</th></tr></thead><tbody id="errors"></tbody></table></section>
<p class="muted" id="updated"></p>
</main><script>
const text=(id,value)=>document.getElementById(id).textContent=value;
const cell=value=>{const td=document.createElement('td');td.textContent=value??'';return td};
async function refresh(){
 const response=await fetch('/v1/status',{cache:'no-store'});
 if(!response.ok){throw new Error('status '+response.status)}
 const data=await response.json(), jobs=data.jobs, metrics=data.metrics;
 text('executor',data.executor);text('queue',jobs.queued+' / '+data.queueLimit);
 const total=metrics.jobs.total||0,ok=metrics.jobs.succeeded||0;
 text('success',total?Math.round(ok/total*100)+'%':'-');
 text('storage',(data.storage.freeBytes/1073741824).toFixed(1)+' GB');
 const rows=[['Model',data.model],['Analysis sandbox',data.permissions.analysisSandbox],['Agent sandbox',data.permissions.agentSandbox],['Direct requests',metrics.direct.requests||0],['Tokens',metrics.direct.tokens||0],['Cache hits',metrics.direct.cache_hits||0]];
 const runtime=document.getElementById('runtime');runtime.replaceChildren();
 for(const row of rows){const tr=document.createElement('tr');tr.append(cell(row[0]),cell(row[1]));runtime.append(tr)}
 const errors=document.getElementById('errors');errors.replaceChildren();
 for(const item of metrics.recentErrors){const tr=document.createElement('tr');tr.append(cell(item.updated_at),cell(item.task_type),cell(item.error_code),cell(item.error_message));errors.append(tr)}
 text('updated','Updated '+new Date().toLocaleString());
}
refresh().catch(error=>text('updated','Unavailable: '+error.message));setInterval(refresh,30000);
</script></body></html>"""
        self._raw(
            handler,
            HTTPStatus.OK,
            body,
            request_id,
            {
                "Content-Type": "text/html; charset=utf-8",
                "Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'",
            },
        )

    @staticmethod
    def _raw(
        handler: BaseHTTPRequestHandler,
        status: int | HTTPStatus,
        body: bytes,
        request_id: str,
        headers: dict[str, str] | None = None,
    ) -> None:
        handler.send_response(status)
        normalized = {key.lower() for key in (headers or {})}
        if "content-type" not in normalized:
            handler.send_header("Content-Type", "application/octet-stream")
        for key, value in (headers or {}).items():
            if key.lower() not in {"content-length", "connection", "transfer-encoding"}:
                handler.send_header(key, value)
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("X-AI-Hub-Request-ID", request_id)
        handler.send_header("Connection", "close")
        handler.end_headers()
        handler.wfile.write(body)
        handler.close_connection = True

    @staticmethod
    def _json(
        handler: BaseHTTPRequestHandler,
        status: HTTPStatus,
        payload: dict[str, Any],
        request_id: str,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        handler.send_response(status)
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("X-AI-Hub-Request-ID", request_id)
        for key, value in (extra_headers or {}).items():
            handler.send_header(key, value)
        handler.end_headers()
        handler.wfile.write(body)

    def _error(
        self,
        handler: BaseHTTPRequestHandler,
        status: HTTPStatus,
        code: str,
        message: str,
        request_id: str,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self._json(
            handler,
            status,
            {"error": {"code": code, "message": message, "requestId": request_id}},
            request_id,
            extra_headers,
        )


def create_server(settings: Settings, service: JobService) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((settings.host, settings.port), ApiApplication(settings, service).handler())
    server.daemon_threads = True
    return server
