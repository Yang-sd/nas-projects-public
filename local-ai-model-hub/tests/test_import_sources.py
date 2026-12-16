import tempfile
import unittest
from pathlib import Path

from local_ai_model_hub.import_sources import ImportSourceError, plan_import


class ImportSourcesTest(unittest.TestCase):
    def test_supported_remote_sources_are_classified_and_gate_required(self):
        hf = plan_import("https://huggingface.co/org/model", "candidate", Path("/models").resolve())
        ms = plan_import("https://modelscope.cn/models/org/model", "candidate", Path("/models").resolve())
        official = plan_import("https://qwen.ai/model-card", "candidate", Path("/models").resolve())
        self.assertEqual((hf.source_type, ms.source_type, official.source_type), ("huggingface", "modelscope", "official"))
        self.assertTrue(hf.requires_license_gate)

    def test_local_source_and_invalid_schemes(self):
        with tempfile.TemporaryDirectory() as directory:
            plan = plan_import("file://" + directory, "candidate", Path("/models").resolve())
            self.assertEqual(plan.source_type, "local")
        for source in ("http://huggingface.co/model", "s3://bucket/model", "relative/path"):
            with self.assertRaises(ImportSourceError):
                plan_import(source, "candidate", Path("/models").resolve())


if __name__ == "__main__":
    unittest.main()
