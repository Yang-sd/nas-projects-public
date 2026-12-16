from pathlib import Path

from scripts.freeze_optimization_baseline import (
    canonical_sha256,
    change_reasons,
    quality_failure_top_ten,
    scorecard_counts,
)


def test_canonical_hash_is_order_independent_and_change_sensitive() -> None:
    first = {"dataset": {"version": 1, "sha256": "abc"}, "models": ["m1"]}
    reordered = {"models": ["m1"], "dataset": {"sha256": "abc", "version": 1}}

    assert canonical_sha256(first) == canonical_sha256(reordered)
    assert canonical_sha256(first) != canonical_sha256({**first, "models": ["m2"]})


def test_change_reasons_cover_every_baseline_identity_dimension() -> None:
    baseline = {
        "dataset": {"version": 1, "sha256": "dataset-a"},
        "models": [{"id": "detector", "sha256": "model-a"}],
        "environment": {"hardware": "m1", "providers": ["opencv-cpu"]},
        "defaultParameters": {"preset": "balanced"},
    }

    assert change_reasons(baseline, baseline) == []
    assert change_reasons(
        baseline,
        {
            "dataset": {"version": 2, "sha256": "dataset-b"},
            "models": [{"id": "detector", "sha256": "model-b"}],
            "environment": {"hardware": "gpu", "providers": ["coreml"]},
            "defaultParameters": {"preset": "quality"},
        },
    ) == [
        "dataset_changed",
        "model_changed",
        "hardware_changed",
        "provider_changed",
        "defaults_changed",
    ]


def test_scorecard_requires_human_identity_timestamp_and_total(tmp_path: Path) -> None:
    scorecard = tmp_path / "scorecard.csv"
    scorecard.write_text(
        "caseId,reviewerId,reviewedAt,total100\n"
        "case-empty,,,\n"
        "case-partial,reviewer-1,,88\n"
        "case-complete,reviewer-2,2026-08-17T00:00:00Z,91\n",
        encoding="utf-8",
    )

    assert scorecard_counts(scorecard) == (3, 1)


def test_quality_failures_prefer_classified_duplicate(tmp_path: Path) -> None:
    suite_root = tmp_path / "storage/data/benchmarks/suites"
    for suite in (
        "dataset-recovery-landmark-20260817",
        "dataset-recovery-preview-20260817",
        "landmark-preview-baseline-20260817",
        "preview-v3-baseline-20260817",
    ):
        directory = suite_root / suite
        directory.mkdir(parents=True)
        records = ""
        if suite == "dataset-recovery-landmark-20260817":
            records = (
                '{"engineVersion":"landmark-preview-v1","caseId":"case-a",'
                '"failureCount":1,"error":null}\n'
            )
        if suite == "landmark-preview-baseline-20260817":
            records = (
                '{"engineVersion":"landmark-preview-v1","caseId":"case-a",'
                '"failureCount":1,"error":"target_face_not_found"}\n'
            )
        (directory / "records.jsonl").write_text(records, encoding="utf-8")

    boundary = tmp_path / "storage/data/benchmarks/input-boundaries-20260817"
    boundary.mkdir(parents=True)
    (boundary / "report.json").write_text('{"records": []}', encoding="utf-8")

    result = quality_failure_top_ten(tmp_path)

    assert result[0]["code"] == "target_face_not_found"
    assert result[0]["occurrences"] == 2
