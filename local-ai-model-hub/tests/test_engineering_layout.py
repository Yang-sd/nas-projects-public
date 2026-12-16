import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]


class EngineeringLayoutTest(unittest.TestCase):
    def test_component_directories_have_boundary_readmes(self):
        for name in ("gateway", "control-plane", "workers", "frontend", "sdk", "deploy", "docs"):
            self.assertTrue((ROOT / name).is_dir(), name)
        for name in ("gateway", "control-plane", "workers", "frontend", "sdk", "deploy"):
            self.assertTrue((ROOT / name / "README.md").is_file(), name)


if __name__ == "__main__":
    unittest.main()
