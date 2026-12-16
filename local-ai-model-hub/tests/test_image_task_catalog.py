import json
import unittest
from pathlib import Path


CATALOG_PATH = Path(__file__).parents[1] / "data" / "client-task-catalog-ai-face-swap.json"


class ImageTaskCatalogTest(unittest.TestCase):
    def test_catalog_covers_image_workloads_and_guards(self):
        catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
        tasks = {item["id"]: item for item in catalog["tasks"]}
        self.assertEqual(
            set(tasks),
            {
                "image.text_to_image",
                "image.image_to_image",
                "image.mask_edit",
                "image.batch_generate",
            },
        )
        for task in tasks.values():
            self.assertEqual(task["capability"], "image")
            self.assertEqual(task["execution"], "async_job")
            self.assertIn("modelVersion", task["provenance"])
            self.assertTrue(task["limits"])
        self.assertIn("sameDimensions", tasks["image.mask_edit"]["limits"])
        self.assertEqual(tasks["image.batch_generate"]["retry"], "per_item_idempotent")
        self.assertIn("failurePolicy", tasks["image.batch_generate"]["input"])


if __name__ == "__main__":
    unittest.main()
