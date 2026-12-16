import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

from check_dependency_templates import validate  # noqa: E402


class DependencyTemplateTest(unittest.TestCase):
    def test_dependency_template_has_pinned_services_and_secret_placeholders(self):
        missing = validate(Path(__file__).parents[1] / "deploy" / "compose.dependencies.example.yml")
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
