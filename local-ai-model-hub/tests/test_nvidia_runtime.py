import unittest

from runtimes.nvidia_server import NvidiaServerRuntime


class NvidiaRuntimeTest(unittest.TestCase):
    def test_backend_and_endpoint_are_explicit(self):
        runtime = NvidiaServerRuntime("vllm", "http://127.0.0.1:8000", "blocked-model")
        self.assertEqual((runtime.backend, runtime.model), ("vllm", "blocked-model"))
        with self.assertRaisesRegex(ValueError, "nvidia_backend_invalid"):
            NvidiaServerRuntime("unknown", "http://127.0.0.1:8000", "model")


if __name__ == "__main__":
    unittest.main()
