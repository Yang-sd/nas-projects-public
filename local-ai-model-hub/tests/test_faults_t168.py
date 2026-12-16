import unittest

from local_ai_model_hub.faults import FaultMatrix


class FaultsT168Test(unittest.TestCase):
    def test_fault_matrix_covers_required_dependencies(self):
        matrix = FaultMatrix()
        self.assertEqual({case.dependency for case in matrix.CASES}, {"worker", "redis", "postgres", "nas", "disk"})
        outcome = matrix.outcome("worker", "crash", observed=True, detail="lease reclaimed")
        self.assertEqual(outcome.status, "passed")

    def test_unobserved_fault_is_not_claimed(self):
        outcome = FaultMatrix().outcome("nas", "disconnect", observed=False)
        self.assertEqual(outcome.status, "not_observed")
        with self.assertRaisesRegex(ValueError, "unknown"):
            FaultMatrix().outcome("gpu", "crash", observed=True)


if __name__ == "__main__":
    unittest.main()
