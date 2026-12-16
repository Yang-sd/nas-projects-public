import json
import unittest
from pathlib import Path


CATALOG_PATH = Path(__file__).parents[1] / "data" / "client-task-catalog-music.json"


class MusicTaskCatalogTest(unittest.TestCase):
    def test_catalog_covers_generation_continuation_variants_and_export(self):
        catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
        tasks = {item["id"]: item for item in catalog["tasks"]}
        self.assertEqual(
            set(tasks),
            {
                "music.lyrics_to_song",
                "music.instrumental",
                "music.continue",
                "music.variant",
                "music.export",
            },
        )
        for task_id in set(tasks) - {"music.export"}:
            task = tasks[task_id]
            self.assertEqual(task["capability"], "music")
            self.assertEqual(task["execution"], "async_job")
            self.assertIn("sampleRate", task["output"])
            self.assertIn("modelVersion", task["provenance"])
        self.assertEqual(tasks["music.export"]["execution"], "local_sync")
        self.assertIsNone(tasks["music.export"]["capability"])
        self.assertIn("livingArtistImitationBlockedByDefault", tasks["music.lyrics_to_song"]["policy"])
        self.assertEqual(tasks["music.continue"]["privacy"], "local_only_by_default")


if __name__ == "__main__":
    unittest.main()
