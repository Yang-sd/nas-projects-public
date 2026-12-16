import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).parents[1]))

from workers import ImageWorker, MusicWorker, OmniWorker, ProviderNotConfigured, TextWorker, WorkerRequest  # noqa: E402


class WorkerBasesTest(unittest.TestCase):
    def test_capability_workers_validate_and_fail_closed_without_provider(self):
        workers = [(TextWorker(), "text"), (ImageWorker(), "image"), (MusicWorker(), "music"), (OmniWorker(), "multimodal")]
        for worker, capability in workers:
            request = WorkerRequest("job-1", capability, "model-v1", {})
            with self.assertRaises(ProviderNotConfigured):
                worker.run(request)
            with self.assertRaisesRegex(ValueError, "worker_capability_mismatch"):
                worker.run(WorkerRequest("job-1", "wrong", "model-v1", {}))

    def test_cancellation_is_checked_before_provider_execution(self):
        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            TextWorker().run(WorkerRequest("job-1", "text", "model-v1", {}, lambda: True))


if __name__ == "__main__":
    unittest.main()
