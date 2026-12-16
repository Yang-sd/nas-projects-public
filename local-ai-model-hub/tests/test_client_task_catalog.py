import json
import unittest
from pathlib import Path


CATALOG_PATH = Path(__file__).parents[1] / "data" / "client-task-catalog.json"


class ClientTaskCatalogTest(unittest.TestCase):
    def test_catalog_covers_novel_workflows_and_provenance(self):
        catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
        self.assertEqual(catalog["catalogVersion"], 1)
        tasks = {item["id"]: item for item in catalog["tasks"]}
        self.assertEqual(
            set(tasks),
            {
                "novel.story_plan",
                "novel.chapter_continue",
                "novel.proofread",
                "novel.embedding",
                "novel.export",
            },
        )
        for task_id in set(tasks) - {"novel.export"}:
            task = tasks[task_id]
            self.assertIn(task["capability"], {"text", "embedding"})
            self.assertEqual(task["execution"], "async_job")
            self.assertIn("modelId", task["provenance"])
            self.assertIn("inputRevision", task["provenance"])
            self.assertEqual(task["retry"], "idempotent")
        self.assertIsNone(tasks["novel.export"]["capability"])
        self.assertEqual(tasks["novel.export"]["execution"], "local_sync")
        self.assertIn("sha256", tasks["novel.export"]["output"])


if __name__ == "__main__":
    unittest.main()
