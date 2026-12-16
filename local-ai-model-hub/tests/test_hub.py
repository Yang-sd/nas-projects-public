import json
import sys
import threading
import tempfile
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path


sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from local_ai_model_hub import (  # noqa: E402
    Capability,
    DispatchMode,
    HubService,
    JobStatus,
    Model,
    NoEligibleModel,
)
from local_ai_model_hub.http_api import HubHttpServer  # noqa: E402


def model(
    model_id: str,
    *,
    local: bool,
    reviewed: bool,
    quality: int,
    speed: int,
    cost: int = 0,
    device: str = "any",
):
    return Model(
        id=model_id,
        provider="test",
        version="1",
        capabilities=(Capability.TEXT,),
        local=local,
        license_reviewed=reviewed,
        quality_score=quality,
        latency_score=speed,
        cost_score=cost,
        device=device,
    )


class HubServiceTest(unittest.TestCase):
    def test_privacy_mode_excludes_cloud_and_unreviewed_models(self):
        service = HubService()
        service.register_model(model("cloud", local=False, reviewed=True, quality=10, speed=10))
        service.register_model(model("local", local=True, reviewed=True, quality=5, speed=5))
        service.register_model(model("unknown", local=True, reviewed=False, quality=100, speed=100))
        selected, explanation = service.select_model(Capability.TEXT, DispatchMode.PRIVACY)
        self.assertEqual(selected.id, "local")
        self.assertIn("location:local", explanation)

    def test_core_routing_modes_select_eligible_models(self):
        service = HubService()
        service.register_model(model("quality", local=True, reviewed=True, quality=10, speed=2))
        service.register_model(model("speed", local=True, reviewed=True, quality=2, speed=10))
        service.register_model(model("cloud", local=False, reviewed=True, quality=20, speed=20))
        self.assertEqual(service.select_model(Capability.TEXT, DispatchMode.QUALITY)[0].id, "cloud")
        self.assertEqual(service.select_model(Capability.TEXT, DispatchMode.SPEED)[0].id, "cloud")
        self.assertEqual(service.select_model(Capability.TEXT, DispatchMode.PRIVACY)[0].id, "quality")
        self.assertIn(service.select_model(Capability.TEXT, DispatchMode.AUTO)[0].id, {"quality", "cloud"})

    def test_dispatch_creates_a_job_with_guarded_transitions(self):
        service = HubService()
        service.register_model(model("local", local=True, reviewed=True, quality=5, speed=5))
        job, _, created = service.dispatch(
            {"capability": "text", "input": {"prompt": "hello"}}
        )
        self.assertTrue(created)
        self.assertEqual(job.status, JobStatus.QUEUED)
        service.transition_job(job.id, JobStatus.LOADING)
        service.transition_job(job.id, JobStatus.RUNNING)
        with self.assertRaisesRegex(ValueError, "Invalid job transition"):
            service.transition_job(job.id, JobStatus.COMPLETED)

    def test_route_fails_closed_when_license_is_not_reviewed(self):
        service = HubService()
        service.register_model(model("unknown", local=True, reviewed=False, quality=5, speed=5))
        with self.assertRaises(NoEligibleModel):
            service.select_model(Capability.TEXT, DispatchMode.AUTO)

    def test_repository_survives_restart_and_enforces_deletion_order(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "hub.json"
            service = HubService(path)
            service.register_model(
                model("local", local=True, reviewed=True, quality=5, speed=5)
            )
            job, _, _ = service.dispatch({"capability": "text", "input": {}})
            with self.assertRaisesRegex(ValueError, "model_in_use"):
                service.delete_model("local")
            restored = HubService(path)
            self.assertIsNotNone(restored.job(job.id))
            restored.transition_job(job.id, JobStatus.LOADING)
            restored.transition_job(job.id, JobStatus.RUNNING)
            restored.transition_job(job.id, JobStatus.SAVING)
            restored.transition_job(job.id, JobStatus.COMPLETED)
            restored.delete_job(job.id)
            restored.delete_model("local")
            final = HubService(path)
            self.assertEqual(final.models(), [])
            self.assertIsNone(final.job(job.id))
            self.assertTrue(path.with_suffix(".json.bak").is_file())

    def test_idempotency_key_reuses_only_the_same_request(self):
        service = HubService()
        service.register_model(
            model("local", local=True, reviewed=True, quality=5, speed=5)
        )
        payload = {
            "capability": "text",
            "mode": "privacy",
            "input": {"prompt": "same"},
            "idempotencyKey": "client-request-1",
        }
        first, _, first_created = service.dispatch(payload)
        second, explanation, second_created = service.dispatch(payload)
        self.assertEqual(first.id, second.id)
        self.assertTrue(first_created)
        self.assertFalse(second_created)
        self.assertEqual(explanation, ["idempotency:reused"])
        with self.assertRaisesRegex(ValueError, "idempotency_conflict"):
            service.dispatch({**payload, "input": {"prompt": "changed"}})

    def test_explicit_model_selection_respects_license_privacy_and_device_gates(self):
        service = HubService()
        service.register_model(model("local", local=True, reviewed=True, quality=5, speed=5))
        service.register_model(model("unknown", local=True, reviewed=False, quality=10, speed=10))
        job, explanation, _ = service.dispatch(
            {"capability": "text", "modelId": "local", "input": {}}
        )
        self.assertEqual(job.model_id, "local")
        self.assertIn("model:explicit:local", explanation)
        with self.assertRaisesRegex(ValueError, "model_license_not_reviewed"):
            service.dispatch({"capability": "text", "modelId": "unknown", "input": {}})
        service.register_model(Model(
            id="cloud", provider="test", version="1", capabilities=(Capability.TEXT,),
            local=False, license_reviewed=True,
        ))
        with self.assertRaisesRegex(ValueError, "privacy_requires_local_model"):
            service.dispatch({"capability": "text", "mode": "privacy", "modelId": "cloud", "input": {}})

    def test_queued_job_can_be_cancelled(self):
        service = HubService()
        service.register_model(model("local", local=True, reviewed=True, quality=5, speed=5))
        job, _, _ = service.dispatch({"capability": "text", "input": {}})
        self.assertEqual(service.transition_job(job.id, JobStatus.CANCELLED).status, JobStatus.CANCELLED)

    def test_retry_exhaustion_dead_letters_and_admin_requeue_persists(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "hub.json"
            service = HubService(path)
            service.register_model(
                model("local", local=True, reviewed=True, quality=5, speed=5)
            )
            job, _, _ = service.dispatch(
                {
                    "capability": "text",
                    "input": {},
                    "maxAttempts": 2,
                    "timeoutSeconds": 30,
                }
            )
            service.transition_job(job.id, JobStatus.LOADING)
            retried = service.fail_job(job.id, "worker unavailable", retryable=True)
            self.assertEqual((retried.status, retried.attempt), (JobStatus.QUEUED, 2))
            service.transition_job(job.id, JobStatus.LOADING)
            exhausted = service.fail_job(job.id, "worker unavailable", retryable=True)
            self.assertEqual(exhausted.status, JobStatus.DEAD_LETTER)
            self.assertIsNotNone(exhausted.dead_lettered_at)

            restored = HubService(path)
            self.assertEqual(restored.job(job.id).status, JobStatus.DEAD_LETTER)
            requeued = restored.requeue_job(job.id)
            self.assertEqual((requeued.status, requeued.attempt), (JobStatus.QUEUED, 1))
            self.assertIsNone(requeued.last_error)
            self.assertEqual(requeued.events[-1]["reason"], "admin_requeue")

    def test_timeout_uses_retry_policy_and_ignores_queued_jobs(self):
        service = HubService()
        service.register_model(model("local", local=True, reviewed=True, quality=5, speed=5))
        active, _, _ = service.dispatch(
            {
                "capability": "text",
                "input": {},
                "maxAttempts": 1,
                "timeoutSeconds": 5,
            }
        )
        queued, _, _ = service.dispatch(
            {"capability": "text", "input": {"queued": True}, "timeoutSeconds": 1}
        )
        service.transition_job(active.id, JobStatus.LOADING)
        started = datetime.fromisoformat(active.started_at.replace("Z", "+00:00"))
        timed_out = service.sweep_timeouts(started + timedelta(seconds=5))
        self.assertEqual([job.id for job in timed_out], [active.id])
        self.assertEqual(active.status, JobStatus.DEAD_LETTER)
        self.assertEqual(active.last_error, "timeout")
        self.assertEqual(queued.status, JobStatus.QUEUED)

    def test_cost_mode_and_required_device_affect_routing(self):
        service = HubService()
        service.register_model(
            model("gpu-quality", local=True, reviewed=True, quality=10, speed=8, cost=2, device="cuda")
        )
        service.register_model(
            model("metal-cheap", local=True, reviewed=True, quality=7, speed=6, cost=10, device="metal")
        )
        selected, explanation = service.select_model(
            Capability.TEXT, DispatchMode.COST, required_device="metal"
        )
        self.assertEqual(selected.id, "metal-cheap")
        self.assertIn("device:metal", explanation)

    def test_model_upgrade_canary_promote_and_rollback(self):
        service = HubService()
        service.register_model(model("text-v1", local=True, reviewed=True, quality=5, speed=5))
        replacement = model("text-v2", local=True, reviewed=True, quality=9, speed=8)
        canary = service.upgrade_model("text-v1", replacement, rollout_percent=10)
        self.assertEqual((canary.lifecycle, canary.rollout_percent, canary.rollback_of), ("canary", 10, "text-v1"))
        self.assertEqual(service.models()[0].id, "text-v1")
        promoted = service.promote_model("text-v2")
        self.assertEqual((promoted.lifecycle, promoted.rollout_percent), ("active", 100))
        self.assertEqual(service.models()[0].enabled, False)
        restored = service.rollback_model("text-v2")
        self.assertEqual(restored.id, "text-v1")
        self.assertEqual((restored.lifecycle, restored.rollout_percent), ("active", 100))
        self.assertFalse(service.models()[1].enabled)

    def test_model_upgrade_rejects_capability_drift(self):
        service = HubService()
        service.register_model(model("text-v1", local=True, reviewed=True, quality=5, speed=5))
        image_model = Model(
            id="image-v2",
            provider="test",
            version="2",
            capabilities=(Capability.IMAGE,),
            local=True,
            license_reviewed=True,
        )
        with self.assertRaisesRegex(ValueError, "capabilities_mismatch"):
            service.upgrade_model("text-v1", image_model)

    def test_worker_lease_expiry_requeues_and_allows_takeover(self):
        service = HubService()
        service.register_model(model("local", local=True, reviewed=True, quality=5, speed=5))
        job, _, _ = service.dispatch(
            {"capability": "text", "input": {"kind": "lease"}, "maxAttempts": 2}
        )
        base = datetime(2030, 1, 1, tzinfo=timezone.utc)
        claimed = service.claim_job("worker-a", lease_seconds=10, now=base)
        self.assertEqual(claimed.id, job.id)
        self.assertEqual((claimed.status, claimed.worker_id), (JobStatus.LOADING, "worker-a"))
        self.assertTrue(claimed.lease_token)
        self.assertEqual(
            claimed.lease_expires_at,
            "2030-01-01T00:00:10Z",
        )

        reclaimed = service.reclaim_expired_leases(base + timedelta(seconds=10))
        self.assertEqual([item.id for item in reclaimed], [job.id])
        self.assertEqual((job.status, job.attempt), (JobStatus.QUEUED, 2))
        self.assertIsNone(job.lease_token)
        takeover = service.claim_job("worker-b", lease_seconds=30, now=base + timedelta(seconds=11))
        self.assertEqual((takeover.id, takeover.worker_id), (job.id, "worker-b"))

    def test_lease_expiry_exhausts_retries_to_dead_letter(self):
        service = HubService()
        service.register_model(model("local", local=True, reviewed=True, quality=5, speed=5))
        job, _, _ = service.dispatch(
            {"capability": "text", "input": {}, "maxAttempts": 1}
        )
        base = datetime(2030, 1, 1, tzinfo=timezone.utc)
        service.claim_job("worker-a", lease_seconds=1, now=base)
        service.reclaim_expired_leases(base + timedelta(seconds=1))
        self.assertEqual(job.status, JobStatus.DEAD_LETTER)
        self.assertEqual(job.last_error, "worker lease expired (worker-a)")

    def test_result_submission_is_idempotent_and_survives_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "hub.json"
            service = HubService(path)
            service.register_model(model("local", local=True, reviewed=True, quality=5, speed=5))
            job, _, _ = service.dispatch({"capability": "text", "input": {}})
            claimed = service.claim_job("worker-a", lease_seconds=60)
            submitted, created = service.submit_result(
                job.id,
                {"text": "done"},
                worker_id="worker-a",
                lease_token=claimed.lease_token,
                idempotency_key="result-1",
            )
            self.assertTrue(created)
            self.assertEqual((submitted.status, submitted.result), (JobStatus.COMPLETED, {"text": "done"}))

            restored = HubService(path)
            duplicate, duplicate_created = restored.submit_result(
                job.id,
                {"text": "done"},
                worker_id="worker-a",
                lease_token="expired-token-is-not-needed",
                idempotency_key="result-1",
            )
            self.assertFalse(duplicate_created)
            self.assertEqual(duplicate.result_idempotency_key, "result-1")
            with self.assertRaisesRegex(ValueError, "result_already_submitted"):
                restored.submit_result(
                    job.id,
                    {"text": "different"},
                    worker_id="worker-a",
                    lease_token="expired-token-is-not-needed",
                    idempotency_key="result-2",
                )


class HubHttpTest(unittest.TestCase):
    def setUp(self):
        self.service = HubService()
        self.server = HubHttpServer(("127.0.0.1", 0), self.service)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, method, path, payload=None):
        body = None if payload is None else json.dumps(payload).encode()
        request = urllib.request.Request(
            self.base_url + path,
            data=body,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            return response.status, json.load(response)

    def test_model_registration_and_dispatch_contract(self):
        status, _ = self.request(
            "POST",
            "/v1/models",
            {
                "id": "qwen-local",
                "provider": "local",
                "version": "test",
                "capabilities": ["text"],
                "local": True,
                "licenseReviewed": True,
                "qualityScore": 7,
                "latencyScore": 6,
            },
        )
        self.assertEqual(status, 201)
        status, body = self.request(
            "POST",
            "/v1/router/dispatch",
            {"capability": "text", "mode": "privacy", "input": {"prompt": "hi"}},
        )
        self.assertEqual(status, 202)
        self.assertEqual(body["job"]["modelId"], "qwen-local")
        self.assertEqual(body["job"]["status"], "queued")

    def test_job_list_pagination_and_capability_filter(self):
        self.request("POST", "/v1/models", {"id": "qwen-local", "provider": "local", "version": "test", "capabilities": ["text"], "local": True, "licenseReviewed": True})
        self.request("POST", "/v1/router/dispatch", {"capability": "text", "input": {"one": 1}})
        self.request("POST", "/v1/router/dispatch", {"capability": "text", "input": {"two": 2}})
        status, body = self.request("GET", "/v1/jobs?capability=text&limit=1&offset=0")
        self.assertEqual(status, 200)
        self.assertEqual((body["total"], body["limit"], len(body["items"])), (2, 1, 1))

    def test_job_events_sse_resumes_and_emits_terminal_event(self):
        self.request("POST", "/v1/models", {"id": "qwen-local", "provider": "local", "version": "test", "capabilities": ["text"], "local": True, "licenseReviewed": True})
        _, dispatched = self.request("POST", "/v1/router/dispatch", {"capability": "text", "input": {}})
        job_id = dispatched["job"]["id"]
        self.request("POST", f"/v1/jobs/{job_id}/cancel")
        request = urllib.request.Request(self.base_url + f"/v1/jobs/{job_id}/events?lastEventId=0")
        with urllib.request.urlopen(request, timeout=2) as response:
            body = response.read().decode()
            self.assertEqual(response.headers["Content-Type"].split(";", 1)[0], "text/event-stream")
        self.assertIn("event: job.completed", body)

    def test_openai_compatible_chat_entrypoint_returns_hub_job_envelope(self):
        self.request("POST", "/v1/models", {"id": "qwen-local", "provider": "local", "version": "test", "capabilities": ["text"], "local": True, "licenseReviewed": True})
        status, body = self.request("POST", "/v1/chat/completions", {"messages": [{"role": "user", "content": "hi"}]})
        self.assertEqual(status, 202)
        self.assertEqual((body["object"], body["status"], body["choices"]), ("chat.completion.job", "queued", []))

    def test_http_trace_id_is_returned_and_error_payload_is_stable(self):
        request = urllib.request.Request(
            self.base_url + "/v1/router/dispatch",
            data=json.dumps({"capability": "missing", "input": {}}).encode(),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with self.assertRaises(urllib.error.HTTPError) as context:
            urllib.request.urlopen(request, timeout=2)
        self.assertEqual(context.exception.code, 422)
        body = json.load(context.exception)
        self.assertIn("code", body)
        self.assertIn("traceId", body)

    def test_job_contract_endpoint_exposes_progress_cancel_and_retry_semantics(self):
        status, body = self.request("GET", "/v1/contracts/jobs")
        self.assertEqual(status, 200)
        self.assertEqual(body["contractVersion"], 1)
        self.assertIn("percent", body["progress"]["fields"])
        self.assertIn("worker_crash", {item["code"] for item in body["errors"]})
        self.assertEqual(body["taskProfiles"]["music"]["streaming"], False)

    def test_execution_mode_contract_endpoint(self):
        status, body = self.request("GET", "/v1/contracts/execution-modes")
        self.assertEqual(status, 200)
        self.assertEqual(body["modes"]["stream_text"]["capabilities"], ["text"])
        self.assertTrue(body["modes"]["async_heavy"]["response"].startswith("202"))

    def test_artifact_contract_endpoint_is_fail_closed(self):
        status, body = self.request("GET", "/v1/contracts/artifacts")
        self.assertEqual(status, 200)
        self.assertEqual(body["states"]["quarantined"]["download"], "blocked")
        self.assertEqual(body["transitions"]["deleted"], [])

    def test_routing_contract_endpoint(self):
        status, body = self.request("GET", "/v1/contracts/routing")
        self.assertEqual(status, 200)
        self.assertIn("explicitModel", body["routing"])

    def test_application_policy_contract_endpoint(self):
        status, body = self.request("GET", "/v1/contracts/application-policy")
        self.assertEqual(status, 200)
        self.assertIn("maxConcurrentJobs", body["limits"])
        self.assertEqual(body["scheduling"]["priority"]["default"], "normal")

    def test_api_contract_endpoint(self):
        status, body = self.request("GET", "/v1/contracts/api")
        self.assertEqual(status, 200)
        self.assertEqual(body["openapi"], "3.1.0")
        self.assertIn("/v1/jobs/{id}/result", body["paths"])

    def test_cancel_retry_dead_letter_and_requeue_contract(self):
        self.request(
            "POST",
            "/v1/models",
            {
                "id": "qwen-local",
                "provider": "local",
                "version": "test",
                "capabilities": ["text"],
                "local": True,
                "licenseReviewed": True,
            },
        )
        _, cancelled_body = self.request(
            "POST",
            "/v1/router/dispatch",
            {"capability": "text", "input": {"kind": "cancel"}},
        )
        status, body = self.request(
            "POST", f'/v1/jobs/{cancelled_body["job"]["id"]}/cancel'
        )
        self.assertEqual((status, body["job"]["status"]), (202, "cancelled"))

        _, dispatched = self.request(
            "POST",
            "/v1/router/dispatch",
            {
                "capability": "text",
                "input": {"kind": "retry"},
                "maxAttempts": 1,
            },
        )
        job_id = dispatched["job"]["id"]
        status, body = self.request(
            "POST",
            f"/v1/jobs/{job_id}/fail",
            {"error": "worker crashed", "retryable": True},
        )
        self.assertEqual((status, body["job"]["status"]), (202, "dead_letter"))
        status, body = self.request("POST", f"/v1/jobs/{job_id}/requeue")
        self.assertEqual((status, body["job"]["status"]), (202, "queued"))
        self.assertEqual(body["job"]["events"][-1]["reason"], "admin_requeue")

    def test_model_upgrade_lifecycle_http_contract(self):
        self.request(
            "POST",
            "/v1/models",
            {
                "id": "text-v1",
                "provider": "local",
                "version": "1",
                "capabilities": ["text"],
                "local": True,
                "licenseReviewed": True,
            },
        )
        status, body = self.request(
            "POST",
            "/v1/models/text-v1/upgrade",
            {
                "id": "text-v2",
                "provider": "local",
                "version": "2",
                "capabilities": ["text"],
                "local": True,
                "licenseReviewed": True,
                "rolloutPercent": 25,
            },
        )
        self.assertEqual((status, body["model"]["lifecycle"]), (201, "canary"))
        status, body = self.request("POST", "/v1/models/text-v2/promote")
        self.assertEqual((status, body["model"]["lifecycle"]), (200, "active"))
        status, body = self.request("POST", "/v1/models/text-v2/rollback")
        self.assertEqual((status, body["model"]["id"]), (200, "text-v1"))

    def test_worker_claim_and_idempotent_result_http_contract(self):
        self.request(
            "POST",
            "/v1/models",
            {
                "id": "qwen-local",
                "provider": "local",
                "version": "test",
                "capabilities": ["text"],
                "local": True,
                "licenseReviewed": True,
            },
        )
        _, dispatched = self.request(
            "POST", "/v1/router/dispatch", {"capability": "text", "input": {}}
        )
        job_id = dispatched["job"]["id"]
        status, claimed = self.request(
            "POST", "/v1/jobs/claim", {"workerId": "worker-http", "leaseSeconds": 60}
        )
        self.assertEqual(status, 200)
        token = claimed["leaseToken"]
        self.assertEqual(claimed["job"]["id"], job_id)
        status, submitted = self.request(
            "POST",
            f"/v1/jobs/{job_id}/result",
            {
                "workerId": "worker-http",
                "leaseToken": token,
                "idempotencyKey": "http-result-1",
                "result": {"text": "ok"},
            },
        )
        self.assertEqual((status, submitted["created"], submitted["job"]["status"]), (201, True, "completed"))
        status, duplicate = self.request(
            "POST",
            f"/v1/jobs/{job_id}/result",
            {
                "workerId": "worker-http",
                "leaseToken": "wrong-after-complete",
                "idempotencyKey": "http-result-1",
                "result": {"text": "ok"},
            },
        )
        self.assertEqual((status, duplicate["created"]), (200, False))


if __name__ == "__main__":
    unittest.main()
