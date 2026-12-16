import unittest

from local_ai_model_hub.recovery import RecoveryChecklist, RecoveryItem


def items(status="verified"):
    return tuple(RecoveryItem(kind, status, status, None if kind == "secret" else "sha-" + kind, "evidence", "secret://vault/key-v1" if kind == "secret" else None) for kind in RecoveryChecklist.REQUIRED)


class RecoveryT177Test(unittest.TestCase):
    def test_complete_recovery_checklist(self):
        self.assertEqual(RecoveryChecklist(items()).evaluate()["status"], "ready")

    def test_missing_digest_or_secret_reference_blocks(self):
        records = list(items())
        records[0] = RecoveryItem("database", "verified", "verified", None, "evidence")
        self.assertEqual(RecoveryChecklist(tuple(records)).evaluate()["status"], "blocked")
        records = list(items())
        records[-1] = RecoveryItem("secret", "verified", "verified", None, "evidence", None)
        self.assertIn("secret_reference_missing", RecoveryChecklist(tuple(records)).evaluate()["reasons"])


if __name__ == "__main__":
    unittest.main()
