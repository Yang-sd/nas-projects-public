import unittest

from local_ai_model_hub.dataset_risk import DatasetRiskScanner
from local_ai_model_hub.datasets import DatasetSample


def sample(sample_id="s1", **overrides):
    values = {
        "sample_id": sample_id,
        "dataset_version_id": "dataset-v1",
        "source": "https://example.test/source/1",
        "creator": "creator-1",
        "rights_holder": "rights-1",
        "license": "CC-BY-4.0",
        "permitted_uses": ("training",),
        "commercial_allowed": False,
        "derivative_allowed": False,
        "acquired_at": "2026-08-22T12:00:00Z",
        "sha256": "a" * 64,
        "byte_length": 20,
        "review_status": "approved",
    }
    values.update(overrides)
    return DatasetSample(**values)


class DatasetRiskT143Test(unittest.TestCase):
    def test_pii_and_unapproved_rights_are_blocked_without_value_leak(self):
        report = DatasetRiskScanner().scan(sample(review_status="pending"), b"email a@example.com phone 13800000000", modality="text", mime_type="text/plain")
        self.assertTrue(report.blocked)
        codes = {issue.code for issue in report.issues}
        self.assertIn("pii_email", codes)
        self.assertIn("pii_phone", codes)
        self.assertIn("training_rights_unapproved", codes)
        self.assertNotIn("a@example.com", str(report.as_record()))

    def test_duplicates_corruption_and_anomaly_are_reported(self):
        seen = {"a" * 64}
        report = DatasetRiskScanner().scan(sample(), b"x", modality="image", mime_type="image/png", seen_hashes=seen)
        codes = {issue.code for issue in report.issues}
        self.assertIn("duplicate_hash", codes)
        self.assertIn("image_signature_invalid", codes)
        report = DatasetRiskScanner().scan(sample(sample_id="s2"), b"x", modality="text", mime_type="text/plain")
        self.assertIn("text_anomalously_short", {issue.code for issue in report.issues})


if __name__ == "__main__":
    unittest.main()
