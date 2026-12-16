import unittest
from datetime import datetime, timedelta, timezone

from local_ai_model_hub.worker_registry import WorkerRegistry


class WorkerRegistryTest(unittest.TestCase):
    def test_registration_heartbeat_sweep_and_eligibility(self):
        registry = WorkerRegistry()
        base = datetime(2030, 1, 1, tzinfo=timezone.utc)
        registry.register("w1", {"text"}, "metal", now=base)
        self.assertEqual([worker.worker_id for worker in registry.eligible("text", "metal")], ["w1"])
        self.assertEqual(registry.sweep(now=base + timedelta(seconds=91)), ["w1"])
        self.assertEqual(registry.eligible("text"), [])
        registry.heartbeat("w1", now=base + timedelta(seconds=92))
        self.assertEqual(len(registry.eligible("text")), 1)


if __name__ == "__main__":
    unittest.main()
