import unittest

from local_ai_model_hub.test_matrix import TestCase, TestMatrix, TestOutcome


class TestMatrixT171Test(unittest.TestCase):
    def test_layers_and_release_gate(self):
        matrix = TestMatrix((TestCase("u1", "unit", "domain"), TestCase("s1", "security", "upload"), TestCase("e1", "e2e", "dispatch")))
        matrix.record(TestOutcome("u1", "passed", "local"))
        self.assertEqual(matrix.gate()["status"], "blocked")
        matrix.record(TestOutcome("s1", "passed", "local"))
        matrix.record(TestOutcome("e1", "passed", "nas"))
        self.assertEqual(matrix.gate()["status"], "ready")

    def test_failed_and_unknown_outcomes_are_rejected_or_blocked(self):
        matrix = TestMatrix((TestCase("u1", "unit", "domain"),))
        with self.assertRaisesRegex(ValueError, "outcome"):
            matrix.record(TestOutcome("unknown", "passed"))
        matrix.record(TestOutcome("u1", "blocked"))
        self.assertEqual(matrix.gate()["status"], "blocked")


if __name__ == "__main__":
    unittest.main()
