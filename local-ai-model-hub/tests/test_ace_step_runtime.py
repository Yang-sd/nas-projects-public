import tempfile
import unittest
from pathlib import Path

from runtimes.ace_step import AceStepRuntime, AceStepRuntimeUnavailable


class AceStepRuntimeTest(unittest.TestCase):
    def test_device_and_missing_model_are_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = AceStepRuntime(Path(directory) / "missing", "mlx")
            with self.assertRaisesRegex(AceStepRuntimeUnavailable, "model_path_missing"):
                runtime.load()
            with self.assertRaisesRegex(AceStepRuntimeUnavailable, "not_loaded"):
                runtime.generate("lyrics")
        with self.assertRaisesRegex(ValueError, "device_invalid"):
            AceStepRuntime(Path("/models"), "tpu")


if __name__ == "__main__":
    unittest.main()
