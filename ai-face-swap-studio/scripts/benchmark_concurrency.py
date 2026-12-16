#!/usr/bin/env python3

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any
from uuid import uuid4

from backend.app.config import get_settings
from worker.app.engine_runtime import (
    clear_engine_sessions,
    engine_session_cache,
    resolve_image_engine,
)

if __package__:
    from .benchmark_engine import ResourceSampler, percentile
else:
    from benchmark_engine import ResourceSampler, percentile


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_concurrency_row(
    concurrency: int,
    sources: list[Path],
    face: Path,
    workspace: Path,
    process_max_side: int,
) -> dict[str, Any]:
    clear_engine_sessions()
    resolve_image_engine("landmark-preview-v1", get_settings())
    submitted_at = perf_counter()
    sampler = ResourceSampler()
    sampler.start()

    def run_one(index: int, source: Path) -> dict[str, Any]:
        started = perf_counter()
        output = workspace / f"concurrency-{concurrency}-{index}-{uuid4().hex[:8]}.jpg"
        error = None
        output_bytes = 0
        try:
            runner = resolve_image_engine("landmark-preview-v1", get_settings())
            runner(
                source,
                face,
                output,
                {},
                {
                    "processMaxSide": process_max_side,
                    "outputFormat": "jpeg",
                    "strength": 82 + index % 5,
                    "blend": 66 + index % 7,
                    "watermark": False,
                },
                lambda _stage, _progress: None,
            )
            output_bytes = output.stat().st_size
        except Exception as exc:
            error = f"{type(exc).__name__}:{exc}"
        finally:
            output.unlink(missing_ok=True)
        finished = perf_counter()
        return {
            "index": index,
            "source": source.name,
            "queueMs": round((started - submitted_at) * 1000, 3),
            "serviceMs": round((finished - started) * 1000, 3),
            "success": error is None,
            "error": error,
            "outputBytes": output_bytes,
        }

    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        iterations = list(executor.map(lambda item: run_one(*item), enumerate(sources)))
    wall_ms = (perf_counter() - submitted_at) * 1000
    resources = sampler.stop()
    successful = [item for item in iterations if item["success"]]
    services = [float(item["serviceMs"]) for item in successful]
    queues = [float(item["queueMs"]) for item in successful]
    cache = engine_session_cache()
    return {
        "concurrency": concurrency,
        "tasks": len(iterations),
        "successCount": len(successful),
        "failureCount": len(iterations) - len(successful),
        "wallMs": round(wall_ms, 3),
        "throughputPerSecond": round(len(successful) / max(wall_ms / 1000, 0.000001), 4),
        "serviceP50Ms": round(percentile(services, 0.5), 3),
        "serviceP95Ms": round(percentile(services, 0.95), 3),
        "queueP50Ms": round(percentile(queues, 0.5), 3),
        "queueP95Ms": round(percentile(queues, 0.95), 3),
        "peakRssBytes": resources["peakRssBytes"],
        "resources": resources,
        "engineSessionCache": cache,
        "iterations": iterations,
    }


def run_cache_row(source: Path, face: Path, workspace: Path, copies: int) -> dict[str, Any]:
    clear_engine_sessions()
    generated = workspace / "cache-source.jpg"
    resolve_image_engine("landmark-preview-v1", get_settings())(
        source,
        face,
        generated,
        {},
        {
            "processMaxSide": 1024,
            "outputFormat": "jpeg",
            "strength": 82,
            "blend": 68,
            "watermark": False,
        },
        lambda _stage, _progress: None,
    )
    expected_hash = sha256(generated)
    durations = []
    hashes = []
    for index in range(copies):
        destination = workspace / f"cache-copy-{index}.jpg"
        started = perf_counter()
        shutil.copy2(generated, destination)
        hashes.append(sha256(destination))
        durations.append((perf_counter() - started) * 1000)
        destination.unlink()
    size_bytes = generated.stat().st_size
    generated.unlink()
    return {
        "copies": copies,
        "sourceBytes": size_bytes,
        "copyP50Ms": round(percentile(durations, 0.5), 3),
        "copyP95Ms": round(percentile(durations, 0.95), 3),
        "hashVerified": all(value == expected_hash for value in hashes),
    }


def run_isolated_row(
    concurrency: int,
    sources: list[Path],
    face: Path,
    output_root: Path,
    process_max_side: int,
) -> dict[str, Any]:
    row_root = output_root / f"concurrency-{concurrency}"
    row_report = row_root / "row.json"
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--single-concurrency",
        str(concurrency),
        "--face",
        str(face),
        "--process-max-side",
        str(process_max_side),
        "--output-root",
        str(row_root),
        "--row-report",
        str(row_report),
    ]
    for source in sources:
        command.extend(["--source", str(source)])
    completed = subprocess.run(command, capture_output=True, text=True)
    if completed.returncode == 0 and row_report.is_file():
        row = json.loads(row_report.read_text(encoding="utf-8"))
        row["processExitCode"] = 0
        return row
    return {
        "concurrency": concurrency,
        "tasks": len(sources),
        "successCount": 0,
        "failureCount": len(sources),
        "wallMs": 0,
        "throughputPerSecond": 0,
        "serviceP50Ms": 0,
        "serviceP95Ms": 0,
        "queueP50Ms": 0,
        "queueP95Ms": 0,
        "peakRssBytes": 0,
        "resources": {},
        "engineSessionCache": {},
        "iterations": [],
        "processExitCode": completed.returncode,
        "processStderr": completed.stderr[-2000:],
    }


def run_matrix(args: argparse.Namespace) -> dict[str, Any]:
    sources = [path.expanduser().resolve() for path in args.source]
    face = args.face.expanduser().resolve()
    missing = [str(path) for path in [*sources, face] if not path.is_file()]
    if missing:
        raise RuntimeError("concurrency_inputs_missing:" + ",".join(missing))
    output_root = args.output_root.expanduser().resolve()
    workspace = output_root / "work"
    workspace.mkdir(parents=True, exist_ok=True)
    rows = [
        run_isolated_row(value, sources, face, output_root, args.process_max_side)
        for value in args.concurrency
    ]
    cache = run_cache_row(sources[0], face, workspace, args.cache_copies)
    clear_engine_sessions()
    gc.collect()
    workspace.rmdir()
    baseline = next(row for row in rows if row["concurrency"] == 1)
    for row in rows:
        row["throughputGainVs1"] = round(
            row["throughputPerSecond"] / baseline["throughputPerSecond"] - 1,
            4,
        )
        row["serviceP95ChangeVs1"] = round(
            row["serviceP95Ms"] / baseline["serviceP95Ms"] - 1,
            4,
        )
    recommended = max(
        (
            row["concurrency"]
            for row in rows
            if row["failureCount"] == 0
            and row["throughputGainVs1"] >= (0.0 if row["concurrency"] == 1 else 0.1)
            and row["peakRssBytes"] <= args.maximum_rss_bytes
        ),
        default=1,
    )
    return {
        "schemaVersion": 1,
        "reportType": "concurrency_queue_cache",
        "generatedAt": datetime.now(UTC).isoformat(),
        "configuration": {
            "concurrency": args.concurrency,
            "tasksPerRow": len(sources),
            "processMaxSide": args.process_max_side,
            "maximumRssBytes": args.maximum_rss_bytes,
            "cacheCopies": args.cache_copies,
        },
        "rows": rows,
        "cache": cache,
        "summary": {
            "recommendedConcurrencyLimit": recommended,
            "queuePolicy": "priority_with_30_second_aging",
            "cacheSpeedupVsConcurrency1P50": round(
                baseline["serviceP50Ms"] / max(cache["copyP50Ms"], 0.001), 2
            ),
            "allRowsSuccessful": all(row["failureCount"] == 0 for row in rows),
            "cacheHashVerified": cache["hashVerified"],
        },
        "limitations": [
            "Threaded rows share one detector session and model in a single Worker process.",
            "The production Worker remains at concurrency 1 until the selected limit is applied.",
            "Different licensed high-quality models are unavailable, so cross-model switching "
            "is not proven.",
        ],
    }


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    dataset = root / "storage/data/benchmarks/datasets/public-domain-v1-expanded/originals"
    parser = argparse.ArgumentParser(description="Benchmark concurrency, queue and cache behavior")
    parser.add_argument("--source", action="append", type=Path)
    parser.add_argument("--face", type=Path, default=dataset / "barack-obama.jpg")
    parser.add_argument("--concurrency", action="append", type=int)
    parser.add_argument("--process-max-side", type=int, default=1024)
    parser.add_argument("--cache-copies", type=int, default=10)
    parser.add_argument("--maximum-rss-bytes", type=int, default=3_758_096_384)
    parser.add_argument("--single-concurrency", type=int)
    parser.add_argument("--row-report", type=Path)
    parser.add_argument(
        "--output-root",
        type=Path,
        default=root / "storage/data/benchmarks/concurrency-matrix",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=root / "storage/data/benchmarks/concurrency-matrix.json",
    )
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    args.source = args.source or sorted(dataset.glob("*.jpg"))[:6]
    args.concurrency = args.concurrency or [1, 2, 3]
    if args.single_concurrency:
        if args.row_report is None:
            parser.error("--row-report is required with --single-concurrency")
        child_workspace = args.output_root.expanduser().resolve() / "work"
        child_workspace.mkdir(parents=True, exist_ok=True)
        row = run_concurrency_row(
            args.single_concurrency,
            [path.expanduser().resolve() for path in args.source],
            args.face.expanduser().resolve(),
            child_workspace,
            args.process_max_side,
        )
        child_workspace.rmdir()
        write_json(args.row_report.expanduser().resolve(), row)
        print(json.dumps({"row": str(args.row_report), "concurrency": args.single_concurrency}))
        return
    if sorted(set(args.concurrency)) != [1, 2, 3]:
        parser.error("concurrency matrix must contain 1, 2 and 3 exactly")
    if args.report.exists() and not args.force:
        parser.error(f"report already exists: {args.report}")
    payload = run_matrix(args)
    write_json(args.report.expanduser().resolve(), payload)
    print(json.dumps({"report": str(args.report), "summary": payload["summary"]}, indent=2))


if __name__ == "__main__":
    main()
