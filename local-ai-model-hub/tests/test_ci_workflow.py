import unittest
from pathlib import Path


WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "ci.yml"


class CIWorkflowTest(unittest.TestCase):
    def test_workflow_covers_python_frontend_image_sbom_and_scan(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        for marker in ("unittest discover", "compileall", "npm run", "docker build", "sbom-action", "trivy-action", "CRITICAL,HIGH"):
            self.assertIn(marker, workflow)


if __name__ == "__main__":
    unittest.main()
