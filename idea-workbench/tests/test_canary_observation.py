import importlib.util
import io
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from urllib.error import HTTPError


SCRIPT = Path(__file__).parents[1] / "scripts" / "canary_observation.py"
SPEC = importlib.util.spec_from_file_location("canary_observation", SCRIPT)
canary = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(canary)


class Response:
    def __init__(self, status, payload):
        self.status = status
        self.body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def read(self):
        return self.body


class CanaryObservationTest(unittest.TestCase):
    def opener(self, request, timeout=20):
        path = request.full_url.split("example.test/", 1)[-1]
        if path == "healthz":
            return Response(200, b"ok")
        if path == "api/release":
            return Response(200, {"releasePlan": {"stage": "dark"}})
        if path == "api/metrics":
            return Response(200, {
                "requests": {
                    "errors": 0,
                    "readP95Ms": 40,
                    "writeP95Ms": None,
                    "budgets": {"readP95Ms": 500, "writeP95Ms": 800},
                },
                "queue": {"queued": 0},
                "alerts": [],
            })
        if path == "api/state":
            return Response(200, {"version": 5, "revision": 10, "ideas": [{}]})
        raise HTTPError(request.full_url, 404, "not found", {}, io.BytesIO(b""))

    def test_observation_is_fail_closed_and_daily_records_are_immutable(self):
        observed = canary.observe(
            "https://example.test/",
            now=datetime(2026, 8, 16, 19, tzinfo=canary.SHANGHAI),
            opener=self.opener,
        )
        self.assertTrue(observed["ok"])
        self.assertEqual(observed["state"]["ideaCount"], 1)
        self.assertTrue(all(value == 404 for value in observed["protectedPaths"].values()))
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            first = canary.write_observation(output, observed)
            self.assertEqual(canary.write_observation(output, observed), first)
            status = canary.window_status(output, date(2026, 8, 16))
            self.assertEqual(status["observedDays"], 1)
            self.assertFalse(status["complete"])

    def test_budget_or_error_failure_blocks_observation(self):
        def unhealthy(request, timeout=20):
            response = self.opener(request, timeout)
            if request.full_url.endswith("api/metrics"):
                return Response(200, {
                    "requests": {
                        "errors": 1,
                        "readP95Ms": 900,
                        "writeP95Ms": 801,
                        "budgets": {"readP95Ms": 500, "writeP95Ms": 800},
                    },
                    "queue": {"queued": 20},
                    "alerts": ["request budget"],
                })
            return response

        observed = canary.observe("https://example.test/", opener=unhealthy)
        self.assertFalse(observed["ok"])
        self.assertFalse(observed["checks"]["requestErrorsZero"])
        self.assertFalse(observed["checks"]["queueNotBacklogged"])

    def test_window_recovers_after_seven_new_consecutive_healthy_days(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            unhealthy = {
                "observationDate": "2026-08-17",
                "ok": False,
            }
            (output / "2026-08-17.json").write_text(json.dumps(unhealthy))
            for day in range(18, 25):
                healthy = {
                    "observationDate": f"2026-08-{day:02d}",
                    "ok": True,
                }
                (output / f"2026-08-{day:02d}.json").write_text(json.dumps(healthy))

            status = canary.window_status(output, date(2026, 8, 16))

            self.assertFalse(status["allHealthy"])
            self.assertEqual(status["healthyStreakDays"], 7)
            self.assertTrue(status["complete"])


if __name__ == "__main__":
    unittest.main()
