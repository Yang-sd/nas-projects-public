import tempfile
import unittest
from pathlib import Path

from local_ai_model_hub.progress import ProgressTracker, cleanup_temp_files


class ProgressTest(unittest.TestCase):
    def test_tracker_eta_and_job_temp_cleanup(self):
        tracker = ProgressTracker(10)
        first = tracker.update(5)
        last = tracker.update(10)
        self.assertEqual((first["percent"], last["percent"]), (50.0, 100.0))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "job-1").mkdir()
            (root / "job-1" / "part.tmp").write_bytes(b"x")
            self.assertEqual(cleanup_temp_files(root, job_id="job-1"), 1)
            self.assertFalse((root / "job-1").exists())


if __name__ == "__main__":
    unittest.main()
