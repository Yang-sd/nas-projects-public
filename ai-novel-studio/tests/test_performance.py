import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from scripts.benchmark_list_performance import build_fixture, run_benchmark  # noqa: E402


class ListPerformanceTest(unittest.TestCase):
    def test_scale_fixture_matches_t050_shape(self) -> None:
        project, scenes = build_fixture()
        self.assertEqual(len(project.chapters), 300)
        self.assertEqual(sum(len(chapter.revisions) for chapter in project.chapters), 2_000)
        self.assertEqual(len(scenes), 10_000)
        self.assertEqual(project.as_record(include_chapters=False)["chapterCount"], 300)


    def test_project_list_read_model_stays_within_bounded_latency(self) -> None:
        report = run_benchmark(repeats=5)
        self.assertEqual(
            report["fixture"], {"chapters": 300, "scenes": 10_000, "revisions": 2_000}
        )
        self.assertFalse(report["sceneEntitiesImplemented"])
        self.assertLess(report["projectSummary"]["p95Ms"], 250)
        self.assertLess(report["projectWithChapterSummaries"]["p95Ms"], 1_000)
        self.assertLess(report["sceneIndexScan"]["p95Ms"], 250)


if __name__ == "__main__":
    unittest.main()
