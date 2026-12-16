from __future__ import annotations

import http.client
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ai_task_hub.config import Settings
from ai_task_hub.database import JobDatabase, utc_now
from ai_task_hub.executor import OllamaExecutor
from ai_task_hub.http_api import create_server
from ai_task_hub.service import JobService, QueueFullError


TOKEN = "test-token-with-at-least-24-characters"


class FakeCcSwitchHandler(BaseHTTPRequestHandler):
    calls: list[dict[str, object]] = []
    response_statuses: list[int] = []
    response_payloads: list[dict[str, object]] = []

    def do_GET(self) -> None:
        if self.path == "/health":
            self._send(200, {"status": "ok"})
        elif self.path == "/v1/models":
            self._send(200, {"object": "list", "data": []})
        else:
            self._send(404, {"error": "not_found"})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self.__class__.calls.append(
            {
                "path": self.path,
                "authorization": self.headers.get("Authorization"),
                "body": json.loads(body),
            }
        )
        status = self.__class__.response_statuses.pop(0) if self.__class__.response_statuses else 200
        payload = (
            self.__class__.response_payloads.pop(0)
            if self.__class__.response_payloads
            else {"id": "response-test", "object": "response"}
        )
        self._send(status, payload)

    def _send(self, status: int, payload: dict[str, object]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *_args: object) -> None:
        pass


def settings_for(root: Path, cc_switch_url: str, *, maximum_queue_size: int = 20) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=0,
        database_path=root / "jobs.sqlite3",
        database_backend="sqlite",
        environment="development",
        workspace_root=root / "workspaces",
        artifact_root=root / "artifacts",
        input_root=root / "inputs",
        schema_root=Path(__file__).parents[1] / "schemas",
        api_token=TOKEN,
        cc_switch_base_url=cc_switch_url,
        cc_switch_internal_token="internal-test-token",
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="qwen3:4b",
        ollama_context_length=8192,
        ollama_max_document_chars=40_000,
        codex_binary="codex",
        codex_model="test-model",
        executor_mode="mock",
        default_timeout_seconds=60,
        maximum_timeout_seconds=120,
        maximum_queue_size=maximum_queue_size,
        maximum_request_bytes=64 * 1024,
        maximum_prompt_chars=10_000,
        maximum_input_file_bytes=1024,
        rate_limit_per_minute=500,
        cancellation_grace_seconds=1,
        worker_poll_milliseconds=25,
        mock_delay_milliseconds=25,
        agent_token="agent-token-with-at-least-32-characters",
        model_aliases={
            "news-fast": "test-model",
            "news-quality": "test-model",
            "agent-default": "test-model",
        },
        minimum_free_bytes=0,
    )


class DatabaseModeTest(unittest.TestCase):
    def test_production_rejects_sqlite_backend(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            settings = settings_for(Path(directory), "http://127.0.0.1:1")
        with self.assertRaisesRegex(ValueError, "must use the shared PostgreSQL"):
            replace(settings, environment="production").validate()

    def test_postgresql_requires_dsn(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            settings = settings_for(Path(directory), "http://127.0.0.1:1")
        with self.assertRaisesRegex(ValueError, "AI_HUB_DATABASE_URL is required"):
            replace(settings, database_backend="postgresql").validate()


class ApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        FakeCcSwitchHandler.calls = []
        FakeCcSwitchHandler.response_statuses = []
        FakeCcSwitchHandler.response_payloads = []
        self.upstream = ThreadingHTTPServer(("127.0.0.1", 0), FakeCcSwitchHandler)
        self.upstream_thread = threading.Thread(target=self.upstream.serve_forever, daemon=True)
        self.upstream_thread.start()
        self.settings = settings_for(
            self.root, f"http://127.0.0.1:{self.upstream.server_port}"
        )
        self.service = JobService(self.settings)
        self.server = create_server(self.settings, self.service)
        self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.service.start()
        self.server_thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.service.stop()
        self.upstream.shutdown()
        self.upstream.server_close()
        self.server_thread.join(timeout=2)
        self.upstream_thread.join(timeout=2)
        self.temporary_directory.cleanup()

    def request(
        self,
        method: str,
        path: str,
        payload: dict[str, object] | None = None,
        *,
        authenticated: bool = True,
        extra_headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], dict[str, object]]:
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=15
        )
        body = json.dumps(payload).encode() if payload is not None else None
        headers = dict(extra_headers or {})
        if authenticated:
            headers["Authorization"] = f"Bearer {TOKEN}"
        if body is not None:
            headers["Content-Type"] = "application/json"
            headers["Content-Length"] = str(len(body))
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        response_body = response.read()
        result = response.status, dict(response.getheaders()), json.loads(response_body)
        connection.close()
        return result

    def wait_for_terminal(self, job_id: str) -> dict[str, object]:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            status, _, body = self.request("GET", f"/v1/jobs/{job_id}")
            self.assertEqual(status, 200)
            job = body["job"]
            if job["status"] in {"succeeded", "failed", "cancelled", "timed_out"}:
                return job
            time.sleep(0.025)
        self.fail("job did not reach a terminal state")

    def test_health_and_readiness_do_not_require_authentication(self) -> None:
        status, _, body = self.request("GET", "/healthz", authenticated=False)
        self.assertEqual(status, 200)
        self.assertEqual(body, {"status": "ok"})
        status, _, body = self.request("GET", "/readyz", authenticated=False)
        self.assertEqual(status, 200)
        self.assertEqual(body["ccSwitch"], True)
        self.assertEqual(body["database"], True)
        self.assertEqual(body["worker"], True)

    def test_readiness_fails_when_worker_stops(self) -> None:
        self.service.stop()
        status, _, body = self.request("GET", "/readyz", authenticated=False)
        self.assertEqual(status, 503)
        self.assertEqual(body["worker"], False)

    def test_database_error_returns_service_unavailable(self) -> None:
        original_get_job = self.service.database.get_job

        def get_job(_job_id: str) -> dict[str, object] | None:
            raise sqlite3.OperationalError("database is locked")

        self.service.database.get_job = get_job
        try:
            status, _, body = self.request(
                "GET", "/v1/jobs/11111111-1111-4111-8111-111111111111"
            )
        finally:
            self.service.database.get_job = original_get_job
        self.assertEqual(status, 503)
        self.assertEqual(body["error"]["code"], "database_busy")

    def test_concurrent_cancellation_preserves_worker(self) -> None:
        job_ids: list[str] = []
        for index in range(10):
            job, _ = self.service.submit(
                {
                    "taskType": "project_report",
                    "prompt": f"[sleep] concurrent cancellation {index}",
                },
                request_id=f"concurrent-cancel-{index}",
                idempotency_key=None,
            )
            job_ids.append(job["id"])

        with ThreadPoolExecutor(max_workers=10) as executor:
            cancelled = list(executor.map(self.service.cancel, job_ids))

        self.assertTrue(all(job is not None for job in cancelled))
        self.assertTrue(self.service.worker_healthy())
        for job_id in job_ids:
            self.assertIn(
                self.wait_for_terminal(job_id)["status"], {"cancelled", "succeeded"}
            )

    def test_protected_route_rejects_missing_token(self) -> None:
        status, headers, body = self.request("GET", "/v1/status", authenticated=False)
        self.assertEqual(status, 401)
        self.assertEqual(body["error"]["code"], "unauthorized")
        self.assertIn("X-AI-Hub-Request-ID", headers)

    def test_application_registration_and_owned_session(self) -> None:
        status, _, body = self.request(
            "POST",
            "/v1/apps",
            {"name": "Smoke Client", "purpose": "Contract test", "clientId": "smoke-client"},
        )
        self.assertEqual(status, 201)
        self.assertTrue(body["apiKey"].startswith("aih_"))
        app_key = body["apiKey"]
        status, _, body = self.request(
            "POST",
            "/v1/sessions",
            {"name": "Smoke conversation", "provider": "codex", "model": "news-fast"},
            authenticated=False,
            extra_headers={"X-AI-App-Key": app_key},
        )
        self.assertEqual(status, 201)
        session_id = body["session"]["id"]
        self.assertEqual(body["session"]["name"], "Smoke conversation")
        status, _, models = self.request(
            "GET",
            "/v1/models",
            authenticated=False,
            extra_headers={"X-AI-App-Key": app_key},
        )
        self.assertEqual(status, 200)
        self.assertEqual({item["id"] for item in models["data"]}, {"news-fast", "news-quality", "agent-default"})
        FakeCcSwitchHandler.response_payloads = [{
            "id": "chat-response",
            "choices": [{"message": {"role": "assistant", "content": "hello from hub"}}],
        }]
        status, _, body = self.request(
            "POST",
            f"/v1/sessions/{session_id}/messages",
            {"content": "hello"},
            authenticated=False,
            extra_headers={"X-AI-App-Key": app_key},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["message"]["content"], "hello from hub")
        status, _, body = self.request(
            "GET",
            f"/v1/sessions/{session_id}",
            authenticated=False,
            extra_headers={"X-AI-App-Key": app_key},
        )
        self.assertEqual(status, 200)
        self.assertEqual([item["role"] for item in body["messages"]], ["user", "assistant"])
        status, _, _ = self.request(
            "GET",
            f"/v1/sessions/{session_id}",
            authenticated=False,
            extra_headers={"X-AI-App-Key": "aih_invalid"},
        )
        self.assertEqual(status, 401)

        status, _, restricted = self.request(
            "POST",
            "/v1/apps",
            {"name": "Restricted Client", "purpose": "Allowlist test", "clientId": "restricted-client", "allowedModels": ["agent-default"]},
        )
        self.assertEqual(status, 201)
        status, _, _ = self.request(
            "POST",
            "/v1/sessions",
            {"name": "Rejected model", "model": "news-fast"},
            authenticated=False,
            extra_headers={"X-AI-App-Key": restricted["apiKey"]},
        )
        self.assertEqual(status, 422)

        status, _, second = self.request(
            "POST",
            "/v1/apps",
            {"name": "Second Client", "purpose": "Ownership test", "clientId": "second-client"},
        )
        self.assertEqual(status, 201)
        status, _, _ = self.request(
            "GET",
            f"/v1/sessions/{session_id}",
            authenticated=False,
            extra_headers={"X-AI-App-Key": second["apiKey"]},
        )
        self.assertEqual(status, 404)

        application_id = body.get("application", {}).get("id") if isinstance(body, dict) else None
        # Registration response from the second app is retained above only for
        # ownership checks; exercise lifecycle on the first app directly.
        first_status, _, first_registration = self.request(
            "POST", "/v1/apps", {"name": "Lifecycle Client", "purpose": "Rotate and revoke", "clientId": "lifecycle-client"}
        )
        self.assertEqual(first_status, 201)
        lifecycle_id = first_registration["application"]["id"]
        old_key = first_registration["apiKey"]
        status, _, rotated = self.request("POST", f"/v1/apps/{lifecycle_id}/rotate", None, extra_headers={})
        self.assertEqual(status, 200)
        self.assertTrue(rotated["apiKey"].startswith("aih_"))
        status, _, _ = self.request("GET", "/v1/sessions", authenticated=False, extra_headers={"X-AI-App-Key": old_key})
        self.assertEqual(status, 401)
        status, _, revoked = self.request("POST", f"/v1/apps/{lifecycle_id}/revoke", None)
        self.assertEqual(status, 200)
        status, _, _ = self.request("GET", "/v1/sessions", authenticated=False, extra_headers={"X-AI-App-Key": rotated["apiKey"]})
        self.assertEqual(status, 401)

    def test_job_lifecycle_and_structured_result(self) -> None:
        status, _, body = self.request(
            "POST",
            "/v1/jobs",
            {"taskType": "news_research", "prompt": "Summarize the test event."},
        )
        self.assertEqual(status, 202)
        job_id = body["job"]["id"]
        terminal = self.wait_for_terminal(job_id)
        self.assertEqual(terminal["status"], "succeeded")

        status, _, result_body = self.request("GET", f"/v1/jobs/{job_id}/result")
        self.assertEqual(status, 200)
        self.assertEqual(result_body["job"]["result"]["taskType"], "news_research")
        self.assertEqual(
            [event["type"] for event in result_body["events"]],
            ["job.queued", "job.started", "job.succeeded"],
        )

    def test_news_digest_can_be_routed_to_local_model(self) -> None:
        status, _, body = self.request(
            "POST",
            "/v1/jobs",
            {
                "taskType": "news_digest",
                "prompt": "Summarize and classify the supplied article.",
                "engine": "local",
            },
        )
        self.assertEqual(status, 202)
        self.assertEqual(body["job"]["model"], "qwen3:4b")
        job_id = body["job"]["id"]
        self.assertEqual(self.wait_for_terminal(job_id)["status"], "succeeded")
        status, _, result_body = self.request("GET", f"/v1/jobs/{job_id}/result")
        self.assertEqual(status, 200)
        self.assertEqual(result_body["job"]["result"]["taskType"], "news_digest")

    def test_news_translation_can_be_routed_to_local_model(self) -> None:
        status, _, body = self.request(
            "POST",
            "/v1/jobs",
            {
                "taskType": "news_translation",
                "prompt": "Translate the supplied news text into Simplified Chinese.",
                "engine": "local",
            },
        )
        self.assertEqual(status, 202)
        self.assertEqual(body["job"]["model"], "qwen3:4b")
        self.assertEqual(self.wait_for_terminal(body["job"]["id"])["status"], "succeeded")

    def test_terminal_status_waits_for_artifact_indexing(self) -> None:
        indexing_started = threading.Event()
        release_indexing = threading.Event()
        original_indexer = self.service._index_artifacts

        def delayed_indexer(job_id: str) -> None:
            indexing_started.set()
            release_indexing.wait(timeout=2)
            original_indexer(job_id)

        self.service._index_artifacts = delayed_indexer
        try:
            status, _, body = self.request(
                "POST",
                "/v1/jobs",
                {"taskType": "project_report", "prompt": "Create a report."},
            )
            self.assertEqual(status, 202)
            job_id = body["job"]["id"]
            self.assertTrue(indexing_started.wait(timeout=2))
            status, _, current = self.request("GET", f"/v1/jobs/{job_id}")
            self.assertEqual(status, 200)
            self.assertEqual(current["job"]["status"], "running")
        finally:
            release_indexing.set()
        self.assertEqual(self.wait_for_terminal(job_id)["status"], "succeeded")

    def test_idempotency_key_returns_existing_job(self) -> None:
        payload = {"taskType": "project_report", "prompt": "Report status."}
        headers = {"Idempotency-Key": "same-request"}
        first_status, _, first = self.request("POST", "/v1/jobs", payload, extra_headers=headers)
        second_status, _, second = self.request("POST", "/v1/jobs", payload, extra_headers=headers)
        self.assertEqual(first_status, 202)
        self.assertEqual(second_status, 200)
        self.assertEqual(first["job"]["id"], second["job"]["id"])
        self.assertFalse(second["created"])

    def test_invalid_engine_is_rejected(self) -> None:
        status, _, body = self.request(
            "POST",
            "/v1/jobs",
            {
                "taskType": "project_report",
                "prompt": "Report status.",
                "engine": "host-shell",
            },
        )
        self.assertEqual(status, 422)
        self.assertEqual(body["error"]["code"], "invalid_engine")

    def test_running_job_can_be_cancelled(self) -> None:
        _, _, body = self.request(
            "POST",
            "/v1/jobs",
            {"taskType": "document_summary", "prompt": "[sleep] wait"},
        )
        job_id = body["job"]["id"]
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            _, _, current = self.request("GET", f"/v1/jobs/{job_id}")
            if current["job"]["status"] == "running":
                break
            time.sleep(0.025)
        status, _, _ = self.request("POST", f"/v1/jobs/{job_id}/cancel", {})
        self.assertEqual(status, 202)
        terminal = self.wait_for_terminal(job_id)
        self.assertEqual(terminal["status"], "cancelled")

    def test_operational_metrics_count_boolean_cache_hits(self) -> None:
        self.service.database.record_direct_usage(
            {
                "request_id": "metrics-cache-hit",
                "client_id": "test-client",
                "model_alias": "news-fast",
                "resolved_model": "test-model",
                "status_code": 200,
                "input_tokens": 3,
                "output_tokens": 5,
                "total_tokens": 8,
                "duration_ms": 12,
                "cache_hit": True,
                "created_at": utc_now(),
            }
        )

        metrics = self.service.database.operational_metrics()

        self.assertEqual(metrics["direct"]["cache_hits"], 1)

    def test_path_traversal_input_is_rejected(self) -> None:
        status, _, body = self.request(
            "POST",
            "/v1/jobs",
            {
                "taskType": "document_summary",
                "prompt": "Summarize.",
                "inputFiles": ["../secret.txt"],
            },
        )
        self.assertEqual(status, 422)
        self.assertEqual(body["error"]["code"], "invalid_input_file")

    def test_oversized_input_file_is_rejected(self) -> None:
        input_directory = self.root / "inputs"
        input_directory.mkdir(exist_ok=True)
        (input_directory / "large.txt").write_bytes(b"x" * 1025)
        status, _, body = self.request(
            "POST",
            "/v1/jobs",
            {
                "taskType": "document_summary",
                "prompt": "Summarize.",
                "inputFiles": ["large.txt"],
            },
        )
        self.assertEqual(status, 422)
        self.assertEqual(body["error"]["code"], "input_file_too_large")

    def test_direct_response_proxy_replaces_client_authorization(self) -> None:
        status, _, body = self.request(
            "POST",
            "/v1/responses",
            {"model": "news-fast", "input": "hello"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["id"], "response-test")
        self.assertEqual(FakeCcSwitchHandler.calls[0]["path"], "/v1/responses")
        self.assertEqual(
            FakeCcSwitchHandler.calls[0]["authorization"],
            "Bearer internal-test-token",
        )
        self.assertEqual(FakeCcSwitchHandler.calls[0]["body"]["model"], "test-model")

    def test_direct_response_retries_temporary_failure(self) -> None:
        FakeCcSwitchHandler.response_statuses = [503, 200]
        status, _, body = self.request(
            "POST", "/v1/responses", {"model": "news-fast", "input": "hello"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["id"], "response-test")
        self.assertEqual(len(FakeCcSwitchHandler.calls), 2)

    def test_direct_response_cache_prevents_duplicate_call(self) -> None:
        headers = {"X-AI-Hub-Cache": "true"}
        payload = {"model": "news-fast", "input": "cache me"}
        first_status, first_headers, _ = self.request(
            "POST", "/v1/responses", payload, extra_headers=headers
        )
        second_status, second_headers, _ = self.request(
            "POST", "/v1/responses", payload, extra_headers=headers
        )
        self.assertEqual(first_status, 200)
        self.assertEqual(second_status, 200)
        self.assertEqual(first_headers["X-AI-Hub-Cache"], "MISS")
        self.assertEqual(second_headers["X-AI-Hub-Cache"], "HIT")
        self.assertEqual(len(FakeCcSwitchHandler.calls), 1)

    def test_simple_task_validates_and_caches_structured_result(self) -> None:
        FakeCcSwitchHandler.response_payloads = [
            {
                "id": "response-structured",
                "output_text": json.dumps(
                    {"summary": "A test event.", "tags": ["test"], "language": "en"}
                ),
                "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
            }
        ]
        payload = {"taskType": "news_summary", "content": "A test event."}
        first_status, _, first = self.request("POST", "/v1/simple-tasks", payload)
        second_status, _, second = self.request("POST", "/v1/simple-tasks", payload)
        self.assertEqual(first_status, 200)
        self.assertEqual(second_status, 200)
        self.assertEqual(first["result"]["summary"], "A test event.")
        self.assertEqual(
            first["usage"],
            {"inputTokens": 10, "outputTokens": 5, "totalTokens": 15},
        )
        self.assertGreaterEqual(first["durationMs"], 0)
        self.assertFalse(first["cached"])
        self.assertTrue(second["cached"])
        self.assertEqual(
            second["usage"],
            {"inputTokens": 0, "outputTokens": 0, "totalTokens": 0},
        )
        self.assertEqual(len(FakeCcSwitchHandler.calls), 1)

    def test_agent_task_requires_separate_capability_token(self) -> None:
        payload = {"taskType": "agent_task", "prompt": "Create a report."}
        status, _, body = self.request("POST", "/v1/jobs", payload)
        self.assertEqual(status, 403)
        self.assertEqual(body["error"]["code"], "agent_capability_required")

        status, _, body = self.request(
            "POST",
            "/v1/jobs",
            payload,
            extra_headers={"X-Agent-Token": "agent-token-with-at-least-32-characters"},
        )
        self.assertEqual(status, 202)
        terminal = self.wait_for_terminal(body["job"]["id"])
        self.assertEqual(terminal["status"], "succeeded")
        self.assertEqual(terminal["capability"], "agent")

    def test_artifact_metadata_and_download_are_authenticated(self) -> None:
        _, _, body = self.request(
            "POST",
            "/v1/jobs",
            {"taskType": "project_report", "prompt": "Create a report."},
        )
        job_id = body["job"]["id"]
        self.wait_for_terminal(job_id)
        artifact_dir = self.root / "artifacts" / job_id / "attempt-1"
        artifact_dir.mkdir(parents=True)
        artifact_path = artifact_dir / "report.txt"
        artifact_path.write_text("artifact body", encoding="utf-8")
        self.service._index_artifacts(job_id)

        status, _, listing = self.request("GET", f"/v1/jobs/{job_id}/artifacts")
        self.assertEqual(status, 200)
        artifact_id = listing["artifacts"][0]["id"]
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=15
        )
        connection.request(
            "GET",
            f"/v1/jobs/{job_id}/artifacts/{artifact_id}",
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.read(), b"artifact body")
        connection.close()


class DatabaseRecoveryTest(unittest.TestCase):
    def test_running_job_returns_to_queue_after_restart(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = JobDatabase(Path(directory) / "jobs.sqlite3")
            database.initialize()
            created_at = utc_now()
            database.create_job(
                {
                    "id": "11111111-1111-4111-8111-111111111111",
                    "request_id": "request-test",
                    "idempotency_key": None,
                    "task_type": "project_report",
                    "prompt": "test",
                    "input_files": [],
                    "metadata": {},
                    "priority": 0,
                    "timeout_seconds": 60,
                    "model": "test-model",
                    "created_at": created_at,
                }
            )
            claimed = database.claim_next()
            self.assertEqual(claimed["status"], "running")
            self.assertEqual(database.recover_inflight(), 1)
            recovered = database.get_job(claimed["id"])
            self.assertEqual(recovered["status"], "queued")
            self.assertEqual(
                [event["type"] for event in database.events(claimed["id"])],
                ["job.queued", "job.started", "job.recovered"],
            )


class WorkerResilienceTest(unittest.TestCase):
    def test_worker_retries_after_transient_database_lock(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            settings = settings_for(Path(temporary_directory), "http://127.0.0.1:9")
            service = JobService(settings)
            original_claim_next = service.database.claim_next
            lock_raised = threading.Event()

            def claim_next() -> dict[str, object] | None:
                if not lock_raised.is_set():
                    lock_raised.set()
                    raise sqlite3.OperationalError("database is locked")
                return original_claim_next()

            service.database.claim_next = claim_next
            job, _ = service.submit(
                {"taskType": "project_report", "prompt": "Verify lock recovery."},
                request_id="lock-recovery-test",
                idempotency_key=None,
            )
            service.start()
            try:
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    current = service.get(job["id"])
                    if current and current["status"] == "succeeded":
                        break
                    time.sleep(0.025)
                else:
                    self.fail("worker did not recover from a transient database lock")
                self.assertTrue(service.worker_healthy())
            finally:
                service.stop()


class QueueCapacityTest(unittest.TestCase):
    def test_concurrent_submission_never_exceeds_capacity(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            settings = settings_for(
                Path(temporary_directory),
                "http://127.0.0.1:9",
                maximum_queue_size=3,
            )
            service = JobService(settings)

            def submit(index: int) -> bool:
                try:
                    service.submit(
                        {
                            "taskType": "project_report",
                            "prompt": f"Capacity test {index}",
                        },
                        request_id=f"capacity-{index}",
                        idempotency_key=None,
                    )
                    return True
                except QueueFullError:
                    return False

            with ThreadPoolExecutor(max_workers=10) as executor:
                accepted = list(executor.map(submit, range(10)))

            self.assertEqual(sum(accepted), 3)
            self.assertEqual(service.database.active_count(), 3)


class OpenApiContractTest(unittest.TestCase):
    def test_public_api_routes_are_documented(self) -> None:
        specification = json.loads(
            (Path(__file__).parents[1] / "openapi.json").read_text(encoding="utf-8")
        )
        expected = {
            "/healthz": {"get"},
            "/readyz": {"get"},
            "/v1/status": {"get"},
            "/v1/metrics": {"get"},
            "/v1/apps": {"get", "post"},
            "/v1/apps/{applicationId}/revoke": {"post"},
            "/v1/apps/{applicationId}/rotate": {"post"},
            "/v1/sessions": {"get", "post"},
            "/v1/sessions/{sessionId}": {"get"},
            "/v1/sessions/{sessionId}/messages": {"post"},
            "/v1/models": {"get"},
            "/v1/responses": {"post"},
            "/v1/chat/completions": {"post"},
            "/v1/simple-tasks": {"post"},
            "/v1/jobs": {"post"},
            "/v1/jobs/{jobId}": {"get"},
            "/v1/jobs/{jobId}/result": {"get"},
            "/v1/jobs/{jobId}/cancel": {"post"},
            "/v1/jobs/{jobId}/artifacts": {"get"},
            "/v1/jobs/{jobId}/artifacts/{artifactId}": {"get"},
            "/v1/maintenance/cleanup": {"post"},
            "/v1/apps": {"get", "post"},
            "/v1/apps/{applicationId}/rotate": {"post"},
            "/v1/apps/{applicationId}/revoke": {"post"},
            "/v1/sessions": {"get", "post"},
            "/v1/sessions/{sessionId}": {"get"},
            "/v1/sessions/{sessionId}/messages": {"post"},
        }
        documented = specification["paths"]
        self.assertEqual(set(documented), set(expected))
        for path, methods in expected.items():
            self.assertTrue(methods.issubset(documented[path]), path)
        self.assertEqual(
            set(specification["components"]["securitySchemes"]),
            {"bearerAuth", "apiKeyAuth", "aiAppKey"},
        )


class OllamaSafetyTest(unittest.TestCase):
    def test_news_digest_uses_smaller_inference_limits(self) -> None:
        settings = object.__new__(Settings)
        object.__setattr__(settings, "ollama_context_length", 8192)
        executor = OllamaExecutor(settings)
        self.assertEqual(executor._inference_limits("news_digest"), (3072, 256))
        self.assertEqual(executor._inference_limits("news_translation"), (8192, 4096))
        self.assertEqual(executor._inference_limits("document_summary"), (8192, 2048))

    def test_sources_not_present_in_input_are_removed(self) -> None:
        result = {
            "sources": [
                {"title": "invented", "url": "https://example.com/fake", "note": ""},
                {"title": "provided", "url": "https://docs.example.test/a", "note": ""},
            ]
        }
        OllamaExecutor._sanitize_sources(
            result, "Use https://docs.example.test/a", "no other sources"
        )
        self.assertEqual(
            result["sources"],
            [{"title": "provided", "url": "https://docs.example.test/a", "note": ""}],
        )


if __name__ == "__main__":
    unittest.main()
