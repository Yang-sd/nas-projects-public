import json
import unittest
from pathlib import Path


SCHEMA_PATH = Path(__file__).parents[1] / "data" / "job-artifact-schema-v1.json"


class JobArtifactSchemaTest(unittest.TestCase):
    def test_audit_graph_contains_attempt_event_artifact_and_generation_metadata(self):
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertEqual(set(schema["entities"]), {"Job", "JobAttempt", "JobEvent", "Artifact", "GenerationMetadata"})
        self.assertIn("leaseTokenHash", schema["entities"]["JobAttempt"]["required"])
        self.assertIn("eventId", schema["entities"]["JobEvent"]["required"])
        self.assertIn("sha256", schema["entities"]["Artifact"]["required"])
        self.assertIn("modelVersionId", schema["entities"]["GenerationMetadata"]["required"])
        self.assertTrue(any("append-only" in rule for rule in schema["relationships"]))


if __name__ == "__main__":
    unittest.main()
