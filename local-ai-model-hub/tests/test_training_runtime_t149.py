import tempfile
import unittest
from pathlib import Path

from local_ai_model_hub.training_runtime import TrainingRunError, TrainingRunManager


class TrainingRuntimeT149Test(unittest.TestCase):
    def test_cancel_checkpoint_metrics_and_failure_cleanup(self):
        manager = TrainingRunManager()
        run = manager.create("run-1", 2)
        manager.start(run.run_id)
        manager.record_step(run.run_id, 1, {"loss": 0.9})
        with tempfile.TemporaryDirectory() as directory:
            checkpoint = manager.save_checkpoint(run.run_id, 1, "models/run-1/checkpoint.bin", b"weights", directory)
            self.assertEqual(checkpoint.byte_length, 7)
            self.assertTrue((Path(directory) / checkpoint.storage_key).exists())
            manager.request_cancel(run.run_id)
            self.assertEqual(manager.record_step(run.run_id, 2).status, "cancelled")
            with self.assertRaisesRegex(TrainingRunError, "terminal"):
                manager.fail(run.run_id, "late", directory)

        run2 = manager.create("run-2", 1)
        manager.start(run2.run_id)
        manager.record_step(run2.run_id, 1)
        with tempfile.TemporaryDirectory() as directory:
            manager.save_checkpoint(run2.run_id, 1, "models/run-2/checkpoint.bin", b"weights", directory)
            manager.fail(run2.run_id, "oom", directory)
            self.assertFalse((Path(directory) / "models/run-2/checkpoint.bin").exists())

    def test_state_and_step_guards(self):
        manager = TrainingRunManager()
        with self.assertRaisesRegex(TrainingRunError, "not_found"):
            manager.start("missing")
        run = manager.create("run-1", 1)
        with self.assertRaisesRegex(TrainingRunError, "not_running"):
            manager.record_step(run.run_id, 1)


if __name__ == "__main__":
    unittest.main()
