#!/usr/bin/env python3

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

DIMENSIONS = {
    "identity25": 25,
    "geometryPoseExpression20": 20,
    "maskHairOcclusion20": 20,
    "colorLighting15": 15,
    "detailNaturalness10": 10,
    "backgroundProtection10": 10,
}
SCORECARD_FIELDS = [
    "caseId",
    "reviewerId",
    "reviewedAt",
    "round",
    "blindSlot",
    *DIMENSIONS,
    "total100",
    "hardFailure",
    "hardFailureType",
    "notes",
]
REVIEWER_PATTERN = re.compile(r"^[A-Za-z0-9_-]{3,40}$")


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def prepare_review(
    dataset_path: Path,
    output_root: Path,
    baseline_engine: str,
    candidate_engine: str,
    seed: int,
) -> dict[str, Any]:
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    cases = [item for item in dataset.get("cases", []) if item.get("mediaType") == "image"]
    if not cases:
        raise ValueError("dataset_has_no_image_cases")
    randomizer = random.Random(seed)
    order = list(cases)
    randomizer.shuffle(order)
    assignments = []
    rows = []
    for case in order:
        engines = [baseline_engine, candidate_engine]
        randomizer.shuffle(engines)
        slots = [
            {"blindSlot": f"{index + 1:03d}-{letter}", "engineVersion": engine}
            for index, (letter, engine) in enumerate(zip(("A", "B"), engines, strict=True))
        ]
        assignments.append({"caseId": case["id"], "slots": slots})
        for slot in slots:
            rows.append(
                {
                    "caseId": case["id"],
                    "reviewerId": "",
                    "reviewedAt": "",
                    "round": "primary",
                    "blindSlot": slot["blindSlot"],
                    **{field: "" for field in DIMENSIONS},
                    "total100": "",
                    "hardFailure": "",
                    "hardFailureType": "",
                    "notes": "",
                }
            )
    output_root.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schemaVersion": 1,
        "createdAt": datetime.now(UTC).isoformat(),
        "dataset": {"path": str(dataset_path), "sha256": file_sha256(dataset_path)},
        "seed": seed,
        "baselineEngine": baseline_engine,
        "candidateEngine": candidate_engine,
        "reviewOrder": [item["caseId"] for item in assignments],
        "assignments": assignments,
    }
    write_json(output_root / "blind-manifest.json", manifest)
    with (output_root / "scorecard.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SCORECARD_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return manifest


def parse_timestamp(value: str) -> datetime:
    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if timestamp.tzinfo is None:
        raise ValueError("timestamp_timezone_required")
    return timestamp.astimezone(UTC)


def parse_integer(row: dict[str, str], field: str, maximum: int) -> int:
    value = row.get(field, "")
    if not re.fullmatch(r"\d+", value):
        raise ValueError(f"score_invalid:{field}")
    score = int(value)
    if score > maximum:
        raise ValueError(f"score_out_of_range:{field}")
    return score


def validate_review(
    scorecard_path: Path,
    manifest_path: Path,
    thresholds_path: Path,
) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    thresholds = yaml.safe_load(thresholds_path.read_text(encoding="utf-8"))
    assignments = {
        (item["caseId"], slot["blindSlot"]): slot["engineVersion"]
        for item in manifest.get("assignments", [])
        for slot in item.get("slots", [])
    }
    allowed_failures = set(thresholds["hardFailure"]["types"])
    pass_minimum = int(thresholds["manualScore"]["passMinimum"])
    repeat_fraction = float(thresholds["reviewProtocol"]["repeatFractionAfter24Hours"])
    errors: list[str] = []
    parsed_rows: list[dict[str, Any]] = []
    with scorecard_path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        headers = reader.fieldnames or []
        if headers != SCORECARD_FIELDS:
            errors.append("scorecard_headers_invalid")
        if "engineVersion" in headers:
            errors.append("scorecard_reveals_engine")
        for index, raw in enumerate(reader, start=2):
            try:
                case_id = raw.get("caseId", "").strip()
                blind_slot = raw.get("blindSlot", "").strip()
                reviewer_id = raw.get("reviewerId", "").strip()
                if (case_id, blind_slot) not in assignments:
                    raise ValueError("blind_assignment_unknown")
                if not REVIEWER_PATTERN.fullmatch(reviewer_id):
                    raise ValueError("reviewer_id_invalid")
                reviewed_at = parse_timestamp(raw.get("reviewedAt", "").strip())
                round_name = raw.get("round", "").strip()
                if round_name not in {"primary", "retest"}:
                    raise ValueError("review_round_invalid")
                scores = {
                    field: parse_integer(raw, field, maximum)
                    for field, maximum in DIMENSIONS.items()
                }
                total = parse_integer(raw, "total100", 100)
                if total != sum(scores.values()):
                    raise ValueError("score_total_mismatch")
                hard_value = raw.get("hardFailure", "").strip().lower()
                if hard_value not in {"true", "false"}:
                    raise ValueError("hard_failure_boolean_invalid")
                hard_failure = hard_value == "true"
                hard_type = raw.get("hardFailureType", "").strip()
                if hard_failure and hard_type not in allowed_failures:
                    raise ValueError("hard_failure_type_invalid")
                if not hard_failure and hard_type:
                    raise ValueError("hard_failure_type_without_failure")
                parsed_rows.append(
                    {
                        "caseId": case_id,
                        "blindSlot": blind_slot,
                        "reviewerId": reviewer_id,
                        "reviewedAt": reviewed_at,
                        "round": round_name,
                        "scores": scores,
                        "total": total,
                        "hardFailure": hard_failure,
                        "hardFailureType": hard_type or None,
                        "engineVersion": assignments[(case_id, blind_slot)],
                        "passed": not hard_failure and total >= pass_minimum,
                    }
                )
            except (KeyError, TypeError, ValueError) as exc:
                errors.append(f"row:{index}:{exc}")

    primary: dict[tuple[str, str], dict[str, Any]] = {}
    retests: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in parsed_rows:
        key = (row["caseId"], row["blindSlot"])
        if row["round"] == "primary":
            if key in primary:
                errors.append(f"duplicate_primary:{key[0]}:{key[1]}")
            primary[key] = row
        else:
            retests[key].append(row)
    missing = sorted(set(assignments) - set(primary))
    errors.extend(f"primary_missing:{case_id}:{slot}" for case_id, slot in missing)
    valid_retests = 0
    for key, rows in retests.items():
        original = primary.get(key)
        if original is None:
            errors.append(f"retest_without_primary:{key[0]}:{key[1]}")
            continue
        if len(rows) > 1:
            errors.append(f"duplicate_retest:{key[0]}:{key[1]}")
        retest = rows[0]
        if retest["reviewerId"] != original["reviewerId"]:
            errors.append(f"retest_reviewer_mismatch:{key[0]}:{key[1]}")
        elif retest["reviewedAt"] < original["reviewedAt"] + timedelta(hours=24):
            errors.append(f"retest_too_early:{key[0]}:{key[1]}")
        else:
            valid_retests += 1
    required_retests = math.ceil(len(assignments) * repeat_fraction)
    if valid_retests < required_retests:
        errors.append(f"retest_coverage:{valid_retests}:{required_retests}")

    by_engine: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in primary.values():
        by_engine[row["engineVersion"]].append(row)
    engines = {}
    for engine, rows in sorted(by_engine.items()):
        engines[engine] = {
            "reviews": len(rows),
            "averageTotal": round(sum(row["total"] for row in rows) / len(rows), 3),
            "passed": sum(row["passed"] for row in rows),
            "hardFailures": sum(row["hardFailure"] for row in rows),
            "dimensions": {
                field: round(sum(row["scores"][field] for row in rows) / len(rows), 3)
                for field in DIMENSIONS
            },
        }
    baseline = str(manifest.get("baselineEngine", ""))
    candidate = str(manifest.get("candidateEngine", ""))
    comparisons = []
    for case_id in manifest.get("reviewOrder", []):
        rows = [row for row in primary.values() if row["caseId"] == case_id]
        by_name = {row["engineVersion"]: row for row in rows}
        if baseline in by_name and candidate in by_name:
            baseline_row = by_name[baseline]
            candidate_row = by_name[candidate]
            preferred = (
                candidate
                if candidate_row["passed"] and candidate_row["total"] > baseline_row["total"]
                else baseline
                if baseline_row["passed"] and baseline_row["total"] > candidate_row["total"]
                else "tie_or_failed"
            )
            comparisons.append({"caseId": case_id, "preferred": preferred})
    candidate_preferred = sum(row["preferred"] == candidate for row in comparisons)
    return {
        "schemaVersion": 1,
        "reportType": "blind_quality_review",
        "generatedAt": datetime.now(UTC).isoformat(),
        "ready": not errors,
        "errors": errors,
        "coverage": {
            "assignments": len(assignments),
            "primary": len(primary),
            "validRetests": valid_retests,
            "requiredRetests": required_retests,
        },
        "engines": engines,
        "comparison": {
            "baselineEngine": baseline,
            "candidateEngine": candidate,
            "cases": len(comparisons),
            "candidatePreferred": candidate_preferred,
            "candidatePreferredRate": round(candidate_preferred / len(comparisons), 4)
            if comparisons
            else 0.0,
        },
        "automaticMetrics": {
            "reportedSeparately": True,
            "includedInManualScore": False,
        },
    }


def main() -> None:
    repository_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Prepare or validate a blinded quality review")
    subparsers = parser.add_subparsers(dest="command", required=True)
    prepare = subparsers.add_parser("prepare")
    prepare.add_argument("--dataset", type=Path, required=True)
    prepare.add_argument("--output-root", type=Path, required=True)
    prepare.add_argument("--baseline-engine", default="preview-v3")
    prepare.add_argument("--candidate-engine", required=True)
    prepare.add_argument("--seed", type=int, default=20260817)
    validate = subparsers.add_parser("validate")
    validate.add_argument("--scorecard", type=Path, required=True)
    validate.add_argument("--manifest", type=Path, required=True)
    validate.add_argument(
        "--thresholds",
        type=Path,
        default=repository_root / "benchmarks" / "quality-thresholds.yml",
    )
    validate.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.command == "prepare":
        payload = prepare_review(
            args.dataset.resolve(),
            args.output_root.resolve(),
            args.baseline_engine,
            args.candidate_engine,
            args.seed,
        )
        print(json.dumps({"assignments": len(payload["assignments"])}, indent=2))
        return
    payload = validate_review(
        args.scorecard.resolve(),
        args.manifest.resolve(),
        args.thresholds.resolve(),
    )
    if args.output:
        write_json(args.output.resolve(), payload)
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    if not payload["ready"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
