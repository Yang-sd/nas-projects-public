import unittest

from local_ai_model_hub.budget import ContextBudgetError, estimate_tokens, fit_context


class BudgetTest(unittest.TestCase):
    def test_context_fits_or_truncates_with_reason(self):
        self.assertEqual(estimate_tokens("abcd"), 1)
        fitted = fit_context("x" * 100, context_limit=10, reserved_output=2, strategy="tail")
        self.assertTrue(fitted.truncated)
        self.assertEqual(fitted.reason, "context_truncated")
        with self.assertRaisesRegex(ContextBudgetError, "strategy"):
            fit_context("x", context_limit=10, reserved_output=2, strategy="middle")


if __name__ == "__main__":
    unittest.main()
