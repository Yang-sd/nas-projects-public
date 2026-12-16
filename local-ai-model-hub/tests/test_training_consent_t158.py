import unittest

from local_ai_model_hub.training_consent import ConsentError, ConsentRegistry


class TrainingConsentT158Test(unittest.TestCase):
    def test_default_off_grant_and_revoke(self):
        registry = ConsentRegistry()
        registry.create("c1", "novel", "subject-1", "dataset-v1", "text", "policy-v1")
        self.assertFalse(registry.eligible(application_id="novel", dataset_version_id="dataset-v1", purpose="text"))
        registry.grant("c1", "2026-08-22T12:00:00Z")
        self.assertTrue(registry.eligible(application_id="novel", dataset_version_id="dataset-v1", purpose="text"))
        registry.revoke("c1", "2026-08-22T13:00:00Z")
        self.assertFalse(registry.eligible(application_id="novel", dataset_version_id="dataset-v1", purpose="text"))

    def test_consent_is_purpose_scoped_and_immutable(self):
        registry = ConsentRegistry()
        with self.assertRaisesRegex(ConsentError, "purpose"):
            registry.create("c1", "novel", "subject-1", "dataset-v1", "inference", "policy-v1")
        registry.create("c1", "novel", "subject-1", "dataset-v1", "text", "policy-v1")
        with self.assertRaisesRegex(ConsentError, "immutable"):
            registry.create("c1", "novel", "subject-1", "dataset-v2", "text", "policy-v1")
        with self.assertRaisesRegex(ConsentError, "active"):
            registry.revoke("c1", "now")


if __name__ == "__main__":
    unittest.main()
