from __future__ import annotations

import json
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from .domain import Capability, JobStatus, Model
from .contracts import (
    application_policy_contract,
    api_contract,
    artifact_contract,
    execution_modes,
    job_contract,
    routing_contract,
)
from .service import HubService, NoEligibleModel
from .observability import error_payload, trace_id


MODEL_PATTERN = re.compile(r"^/v1/models/([^/]+)$")
MODEL_UPGRADE_PATTERN = re.compile(r"^/v1/models/([^/]+)/upgrade$")
MODEL_LIFECYCLE_PATTERN = re.compile(r"^/v1/models/([^/]+)/(promote|rollback)$")
JOB_PATTERN = re.compile(r"^/v1/jobs/([^/]+)$")
JOB_CANCEL_PATTERN = re.compile(r"^/v1/jobs/([^/]+)/cancel$")
JOB_FAIL_PATTERN = re.compile(r"^/v1/jobs/([^/]+)/fail$")
JOB_REQUEUE_PATTERN = re.compile(r"^/v1/jobs/([^/]+)/requeue$")
JOB_LEASE_PATTERN = re.compile(r"^/v1/jobs/([^/]+)/lease$")
JOB_RESULT_PATTERN = re.compile(r"^/v1/jobs/([^/]+)/result$")
JOB_EVENTS_PATTERN = re.compile(r"^/v1/jobs/([^/]+)/events$")


class HubHttpServer(ThreadingHTTPServer):
    def __init__(self, address: tuple[str, int], service: HubService):
        self.service = service
        super().__init__(address, HubRequestHandler)


class HubRequestHandler(BaseHTTPRequestHandler):
    server: HubHttpServer

    def log_message(self, _format: str, *_args: object) -> None:
        return

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("X-Trace-Id", self._request_trace_id())
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _request_trace_id(self) -> str:
        current = getattr(self, "_trace_id", None)
        if current:
            return current
        current = trace_id(self.headers.get("X-Trace-Id"))
        self._trace_id = current
        return current

    def _body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length < 1 or length > 1_000_000:
            raise ValueError("A JSON body between 1 byte and 1 MB is required")
        payload = json.loads(self.rfile.read(length))
        if not isinstance(payload, dict):
            raise ValueError("JSON body must be an object")
        return payload

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/healthz":
            self._json(HTTPStatus.OK, {"status": "ok"})
            return
        if path == "/v1/capabilities":
            self._json(
                HTTPStatus.OK,
                {"items": [capability.value for capability in Capability]},
            )
            return
        if path == "/v1/contracts/jobs":
            self._json(HTTPStatus.OK, job_contract())
            return
        if path == "/v1/contracts/execution-modes":
            self._json(HTTPStatus.OK, execution_modes())
            return
        if path == "/v1/contracts/artifacts":
            self._json(HTTPStatus.OK, artifact_contract())
            return
        if path == "/v1/contracts/routing":
            self._json(HTTPStatus.OK, routing_contract())
            return
        if path == "/v1/contracts/application-policy":
            self._json(HTTPStatus.OK, application_policy_contract())
            return
        if path == "/v1/contracts/api":
            self._json(HTTPStatus.OK, api_contract())
            return
        if path == "/v1/models":
            self._json(
                HTTPStatus.OK,
                {"items": [model.as_record() for model in self.server.service.models()]},
            )
            return
        if path == "/v1/jobs":
            query = parse_qs(urlparse(self.path).query)
            try:
                limit = int(query.get("limit", ["50"])[0])
                offset = int(query.get("offset", ["0"])[0])
                status = query.get("status", [None])[0]
                capability = query.get("capability", [None])[0]
                jobs, total = self.server.service.jobs(
                    status=JobStatus(status) if status else None,
                    capability=Capability(capability) if capability else None,
                    limit=limit,
                    offset=offset,
                )
            except (TypeError, ValueError) as error:
                self._json(HTTPStatus.UNPROCESSABLE_ENTITY, error_payload(error, self._request_trace_id()))
                return
            self._json(HTTPStatus.OK, {"items": [job.as_record() for job in jobs], "total": total, "limit": limit, "offset": offset})
            return
        events_match = JOB_EVENTS_PATTERN.match(path)
        if events_match:
            job = self.server.service.job(events_match.group(1))
            if not job:
                self._json(HTTPStatus.NOT_FOUND, {"error": "job_not_found", "traceId": self._request_trace_id()})
                return
            query = parse_qs(urlparse(self.path).query)
            try:
                last_id = int(query.get("lastEventId", ["0"])[0])
            except ValueError:
                self._json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": "last_event_id_invalid", "traceId": self._request_trace_id()})
                return
            events = job.events[last_id:]
            lines = []
            for index, event in enumerate(events, start=last_id + 1):
                lines.extend([f"id: {index}", "event: job.progress", f"data: {json.dumps(event, ensure_ascii=False)}", ""])
            if job.status in {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED, JobStatus.DEAD_LETTER}:
                lines.extend([f"id: {len(job.events) + 1}", "event: job.completed", f"data: {json.dumps({'status': job.status.value}, ensure_ascii=False)}", ""])
            body = ("\n".join(lines) + "\n").encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Trace-Id", self._request_trace_id())
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        job_match = JOB_PATTERN.match(path)
        if job_match:
            job = self.server.service.job(job_match.group(1))
            if not job:
                self._json(HTTPStatus.NOT_FOUND, {"error": "job_not_found"})
                return
            self._json(HTTPStatus.OK, {"job": job.as_record()})
            return
        self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            if path == "/v1/jobs/claim":
                payload = self._body()
                job = self.server.service.claim_job(
                    str(payload.get("workerId", "")),
                    lease_seconds=payload.get("leaseSeconds", 60),
                )
                self._json(
                    HTTPStatus.OK,
                    {
                        "job": job.as_record() if job else None,
                        "leaseToken": job.lease_token if job else None,
                    },
                )
                return
            if path == "/v1/jobs/reclaim-expired":
                jobs = self.server.service.reclaim_expired_leases()
                self._json(
                    HTTPStatus.OK,
                    {"count": len(jobs), "items": [job.as_record() for job in jobs]},
                )
                return
            if path == "/v1/jobs/sweep-timeouts":
                jobs = self.server.service.sweep_timeouts()
                self._json(
                    HTTPStatus.OK,
                    {"count": len(jobs), "items": [job.as_record() for job in jobs]},
                )
                return
            cancel_match = JOB_CANCEL_PATTERN.match(path)
            if cancel_match:
                job = self.server.service.transition_job(
                    cancel_match.group(1), JobStatus.CANCELLED
                )
                self._json(HTTPStatus.ACCEPTED, {"job": job.as_record()})
                return
            requeue_match = JOB_REQUEUE_PATTERN.match(path)
            if requeue_match:
                job = self.server.service.requeue_job(requeue_match.group(1))
                self._json(HTTPStatus.ACCEPTED, {"job": job.as_record()})
                return
            lease_match = JOB_LEASE_PATTERN.match(path)
            if lease_match:
                payload = self._body()
                job = self.server.service.renew_job_lease(
                    lease_match.group(1),
                    str(payload.get("workerId", "")),
                    str(payload.get("leaseToken", "")),
                    lease_seconds=payload.get("leaseSeconds", 60),
                )
                self._json(HTTPStatus.OK, {"job": job.as_record()})
                return
            result_match = JOB_RESULT_PATTERN.match(path)
            if result_match:
                payload = self._body()
                if "result" not in payload:
                    raise ValueError("result is required")
                job, created = self.server.service.submit_result(
                    result_match.group(1),
                    payload["result"],
                    worker_id=str(payload.get("workerId", "")),
                    lease_token=str(payload.get("leaseToken", "")),
                    idempotency_key=payload.get("idempotencyKey"),
                    result_idempotency_key=payload.get("resultIdempotencyKey"),
                )
                self._json(
                    HTTPStatus.CREATED if created else HTTPStatus.OK,
                    {"job": job.as_record(), "created": created},
                )
                return
            fail_match = JOB_FAIL_PATTERN.match(path)
            if fail_match:
                payload = self._body()
                retryable = payload.get("retryable", True)
                if not isinstance(retryable, bool):
                    raise ValueError("retryable must be a boolean")
                job = self.server.service.fail_job(
                    fail_match.group(1),
                    str(payload.get("error", "")),
                    retryable=retryable,
                )
                self._json(HTTPStatus.ACCEPTED, {"job": job.as_record()})
                return
            upgrade_match = MODEL_UPGRADE_PATTERN.match(path)
            if upgrade_match:
                payload = self._body()
                rollout = payload.pop("rolloutPercent", 0)
                replacement = Model.from_record(payload)
                model = self.server.service.upgrade_model(
                    upgrade_match.group(1), replacement, rollout_percent=rollout
                )
                self._json(HTTPStatus.CREATED, {"model": model.as_record()})
                return
            lifecycle_match = MODEL_LIFECYCLE_PATTERN.match(path)
            if lifecycle_match:
                model_id, action = lifecycle_match.groups()
                model = (
                    self.server.service.promote_model(model_id)
                    if action == "promote"
                    else self.server.service.rollback_model(model_id)
                )
                self._json(HTTPStatus.OK, {"model": model.as_record()})
                return
            payload = self._body()
            if path in {"/v1/chat/completions", "/v1/completions"}:
                if path.endswith("chat/completions"):
                    messages = payload.get("messages")
                    if not isinstance(messages, list) or not messages:
                        raise ValueError("messages_required")
                    input_payload = {"messages": messages}
                else:
                    input_payload = {"prompt": payload.get("prompt", "")}
                job, explanation, created = self.server.service.dispatch(
                    {
                        "capability": "text",
                        "mode": payload.get("mode", "auto"),
                        "input": input_payload,
                        "idempotencyKey": payload.get("idempotencyKey"),
                    }
                )
                self._json(
                    HTTPStatus.ACCEPTED if created else HTTPStatus.OK,
                    {
                        "id": job.id,
                        "object": "chat.completion.job",
                        "created": created,
                        "model": job.model_id,
                        "status": job.status.value,
                        "choices": [],
                        "job": job.as_record(),
                        "routeExplanation": explanation,
                    },
                )
                return
            if path == "/v1/models":
                model = self.server.service.register_model(Model.from_record(payload))
                self._json(HTTPStatus.CREATED, {"model": model.as_record()})
                return
            if path == "/v1/router/dispatch":
                job, explanation, created = self.server.service.dispatch(payload)
                self._json(
                    HTTPStatus.ACCEPTED if created else HTTPStatus.OK,
                    {
                        "job": job.as_record(),
                        "routeExplanation": explanation,
                        "created": created,
                    },
                )
                return
            self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
        except (KeyError, ValueError, NoEligibleModel, json.JSONDecodeError) as error:
            self._json(HTTPStatus.UNPROCESSABLE_ENTITY, error_payload(error, self._request_trace_id()))

    def do_DELETE(self) -> None:
        path = urlparse(self.path).path
        try:
            model_match = MODEL_PATTERN.match(path)
            job_match = JOB_PATTERN.match(path)
            if model_match:
                self.server.service.delete_model(model_match.group(1))
            elif job_match:
                self.server.service.delete_job(job_match.group(1))
            else:
                self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                return
            self._json(HTTPStatus.OK, {"ok": True})
        except KeyError as error:
            payload = error_payload(error, self._request_trace_id())
            payload["code"] = str(error).strip("'")
            self._json(HTTPStatus.NOT_FOUND, payload)
        except ValueError as error:
            self._json(HTTPStatus.CONFLICT, error_payload(error, self._request_trace_id()))
