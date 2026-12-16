import tempfile
import unittest
from pathlib import Path

from runtimes.qwen_image import QwenImageRuntime, QwenImageRuntimeUnavailable


class QwenImageRuntimeTest(unittest.TestCase):
    def test_missing_model_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = QwenImageRuntime(Path(directory) / "missing")
            with self.assertRaisesRegex(QwenImageRuntimeUnavailable, "model_path_missing"):
                runtime.load()
            with self.assertRaisesRegex(QwenImageRuntimeUnavailable, "not_loaded"):
                runtime.generate("hello")
            with self.assertRaisesRegex(QwenImageRuntimeUnavailable, "not_loaded"):
                runtime.edit("edit", Path(directory) / "missing.png")


if __name__ == "__main__":
    unittest.main()
