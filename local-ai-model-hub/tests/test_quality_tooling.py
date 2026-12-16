import json
import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]


class QualityToolingTest(unittest.TestCase):
    def test_python_and_frontend_quality_configs_are_present(self):
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        package = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
        self.assertIn("[tool.ruff]", pyproject)
        self.assertIn("[tool.pytest.ini_options]", pyproject)
        self.assertIn("test", package["scripts"])
        self.assertIn("e2e", package["scripts"])
        self.assertTrue((ROOT / "frontend" / "vitest.config.ts").is_file())
        self.assertTrue((ROOT / "frontend" / "playwright.config.ts").is_file())


if __name__ == "__main__":
    unittest.main()
