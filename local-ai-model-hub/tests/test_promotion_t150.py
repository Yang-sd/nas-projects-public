import unittest

from local_ai_model_hub.promotion import EvaluationSummary, PromotionError, PromotionManager


class PromotionT150Test(unittest.TestCase):
    def test_evaluation_human_canary_promote_and_rollback(self):
        manager = PromotionManager()
        manager.register("lora-v2", "qwen-v1")
        manager.submit_evaluation("lora-v2", EvaluationSummary("eval-1", 10, 10, {"quality": 0.8}))
        manager.approve_human("lora-v2")
        manager.canary("lora-v2", rollout_percent=10, health_ok=True)
        manager.promote("lora-v2", health_ok=True)
        self.assertEqual(manager.rollback("lora-v2").status, "rolled_back")

    def test_missing_scores_health_and_approval_block(self):
        manager = PromotionManager()
        manager.register("lora-v2", "qwen-v1")
        manager.submit_evaluation("lora-v2", EvaluationSummary("eval-1", 10, 9, {"quality": None}))
        with self.assertRaisesRegex(PromotionError, "incomplete"):
            manager.approve_human("lora-v2")
        with self.assertRaisesRegex(PromotionError, "approval"):
            manager.canary("lora-v2", rollout_percent=10, health_ok=True)
        manager.submit_evaluation("lora-v2", EvaluationSummary("eval-2", 10, 10, {"quality": 0.8}))
        manager.approve_human("lora-v2")
        with self.assertRaisesRegex(PromotionError, "health"):
            manager.canary("lora-v2", rollout_percent=10, health_ok=False)


if __name__ == "__main__":
    unittest.main()
