import csv
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from scripts.quality_review import SCORECARD_FIELDS, prepare_review, validate_review


def write_scorecard(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SCORECARD_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def scored_row(case_id: str, slot: str, reviewed_at: datetime, round_name: str) -> dict[str, str]:
    return {
        "caseId": case_id,
        "reviewerId": "reviewer-01",
        "reviewedAt": reviewed_at.isoformat(),
        "round": round_name,
        "blindSlot": slot,
        "identity25": "22",
        "geometryPoseExpression20": "18",
        "maskHairOcclusion20": "18",
        "colorLighting15": "13",
        "detailNaturalness10": "9",
        "backgroundProtection10": "10",
        "total100": "90",
        "hardFailure": "false",
        "hardFailureType": "",
        "notes": "",
    }


def test_prepare_and_validate_blinded_review(tmp_path: Path) -> None:
    dataset = tmp_path / "dataset.json"
    dataset.write_text(
        json.dumps({"cases": [{"id": "case-1", "mediaType": "image"}]}),
        encoding="utf-8",
    )
    output = tmp_path / "review"
    manifest = prepare_review(dataset, output, "preview-v3", "candidate-v1", 7)
    header = (output / "scorecard.csv").read_text(encoding="utf-8").splitlines()[0]
    assert "engineVersion" not in header

    now = datetime(2026, 8, 17, 8, tzinfo=UTC)
    slots = [item["blindSlot"] for item in manifest["assignments"][0]["slots"]]
    rows = [scored_row("case-1", slot, now, "primary") for slot in slots]
    rows.append(scored_row("case-1", slots[0], now + timedelta(hours=25), "retest"))
    write_scorecard(output / "scorecard.csv", rows)
    report = validate_review(
        output / "scorecard.csv",
        output / "blind-manifest.json",
        Path("benchmarks/quality-thresholds.yml"),
    )
    assert report["ready"] is True
    assert report["coverage"] == {
        "assignments": 2,
        "primary": 2,
        "validRetests": 1,
        "requiredRetests": 1,
    }
    assert set(report["engines"]) == {"preview-v3", "candidate-v1"}
    assert report["automaticMetrics"]["includedInManualScore"] is False


def test_review_rejects_bad_total_failure_type_and_early_retest(tmp_path: Path) -> None:
    dataset = tmp_path / "dataset.json"
    dataset.write_text(
        json.dumps(
            {
                "cases": [
                    {"id": "case-1", "mediaType": "image"},
                    {"id": "case-2", "mediaType": "image"},
                ]
            }
        ),
        encoding="utf-8",
    )
    output = tmp_path / "review"
    manifest = prepare_review(dataset, output, "preview-v3", "candidate-v1", 9)
    now = datetime(2026, 8, 17, 8, tzinfo=UTC)
    assignments = {item["caseId"]: item["slots"] for item in manifest["assignments"]}
    case_1_slots = [item["blindSlot"] for item in assignments["case-1"]]
    case_2_slots = [item["blindSlot"] for item in assignments["case-2"]]
    rows = [scored_row("case-1", slot, now, "primary") for slot in case_1_slots]
    rows.extend(scored_row("case-2", slot, now, "primary") for slot in case_2_slots)
    rows[0]["total100"] = "91"
    rows[1]["hardFailure"] = "true"
    rows[1]["hardFailureType"] = "invented_failure"
    rows.append(scored_row("case-2", case_2_slots[0], now + timedelta(hours=2), "retest"))
    write_scorecard(output / "scorecard.csv", rows)
    report = validate_review(
        output / "scorecard.csv",
        output / "blind-manifest.json",
        Path("benchmarks/quality-thresholds.yml"),
    )
    assert report["ready"] is False
    assert any("score_total_mismatch" in error for error in report["errors"])
    assert any("hard_failure_type_invalid" in error for error in report["errors"])
    assert any("retest_too_early" in error for error in report["errors"])
