"""Scale benchmark for the current novel project list/read model.

The domain does not implement scene entities yet, so the 10,000 scene rows are an
explicit lightweight index fixture. This measures the list summary and full project
serialization without pretending that scene editing is already available.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import tracemalloc
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ai_novel_studio.domain import Chapter, NovelProject, Revision


def build_fixture(
    *, chapters: int = 300, scenes: int = 10_000, revisions: int = 2_000
) -> tuple[NovelProject, list[dict[str, Any]]]:
    if chapters < 1 or scenes < 1 or revisions < chapters:
        raise ValueError("fixture sizes are invalid")
    now = "2026-08-22T00:00:00Z"
    revision_counts = [1] * chapters
    for index in range(revisions - chapters):
        revision_counts[index % chapters] += 1
    chapter_rows = []
    for ordinal, revision_count in enumerate(revision_counts, start=1):
        chapter_rows.append(
            Chapter(
                id=f"chapter-{ordinal}",
                ordinal=ordinal,
                title=f"第{ordinal}章",
                summary="规模基准章节",
                revisions=[
                    Revision(
                        number=revision,
                        content="基准正文。" * 8,
                        source="benchmark",
                        model="fixture",
                        prompt_version="benchmark-v1",
                        created_at=now,
                    )
                    for revision in range(1, revision_count + 1)
                ],
            )
        )
    # Scene entities are not part of the current domain; keep this fixture separate.
    scene_rows = [
        {"id": f"scene-{index}", "chapterOrdinal": (index % chapters) + 1}
        for index in range(scenes)
    ]
    return (
        NovelProject(
            id="benchmark-project",
            title="列表性能基准",
            premise="规模测试",
            target_words=100_000,
            chapters=chapter_rows,
            created_at=now,
            updated_at=now,
        ),
        scene_rows,
    )


def run_benchmark(*, repeats: int = 20) -> dict[str, Any]:
    if repeats < 3:
        raise ValueError("repeats must be at least 3")
    project, scene_rows = build_fixture()
    summary_samples: list[float] = []
    full_samples: list[float] = []
    scene_samples: list[float] = []
    tracemalloc.start()
    for _ in range(repeats):
        started = time.perf_counter()
        project.as_record(include_chapters=False)
        summary_samples.append((time.perf_counter() - started) * 1000)

        started = time.perf_counter()
        project.as_record(include_chapters=True)
        full_samples.append((time.perf_counter() - started) * 1000)

        started = time.perf_counter()
        sum(1 for scene in scene_rows if scene["chapterOrdinal"] <= 300)
        scene_samples.append((time.perf_counter() - started) * 1000)
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    def stats(samples: list[float]) -> dict[str, float]:
        ordered = sorted(samples)
        return {
            "p50Ms": round(statistics.median(ordered), 3),
            "p95Ms": round(ordered[min(len(ordered) - 1, round((len(ordered) - 1) * 0.95))], 3),
            "maxMs": round(max(ordered), 3),
        }

    return {
        "fixture": {"chapters": 300, "scenes": len(scene_rows), "revisions": 2_000},
        "repeats": repeats,
        "projectSummary": stats(summary_samples),
        "projectWithChapterSummaries": stats(full_samples),
        "sceneIndexScan": stats(scene_samples),
        "peakTrackedBytes": peak_bytes,
        "sceneEntitiesImplemented": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=20)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = run_benchmark(repeats=args.repeats)
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
    print(payload, end="")


if __name__ == "__main__":
    main()
