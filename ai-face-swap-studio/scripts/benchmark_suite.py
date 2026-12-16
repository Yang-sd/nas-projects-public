#!/usr/bin/env python3

from __future__ import annotations

import argparse
import csv
import fnmatch
import hashlib
import json
import random
import shlex
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from backend.app.config import get_settings
from backend.app.engine_catalog import engine_provenance

if __package__:
    from .benchmark_engine import file_sha256, mode_for_engine, percentile, run_benchmark
    from .validate_benchmark_dataset import validate_dataset
else:
    from benchmark_engine import file_sha256, mode_for_engine, percentile, run_benchmark
    from validate_benchmark_dataset import validate_dataset


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def repository_value(command: list[str], fallback: str) -> str:
    try:
        return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return fallback


def configuration_hash(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def display_path(path: Path, repository_root: Path) -> str:
    try:
        return str(path.resolve().relative_to(repository_root.resolve()))
    except ValueError:
        return str(path.resolve())


def load_records(path: Path) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    if not path.is_file():
        return records
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        records[str(record["key"])] = record
    return records


def append_record(jsonl_path: Path, csv_path: Path, record: dict[str, Any]) -> None:
    with jsonl_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    fields = [
        "key",
        "suiteRunId",
        "caseId",
        "engineVersion",
        "successCount",
        "failureCount",
        "p50Ms",
        "p95Ms",
        "peakRssBytes",
        "report",
        "error",
        "failureCodes",
    ]
    write_header = not csv_path.exists() or csv_path.stat().st_size == 0
    with csv_path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        if write_header:
            writer.writeheader()
        row = {field: record.get(field) for field in fields}
        row["failureCodes"] = json.dumps(record.get("failureCodes", {}), sort_keys=True)
        writer.writerow(row)


def selected_cases(
    cases: list[dict[str, Any]],
    patterns: list[str],
    tags: list[str],
    shuffle_seed: int,
    limit: int | None,
) -> list[dict[str, Any]]:
    selected = [case for case in cases if case.get("mediaType") == "image"]
    if patterns:
        selected = [
            case
            for case in selected
            if any(fnmatch.fnmatch(str(case.get("id", "")), pattern) for pattern in patterns)
        ]
    if tags:
        required = set(tags)
        selected = [
            case for case in selected if required.issubset(set(case.get("difficultyTags", [])))
        ]
    random.Random(shuffle_seed).shuffle(selected)
    return selected[:limit] if limit is not None else selected


def suite_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    engines: dict[str, dict[str, Any]] = {}
    for engine in sorted({str(record["engineVersion"]) for record in records}):
        engine_records = [record for record in records if record["engineVersion"] == engine]
        successful = [record for record in engine_records if int(record.get("successCount", 0)) > 0]
        p50_values = [float(record["p50Ms"]) for record in successful]
        p95_values = [float(record["p95Ms"]) for record in successful]
        failures = sum(int(record.get("failureCount", 0)) for record in engine_records)
        attempts = sum(
            int(record.get("successCount", 0)) + int(record.get("failureCount", 0))
            for record in engine_records
        )
        failure_codes: Counter[str] = Counter()
        for record in engine_records:
            values = record.get("failureCodes")
            if isinstance(values, dict):
                failure_codes.update({str(key): int(value) for key, value in values.items()})
        engines[engine] = {
            "cases": len(engine_records),
            "successfulCases": len(successful),
            "failedCases": len(engine_records) - len(successful),
            "caseP50Ms": round(percentile(p50_values, 0.5), 3),
            "caseP95Ms": round(percentile(p95_values, 0.95), 3),
            "worstP95Ms": round(max(p95_values, default=0), 3),
            "peakRssBytes": max(
                (int(record.get("peakRssBytes", 0)) for record in successful),
                default=0,
            ),
            "failureRate": round(failures / attempts, 4) if attempts else 0.0,
            "failureCodes": dict(sorted(failure_codes.items())),
        }
    return {"records": len(records), "engines": engines}


def run_suite(args: argparse.Namespace) -> dict[str, Any]:
    repository_root = Path(__file__).resolve().parents[1]
    dataset_path = args.dataset.expanduser().resolve()
    validation = validate_dataset(
        dataset_path,
        repository_root,
        minimum_images=args.minimum_images,
        minimum_motion=args.minimum_motion,
    )
    if not validation["valid"]:
        raise RuntimeError("dataset_invalid:" + ",".join(validation["errors"]))
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    cases = selected_cases(
        dataset["cases"],
        args.case,
        args.tag,
        args.shuffle_seed,
        args.limit,
    )
    if not cases:
        raise RuntimeError("no_benchmark_cases_selected")
    engines = args.engine_version or ["preview-v3"]
    provenances = {
        engine: engine_provenance(mode_for_engine(engine))
        for engine in engines
    }
    if args.provider:
        mismatched = [
            engine
            for engine, provenance in provenances.items()
            if provenance["provider"] != args.provider
        ]
        if mismatched:
            raise RuntimeError("provider_mismatch:" + ",".join(mismatched))

    configuration = {
        "datasetSha256": file_sha256(dataset_path),
        "engines": engines,
        "providers": {engine: value["provider"] for engine, value in provenances.items()},
        "caseIds": [case["id"] for case in cases],
        "tags": args.tag,
        "patterns": args.case,
        "runs": args.runs,
        "warmups": args.warmups,
        "processMaxSide": args.process_max_side,
        "strength": args.strength,
        "blend": args.blend,
        "shuffleSeed": args.shuffle_seed,
    }
    config_hash = configuration_hash(configuration)
    suite_run_id = args.run_id or str(uuid4())
    suite_root = (args.output_root / suite_run_id).resolve()
    manifest_path = suite_root / "experiment-manifest.json"
    records_path = suite_root / "records.jsonl"
    csv_path = suite_root / "records.csv"
    if suite_root.exists() and not args.resume:
        raise RuntimeError(f"suite_run_exists:{suite_run_id}")
    suite_root.mkdir(parents=True, exist_ok=True)
    if manifest_path.is_file():
        existing_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if existing_manifest.get("configurationHash") != config_hash:
            raise RuntimeError("resume_configuration_mismatch")
    else:
        write_json(
            manifest_path,
            {
                "schemaVersion": 1,
                "suiteRunId": suite_run_id,
                "createdAt": datetime.now(UTC).isoformat(),
                "configurationHash": config_hash,
                "configuration": configuration,
                "dataset": {
                    "path": display_path(dataset_path, repository_root),
                    "name": dataset.get("name"),
                    "summary": dataset.get("summary"),
                },
                "provenance": provenances,
                "repository": {
                    "commit": repository_value(["git", "rev-parse", "HEAD"], "unknown"),
                    "dirty": bool(repository_value(["git", "status", "--porcelain"], "")),
                },
                "reproduceCommand": shlex.join([sys.executable, *sys.argv]),
            },
        )

    existing = load_records(records_path)
    if args.dry_run:
        return {
            "suiteRunId": suite_run_id,
            "dryRun": True,
            "selectedCases": [case["id"] for case in cases],
            "engines": engines,
            "skipped": len(existing),
        }

    for engine in engines:
        for case in cases:
            key = f"{engine}:{case['id']}"
            previous = existing.get(key)
            if previous and (not args.retry_failed or int(previous.get("successCount", 0)) > 0):
                continue
            source = (repository_root / case["source"]["path"]).resolve()
            face = (repository_root / case["face"]["path"]).resolve()
            output = suite_root / "artifacts" / engine / f"{case['id']}.png"
            report_path = suite_root / "reports" / engine / f"{case['id']}.json"
            try:
                report = run_benchmark(
                    source,
                    face,
                    engine,
                    args.runs,
                    args.warmups,
                    output,
                    args.process_max_side,
                    case,
                    {"strength": args.strength, "blend": args.blend},
                )
                write_json(report_path, report)
                summary = report["summary"]
                failure_codes = Counter(
                    str(item["error"]["code"])
                    for item in report["iterations"]
                    if item.get("error")
                )
                record = {
                    "key": key,
                    "suiteRunId": suite_run_id,
                    "caseId": case["id"],
                    "engineVersion": engine,
                    "successCount": summary["successCount"],
                    "failureCount": summary["failureCount"],
                    "p50Ms": summary["totalMs"]["p50"],
                    "p95Ms": summary["totalMs"]["p95"],
                    "peakRssBytes": summary["peakRssBytes"]["max"],
                    "report": str(report_path.relative_to(suite_root)),
                    "error": failure_codes.most_common(1)[0][0] if failure_codes else None,
                    "failureCodes": dict(sorted(failure_codes.items())),
                }
            except Exception as exc:
                record = {
                    "key": key,
                    "suiteRunId": suite_run_id,
                    "caseId": case["id"],
                    "engineVersion": engine,
                    "successCount": 0,
                    "failureCount": args.runs,
                    "p50Ms": 0,
                    "p95Ms": 0,
                    "peakRssBytes": 0,
                    "report": None,
                    "error": f"{type(exc).__name__}:{exc}",
                    "failureCodes": {f"{type(exc).__name__}:{exc}": args.runs},
                }
            append_record(records_path, csv_path, record)
            existing[key] = record
            write_json(
                suite_root / "summary.json",
                {
                    "schemaVersion": 1,
                    "suiteRunId": suite_run_id,
                    "updatedAt": datetime.now(UTC).isoformat(),
                    "summary": suite_summary(list(existing.values())),
                },
            )
    return {
        "suiteRunId": suite_run_id,
        "root": str(suite_root),
        "summary": suite_summary(list(existing.values())),
    }


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Run a resumable benchmark dataset suite")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument(
        "--engine-version",
        action="append",
        choices=["preview-v3", "landmark-preview-v1", "high-quality-v1"],
    )
    parser.add_argument("--provider")
    parser.add_argument("--case", action="append", default=[])
    parser.add_argument("--tag", action="append", default=[])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--process-max-side", type=int, default=2048)
    parser.add_argument("--strength", type=int, default=88)
    parser.add_argument("--blend", type=int, default=72)
    parser.add_argument("--shuffle-seed", type=int, default=20260809)
    parser.add_argument("--minimum-images", type=int, default=80)
    parser.add_argument("--minimum-motion", type=int, default=8)
    parser.add_argument("--run-id")
    parser.add_argument(
        "--output-root",
        type=Path,
        default=settings.resolved_benchmark_root / "suites",
    )
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.runs < 1 or args.warmups < 0:
        raise SystemExit("runs must be positive and warmups cannot be negative")
    result = run_suite(args)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
