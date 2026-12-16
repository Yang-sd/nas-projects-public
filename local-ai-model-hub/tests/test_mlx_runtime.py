import unittest

from runtimes.mlx_text import MlxRuntimeUnavailable, MlxTextRuntime


class MlxRuntimeTest(unittest.TestCase):
    def test_runtime_fails_explicitly_when_not_loaded(self):
        runtime = MlxTextRuntime("/models/blocked")
        with self.assertRaisesRegex(MlxRuntimeUnavailable, "not_loaded"):
            runtime.generate("hello")


if __name__ == "__main__":
    unittest.main()
