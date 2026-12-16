import csv
import json
from pathlib import Path

from PIL import Image

from scripts.benchmark_device_matrix import normalized_input, performance_gate, target_name
from scripts.benchmark_engine import append_history, run_benchmark
from scripts.benchmark_suite import selected_cases, suite_summary


def test_benchmark_records_reproducible_resources_and_history(tmp_path: Path) -> None:
    source = tmp_path / "source.png"
    face = tmp_path / "face.png"
    Image.new("RGB", (96, 112), (72, 104, 128)).save(source)
    Image.new("RGB", (88, 104), (204, 158, 126)).save(face)

    report = run_benchmark(
        source,
        face,
        "preview-v3",
        runs=1,
        warmups=0,
        output_path=tmp_path / "result.png",
        process_max_side=256,
    )

    assert report["schemaVersion"] == 2
    assert report["repository"]["commit"]
    assert report["provenance"]["pipelineVersion"] == "image-pipeline-v2"
    assert report["summary"]["successCount"] == 1
    assert report["iterations"][0]["resources"]["peakRssBytes"] > 0
    assert report["iterations"][0]["outputSha256"]

    jsonl_path = tmp_path / "runs.jsonl"
    csv_path = tmp_path / "runs.csv"
    append_history(report, jsonl_path, csv_path)

    jsonl_row = json.loads(jsonl_path.read_text(encoding="utf-8").strip())
    assert jsonl_row["runId"] == report["runId"]
    with csv_path.open(encoding="utf-8", newline="") as handle:
        csv_rows = list(csv.DictReader(handle))
    assert csv_rows[0]["engineVersion"] == "preview-v3"
    assert csv_rows[0]["success"] == "True"


def test_suite_filters_shuffle_and_summarizes_deterministically() -> None:
    cases = [
        {"id": "case-a", "mediaType": "image", "difficultyTags": ["small_face"]},
        {"id": "case-b", "mediaType": "image", "difficultyTags": ["low_light"]},
        {"id": "case-c", "mediaType": "gif", "difficultyTags": ["motion"]},
    ]
    first = selected_cases(cases, ["case-*"], ["small_face"], 7, None)
    second = selected_cases(cases, ["case-*"], ["small_face"], 7, None)
    assert [item["id"] for item in first] == ["case-a"]
    assert first == second

    summary = suite_summary(
        [
            {
                "engineVersion": "preview-v3",
                "successCount": 1,
                "failureCount": 0,
                "p50Ms": 500,
                "p95Ms": 620,
                "peakRssBytes": 300,
                "failureCodes": {},
            },
            {
                "engineVersion": "preview-v3",
                "successCount": 0,
                "failureCount": 1,
                "p50Ms": 0,
                "p95Ms": 0,
                "peakRssBytes": 0,
                "failureCodes": {"target_face_not_found": 1},
            },
        ]
    )
    assert summary["engines"]["preview-v3"]["successfulCases"] == 1
    assert summary["engines"]["preview-v3"]["failedCases"] == 1
    assert summary["engines"]["preview-v3"]["failureRate"] == 0.5
    assert summary["engines"]["preview-v3"]["failureCodes"] == {
        "target_face_not_found": 1
    }


def test_device_matrix_normalizes_inputs_and_applies_declared_budget(tmp_path: Path) -> None:
    source = tmp_path / "source.png"
    destination = tmp_path / "normalized.jpg"
    Image.new("RGB", (80, 120), (70, 100, 130)).save(source)

    record = normalized_input(source, destination, 240)
    assert record["originalSize"] == [80, 120]
    assert record["normalizedSize"] == [160, 240]
    assert record["upscaled"] is True
    assert record["sha256"]

    report = {
        "summary": {
            "runs": 5,
            "failureCount": 0,
            "totalMs": {"p95": 4800},
            "peakRssBytes": {"max": 1_000_000},
        }
    }
    gate = performance_gate(
        report,
        {"pass": {"p95MsMax": 5000, "peakRssBytesMax": 2_000_000, "failureRateMax": 0.02}},
    )
    assert gate["status"] == "passed"
    assert target_name("m1-max", 4096) == "m1MaxImage4kWarm"
    assert target_name("nas-cpu", 4096) is None
