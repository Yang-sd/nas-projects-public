import unittest

from local_ai_model_hub.image_training import ImageLoraRequest, ImageTrainingError, ImageTrainingPlanner, preprocess_plan, validate_preprocess_sample


def request(**overrides):
    values = {"dataset_version_id": "dataset-v1", "base_model_version_id": "qwen-image-v1", "rank": 16, "resolution": 512, "batch_size": 1, "steps": 1000, "base_model_size_gib": 12.0, "device": "metal"}
    values.update(overrides)
    return ImageLoraRequest(**values)


class ImageTrainingT147Test(unittest.TestCase):
    def test_plan_and_preprocess_gate(self):
        planner = ImageTrainingPlanner()
        plan = planner.plan(request(), dataset_training_approved=True, available_memory_gib=16, available_disk_gib=20)
        self.assertEqual(plan.status, "planned")
        self.assertTrue(plan.preprocess.strip_exif)
        validate_preprocess_sample(b"\x89PNG\r\n\x1a\n", "image/png", plan.preprocess)

    def test_invalid_resolution_mime_and_budget(self):
        with self.assertRaisesRegex(ImageTrainingError, "resolution"):
            request(resolution=999).validate()
        with self.assertRaisesRegex(ImageTrainingError, "mime"):
            validate_preprocess_sample(b"x", "image/gif", preprocess_plan(resolution=512))
        blocked = ImageTrainingPlanner().plan(request(resolution=1280), dataset_training_approved=False, available_memory_gib=1, available_disk_gib=1)
        self.assertEqual(blocked.status, "blocked")
        self.assertIn("memory_budget_exceeded", blocked.gates)


if __name__ == "__main__":
    unittest.main()
