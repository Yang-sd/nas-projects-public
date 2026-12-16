import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]


class StartupModesTest(unittest.TestCase):
    def test_compose_and_native_scripts_bind_localhost_and_persist_data(self):
        compose = (ROOT / "deploy" / "compose.yaml").read_text(encoding="utf-8")
        native = (ROOT / "deploy" / "run-mac.sh").read_text(encoding="utf-8")
        dockerfile = (ROOT / "deploy" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn('127.0.0.1:${HUB_PORT:-8130}:8130', compose)
        self.assertIn('../data:/app/data', compose)
        self.assertIn('PYTHONPATH="$ROOT_DIR/src"', native)
        self.assertIn('healthcheck:', compose)
        self.assertIn('python:3.12-slim', dockerfile)


if __name__ == "__main__":
    unittest.main()
