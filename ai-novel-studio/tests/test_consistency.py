import tempfile
import unittest
from pathlib import Path

from ai_novel_studio.consistency import cleanup_orphans, scan_storage
from ai_novel_studio.storage_adapters import LocalDirectoryStorage, StorageError


class ConsistencyTest(unittest.TestCase):
    def test_scan_reports_missing_and_orphans(self):
        with tempfile.TemporaryDirectory() as directory:
            storage = LocalDirectoryStorage(Path(directory))
            storage.put("projects/p1/story.json", b"story")
            storage.put("projects/p1/orphan.json", b"orphan")
            report = scan_storage(storage, {"projects/p1/story.json", "projects/p1/missing.json"}, prefix="projects/p1")
            self.assertEqual(report.missing, ("projects/p1/missing.json",))
            self.assertEqual(report.orphaned, ("projects/p1/orphan.json",))
            self.assertFalse(report.ok)
            with self.assertRaisesRegex(StorageError, "confirmation"):
                cleanup_orphans(storage, report)
            cleaned = cleanup_orphans(storage, report, confirm=True)
            self.assertEqual(cleaned.cleaned, report.orphaned)
            self.assertFalse(storage.exists("projects/p1/orphan.json"))


if __name__ == "__main__":
    unittest.main()
