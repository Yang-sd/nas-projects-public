import tempfile
import unittest
from pathlib import Path

from runtimes.llama_cpp import LlamaCppRuntime, LlamaCppUnavailable


class LlamaCppRuntimeTest(unittest.TestCase):
    def test_missing_model_fails_before_binary_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = LlamaCppRuntime("llama-cli", Path(directory) / "missing.gguf")
            with self.assertRaisesRegex(LlamaCppUnavailable, "model_file_missing"):
                runtime.generate("hello")


if __name__ == "__main__":
    unittest.main()
