import tempfile
import unittest
from pathlib import Path

from local_ai_model_hub.downloads import DownloadPlanError, create_download_plan


class DownloadsTest(unittest.TestCase):
    def test_resume_space_check_and_monotonic_progress(self):
        with tempfile.TemporaryDirectory() as directory:
            plan = create_download_plan("https://example.com/model.bin", Path(directory) / "model.bin", 3 * 1024 * 1024, resume_from=1024, proxy="http://proxy", mirror="https://mirror.example")
            events = list(plan.progress_events("candidate", chunk_bytes=1024 * 1024))
            self.assertEqual(events[0].phase, "resuming")
            self.assertEqual(events[-1].phase, "verifying")
            self.assertEqual([event.bytes_downloaded for event in events], sorted(event.bytes_downloaded for event in events))
            self.assertEqual(events[-1].percent, 100.0)

    def test_download_requires_https_and_positive_chunk(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(DownloadPlanError, "requires_https"):
                create_download_plan("http://example.com/model.bin", Path(directory) / "model.bin", 10)
            plan = create_download_plan("https://example.com/model.bin", Path(directory) / "model.bin", 10)
            with self.assertRaisesRegex(DownloadPlanError, "chunk_bytes"):
                list(plan.progress_events("candidate", chunk_bytes=0))


if __name__ == "__main__":
    unittest.main()
