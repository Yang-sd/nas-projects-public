import json
import unittest
from pathlib import Path

from local_ai_model_hub.license_review import LicenseReviewError, validate_review


EXAMPLE = Path(__file__).parents[1] / "data" / "license-review-record-example.json"


class LicenseReviewTest(unittest.TestCase):
    def test_blocked_template_is_valid_and_allowed_requires_complete_evidence(self):
        record = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        self.assertIs(validate_review(record), record)
        allowed = {**record, "decision": "allowed", "reviewer": "operator", "reviewedAt": "2026-08-22", "codeLicense": "Apache-2.0", "weightsLicense": "Apache-2.0", "commercialUse": "local", "evidenceAttachments": ["https://example.com/license"]}
        self.assertIs(validate_review(allowed), allowed)
        with self.assertRaisesRegex(LicenseReviewError, "allowed_review_requires_evidence"):
            validate_review({**allowed, "evidenceAttachments": []})


if __name__ == "__main__":
    unittest.main()
