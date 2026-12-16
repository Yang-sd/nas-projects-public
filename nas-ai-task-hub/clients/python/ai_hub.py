from __future__ import annotations

import json
import ipaddress
import http.client
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener


TERMINAL_STATUSES = {"succeeded", "failed", "cancelled", "timed_out"}


@dataclass(frozen=True)
class ApiError(RuntimeError):
    status: int
    code: str
    message: str
    request_id: str | None = None

    def __str__(self) -> str:
        return f"{self.code}: {self.message} (HTTP {self.status})"


class AiHubClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        client_id: str,
        agent_token: str | None = None,
        timeout: float = 30,
        retries: int = 2,
    ):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.client_id = client_id
        self.agent_token = agent_token
        self.timeout = timeout
        self.retries = retries
        self.opener = (
            build_opener(ProxyHandler({}))
            if self._uses_internal_endpoint(base_url)
            else build_opener()
        )

    @classmethod
    def from_token_files(
        cls,
        base_url: str,
        token_file: str | Path,
        *,
        client_id: str,
        agent_token_file: str | Path | None = None,
        timeout: float = 30,
    ) -> "AiHubClient":
        token = Path(token_file).read_text(encoding="utf-8").strip()
        agent_token = (
            Path(agent_token_file).read_text(encoding="utf-8").strip()
            if agent_token_file
            else None
        )
        return cls(
            base_url,
            token,
            client_id=client_id,
            agent_token=agent_token,
            timeout=timeout,
        )

    def status(self) -> dict[str, Any]:
        return self._json("GET", "/v1/status")

    def simple_task(
        self, task_type: str, content: str, *, model: str = "news-fast"
    ) -> dict[str, Any]:
        return self._json(
            "POST",
            "/v1/simple-tasks",
            {"taskType": task_type, "content": content, "model": model},
        )

    def submit_job(
        self,
        task_type: str,
        prompt: str,
        *,
        input_files: list[str] | None = None,
        timeout_seconds: int = 900,
        priority: int = 0,
        metadata: dict[str, Any] | None = None,
        engine: str = "default",
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        headers: dict[str, str] = {}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        if task_type == "agent_task":
            if not self.agent_token:
                raise ValueError("agent_token is required for agent_task")
            headers["X-Agent-Token"] = self.agent_token
        return self._json(
            "POST",
            "/v1/jobs",
            {
                "taskType": task_type,
                "prompt": prompt,
                "inputFiles": input_files or [],
                "timeoutSeconds": timeout_seconds,
                "priority": priority,
                "metadata": metadata or {},
                "engine": engine,
            },
            headers,
        )

    def wait_for_job(
        self, job_id: str, *, timeout: float = 900, poll_interval: float = 2
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                job = self._json("GET", f"/v1/jobs/{job_id}")["job"]
            except ApiError as error:
                if error.status not in {429, 500, 502, 503, 504}:
                    raise
                time.sleep(poll_interval)
                continue
            except (OSError, http.client.HTTPException):
                time.sleep(poll_interval)
                continue
            if job["status"] in TERMINAL_STATUSES:
                return self._json("GET", f"/v1/jobs/{job_id}/result")
            time.sleep(poll_interval)
        raise TimeoutError(f"job {job_id} did not finish within {timeout} seconds")

    def job(self, job_id: str) -> dict[str, Any]:
        return self._json("GET", f"/v1/jobs/{job_id}")["job"]

    def job_result(self, job_id: str) -> dict[str, Any]:
        return self._json("GET", f"/v1/jobs/{job_id}/result")

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        return self._json("POST", f"/v1/jobs/{job_id}/cancel", {})

    def artifacts(self, job_id: str) -> list[dict[str, Any]]:
        return self._json("GET", f"/v1/jobs/{job_id}/artifacts")["artifacts"]

    def download_artifact(self, job_id: str, artifact_id: str) -> bytes:
        return self._request("GET", f"/v1/jobs/{job_id}/artifacts/{artifact_id}")[0]

    def _json(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        body, _ = self._request(method, path, payload, extra_headers)
        try:
            result = json.loads(body)
        except json.JSONDecodeError as error:
            raise ApiError(502, "invalid_json", "Server returned invalid JSON") from error
        if not isinstance(result, dict):
            raise ApiError(502, "invalid_json", "Server response must be an object")
        return result

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> tuple[bytes, dict[str, str]]:
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request_id = str(uuid.uuid4())
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
            "X-Client-ID": self.client_id,
            "X-Request-ID": request_id,
            **(extra_headers or {}),
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
        for attempt in range(self.retries + 1):
            request = Request(
                f"{self.base_url}{path}", data=body, headers=headers, method=method
            )
            try:
                with self.opener.open(request, timeout=self.timeout) as response:
                    return response.read(), dict(response.headers.items())
            except HTTPError as error:
                raw = error.read()
                if error.code in {429, 500, 502, 503, 504} and attempt < self.retries:
                    time.sleep(min(2, 0.25 * (2**attempt)))
                    continue
                try:
                    details = json.loads(raw).get("error", {})
                except json.JSONDecodeError:
                    details = {}
                raise ApiError(
                    error.code,
                    str(details.get("code", "http_error")),
                    str(details.get("message", error.reason)),
                    details.get("requestId"),
                ) from error
            except URLError as error:
                if attempt < self.retries:
                    time.sleep(min(2, 0.25 * (2**attempt)))
                    continue
                raise ApiError(503, "network_error", str(error.reason)) from error
        raise AssertionError("unreachable")

    @staticmethod
    def _uses_internal_endpoint(base_url: str) -> bool:
        hostname = urlsplit(base_url).hostname
        if not hostname:
            return False
        normalized = hostname.rstrip(".").lower()
        if normalized in {"localhost", "::1"} or normalized.endswith((".local", ".lan")):
            return True
        try:
            return not ipaddress.ip_address(normalized).is_global
        except ValueError:
            return "." not in normalized
