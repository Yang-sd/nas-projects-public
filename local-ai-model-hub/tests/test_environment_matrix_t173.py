import unittest

from local_ai_model_hub.environment_matrix import EnvironmentMatrix, EnvironmentOutcome


class EnvironmentMatrixT173Test(unittest.TestCase):
    def test_all_environments_are_explicit(self):
        matrix = EnvironmentMatrix()
        outcomes = tuple(EnvironmentOutcome(case.name, "passed", "synthetic") for case in matrix.CASES)
        self.assertEqual(matrix.evaluate(outcomes)["status"], "ready")

    def test_missing_and_failed_environment_block(self):
        matrix = EnvironmentMatrix()
        result = matrix.evaluate((EnvironmentOutcome("m1", "passed"), EnvironmentOutcome("cpu", "failed")))
        self.assertEqual(result["status"], "blocked")
        self.assertIn("nvidia", result["missing"])
        self.assertIn("cpu", result["failed"])


if __name__ == "__main__":
    unittest.main()
