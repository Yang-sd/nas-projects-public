#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import platform
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from PIL import Image, ImageOps

if __package__:
    from .benchmark_engine import file_sha256, run_benchmark
else:
    from benchmark_engine import file_sha256, run_benchmark


DEFAULT_SINGLE_CASE = "barack-obama-baseline-to-joe-biden"
DEFAULT_MULTI_CASE = "barack-obama-multi-face-to-joe-biden"


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def normalized_input(source: Path, destination: Path, max_side: int) -> dict[str, Any]:
    if max_side < 64:
        raise ValueError("max_side_too_small")
    with Image.open(source) as opened:
        image = ImageOps.exif_transpose(opened).convert("RGB")
        original_size = image.size
        scale = max_side / max(image.size)
        size = (
            max(1, round(image.width * scale)),
            max(1, round(image.height * scale)),
        )
        image = image.resize(size, Image.Resampling.LANCZOS)
        destination.parent.mkdir(parents=True, exist_ok=True)
        image.save(destination, format="JPEG", quality=94, optimize=True, progressive=True)
    return {
        "source": str(source),
        "sourceSha256": file_sha256(source),
        "path": str(destination),
        "sha256": file_sha256(destination),
        "originalSize": list(original_size),
        "normalizedSize": list(size),
        "requestedMaxSide": max_side,
        "upscaled": scale > 1,
    }


def thermal_snapshot() -> dict[str, Any]:
    if platform.system() != "Darwin":
        return {"available": False, "reason": "pmset_not_available"}
    try:
        process = subprocess.run(
            ["pmset", "-g", "therm"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        return {"available": False, "reason": type(exc).__name__}
    lines = [line.strip() for line in process.stdout.splitlines() if line.strip()]
    return {"available": True, "messages": lines}


def target_name(device_profile: str, max_side: int) -> str | None:
    if device_profile == "m1-max":
        return "m1MaxImage4kWarm" if max_side > 2048 else "m1MaxImage2kWarm"
    if device_profile == "nas-cpu" and max_side <= 2048:
        return "nasImage2kWarm"
    return None


def performance_gate(
    report: dict[str, Any],
    target: dict[str, Any] | None,
) -> dict[str, Any]:
    summary = report["summary"]
    runs = int(summary["runs"])
    failures = int(summary["failureCount"])
    observed = {
        "p95Ms": float(summary["totalMs"]["p95"]),
        "peakRssBytes": int(summary["peakRssBytes"]["max"]),
        "failureRate": round(failures / runs, 4) if runs else 1.0,
    }
    if target is None:
        return {"status": "not_evaluated", "observed": observed, "checks": {}}
    passing = target.get("pass") if isinstance(target.get("pass"), dict) else {}
    checks: dict[str, bool] = {}
    if "p95MsMax" in passing:
        checks["p95Ms"] = observed["p95Ms"] <= float(passing["p95MsMax"])
    if "peakRssBytesMax" in passing:
        checks["peakRssBytes"] = observed["peakRssBytes"] <= int(
            passing["peakRssBytesMax"]
        )
    if "failureRateMax" in passing:
        checks["failureRate"] = observed["failureRate"] <= float(
            passing["failureRateMax"]
        )
    return {
        "status": "passed" if checks and all(checks.values()) else "failed",
        "observed": observed,
        "checks": checks,
    }


def find_case(dataset: dict[str, Any], case_id: str) -> dict[str, Any]:
    for item in dataset.get("cases", []):
        if item.get("id") == case_id:
            return item
    raise ValueError(f"dataset_case_not_found:{case_id}")


def run_matrix(args: argparse.Namespace) -> dict[str, Any]:
    repository_root = Path(__file__).resolve().parents[1]
    dataset_path = args.dataset.expanduser().resolve()
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    budget_path = args.budget.expanduser().resolve()
    budget = yaml.safe_load(budget_path.read_text(encoding="utf-8"))
    targets = budget.get("targets") if isinstance(budget.get("targets"), dict) else {}
    cases = {
        "single": find_case(dataset, args.single_case),
        "multi": find_case(dataset, args.multi_case),
    }
    output_root = args.output_root.expanduser().resolve()
    report_path = args.report.expanduser().resolve()
    if report_path.exists() and not args.force:
        raise RuntimeError(f"matrix_report_exists:{report_path}")

    started_thermal = thermal_snapshot()
    rows = []
    for workload, case in cases.items():
        original_source = (repository_root / str(case["source"]["path"])).resolve()
        face = (repository_root / str(case["face"]["path"])).resolve()
        for max_side in args.size:
            source = output_root / "inputs" / workload / f"{max_side}.jpg"
            input_record = normalized_input(original_source, source, max_side)
            for engine in args.engine_version:
                output = output_root / "artifacts" / engine / workload / f"{max_side}.png"
                derived_case = {
                    **case,
                    "id": f"{case['id']}@{max_side}",
                    "benchmarkTransform": input_record,
                }
                try:
                    run = run_benchmark(
                        source,
                        face,
                        engine,
                        args.runs,
                        args.warmups,
                        output,
                        max_side,
                        derived_case,
                        {"targetFaceIndices": "all"} if workload == "multi" else None,
                    )
                    selected_target = target_name(args.device_profile, max_side)
                    gate = performance_gate(run, targets.get(selected_target))
                    error = None
                except Exception as exc:
                    run = None
                    selected_target = target_name(args.device_profile, max_side)
                    gate = {"status": "failed", "observed": {}, "checks": {}}
                    error = f"{type(exc).__name__}:{exc}"
                rows.append(
                    {
                        "workload": workload,
                        "requestedMaxSide": max_side,
                        "engineVersion": engine,
                        "target": selected_target,
                        "gate": gate,
                        "error": error,
                        "run": run,
                    }
                )

    payload = {
        "schemaVersion": 1,
        "reportType": "device_performance_matrix",
        "generatedAt": datetime.now(UTC).isoformat(),
        "deviceProfile": args.device_profile,
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "thermalBefore": started_thermal,
            "thermalAfter": thermal_snapshot(),
        },
        "dataset": {
            "path": str(dataset_path),
            "sha256": file_sha256(dataset_path),
            "singleCase": args.single_case,
            "multiCase": args.multi_case,
        },
        "budget": {"path": str(budget_path), "sha256": file_sha256(budget_path)},
        "configuration": {
            "engines": args.engine_version,
            "sizes": args.size,
            "runs": args.runs,
            "warmups": args.warmups,
        },
        "rows": rows,
        "summary": {
            "rows": len(rows),
            "passed": sum(row["gate"]["status"] == "passed" for row in rows),
            "failed": sum(row["gate"]["status"] == "failed" for row in rows),
            "notEvaluated": sum(
                row["gate"]["status"] == "not_evaluated" for row in rows
            ),
            "errors": sum(bool(row["error"]) for row in rows),
        },
        "limitations": [
            "Upscaled inputs measure processing cost, not additional source detail.",
            "This matrix does not prove cold-start, concurrency, long-run thermal stability, "
            "or quality.",
            "A device profile is a declared comparison target and does not identify the host "
            "by itself.",
        ],
    }
    write_json(report_path, payload)
    return payload


def main() -> None:
    repository_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Run the fixed image device performance matrix")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument(
        "--budget",
        type=Path,
        default=repository_root / "benchmarks" / "performance-budget.yml",
    )
    parser.add_argument("--single-case", default=DEFAULT_SINGLE_CASE)
    parser.add_argument("--multi-case", default=DEFAULT_MULTI_CASE)
    parser.add_argument(
        "--engine-version",
        action="append",
        choices=["preview-v3", "landmark-preview-v1", "high-quality-v1"],
    )
    parser.add_argument("--size", action="append", type=int)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--device-profile", choices=["m1-max", "nas-cpu"], required=True)
    parser.add_argument(
        "--output-root",
        type=Path,
        default=Path("storage/data/benchmarks/device-matrix"),
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=Path("storage/data/benchmarks/device-matrix.json"),
    )
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    args.engine_version = args.engine_version or ["preview-v3", "landmark-preview-v1"]
    args.size = args.size or [1024, 2048, 4096]
    if args.runs < 1 or args.warmups < 0 or any(size < 64 for size in args.size):
        parser.error("runs and sizes must be positive; warmups cannot be negative")
    payload = run_matrix(args)
    print(json.dumps({"report": str(args.report), "summary": payload["summary"]}, indent=2))


if __name__ == "__main__":
    main()
