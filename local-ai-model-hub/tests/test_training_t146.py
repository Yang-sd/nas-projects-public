import unittest

from local_ai_model_hub.training import TextTrainingRequest, TrainingPlanner, TrainingPlanningError


def request(**overrides):
    values = {
        "dataset_version_id": "dataset-v1",
        "base_model_version_id": "qwen-v1",
        "method": "qlora",
        "rank": 16,
        "alpha": 32.0,
        "batch_size": 2,
        "sequence_length": 2048,
        "epochs": 2,
        "base_model_size_gib": 14.0,
        "device": "metal",
    }
    values.update(overrides)
    return TextTrainingRequest(**values)


class TrainingT146Test(unittest.TestCase):
    def test_qlora_plan_is_resource_bounded_and_requires_dataset_gate(self):
        planner = TrainingPlanner()
        blocked = planner.plan(request(), dataset_training_approved=False, available_memory_gib=8, available_disk_gib=30)
        self.assertEqual(blocked.status, "blocked")
        self.assertIn("dataset_training_not_approved", blocked.gates)
        planned = planner.plan(request(), dataset_training_approved=True, available_memory_gib=8, available_disk_gib=30)
        self.assertEqual(planned.status, "planned")
        self.assertLess(planned.estimated_memory_gib, request(method="lora").base_model_size_gib)

    def test_invalid_request_and_capacity_are_explicit(self):
        with self.assertRaisesRegex(TrainingPlanningError, "method"):
            request(method="full_finetune").validate()
        plan = TrainingPlanner().plan(request(sequence_length=131072), dataset_training_approved=True, available_memory_gib=1, available_disk_gib=1)
        self.assertEqual(plan.status, "blocked")
        self.assertIn("memory_budget_exceeded", plan.gates)
        with self.assertRaisesRegex(TrainingPlanningError, "device"):
            request(device="unknown").validate()


if __name__ == "__main__":
    unittest.main()
