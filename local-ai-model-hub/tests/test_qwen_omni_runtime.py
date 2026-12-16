import tempfile
import unittest
from pathlib import Path

from runtimes.qwen_omni import OmniRuntimeUnavailable, QwenOmniRuntime


class QwenOmniRuntimeTest(unittest.TestCase):
    def test_missing_model_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = QwenOmniRuntime(Path(directory) / "missing")
            with self.assertRaisesRegex(OmniRuntimeUnavailable, "model_path_missing"):
                runtime.load()


if __name__ == "__main__":
    unittest.main()
