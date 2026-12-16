#!/usr/bin/env python3

from __future__ import annotations

import argparse
import gc
import json
import platform
import statistics
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

from sqlalchemy import text

from backend.app.config import get_settings
from backend.app.database import SessionLocal, database_pool_snapshot
from worker.app.engine_runtime import (
    clear_engine_sessions,
    engine_session_cache,
    resolve_image_engine,
)
from worker.app.telemetry import resource_snapshot

if __package__:
    from .benchmark_device_matrix import thermal_snapshot
else:
    from benchmark_device_matrix import thermal_snapshot


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def directory_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def linear_slope(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    x_mean = (len(values) - 1) / 2
    y_mean = statistics.fmean(values)
    numerator = sum((index - x_mean) * (value - y_mean) for index, value in enumerate(values))
    denominator = sum((index - x_mean) ** 2 for index in range(len(values)))
    return numerator / denominator if denominator else 0.0


def thermal_warning(snapshot: dict[str, Any]) -> bool:
    text_value = json.dumps(snapshot, ensure_ascii=False).lower()
    warning_terms = ("speed_limit = 0", "scheduler limit = 0", "thermal level: 100")
    return any(term in text_value for term in warning_terms)


def checkpoint(index: int, workspace: Path) -> dict[str, Any]:
    with SessionLocal() as session:
        session.execute(text("SELECT 1")).scalar_one()
    return {
        "operation": index,
        "resource": resource_snapshot(),
        "engineSessionCache": engine_session_cache(),
        "databasePool": database_pool_snapshot(),
        "workspaceBytes": directory_bytes(workspace),
    }


def run_stability(args: argparse.Namespace) -> dict[str, Any]:
    sources = sorted(path.expanduser().resolve() for path in args.source)
    face = args.face.expanduser().resolve()
    missing = [str(path) for path in [*sources, face] if not path.is_file()]
    if missing:
        raise RuntimeError("stability_inputs_missing:" + ",".join(missing))

    workspace = args.output_root.expanduser().resolve() / "work"
    workspace.mkdir(parents=True, exist_ok=True)
    for existing in workspace.iterdir():
        if existing.is_file() and existing.name.startswith("operation-"):
            existing.unlink()

    clear_engine_sessions()
    before = {
        "resource": resource_snapshot(),
        "engineSessionCache": engine_session_cache(),
        "databasePool": database_pool_snapshot(),
        "workspaceBytes": directory_bytes(workspace),
        "thermal": thermal_snapshot(),
    }
    checkpoints = [checkpoint(0, workspace)]
    operations: list[dict[str, Any]] = []
    formats = ("png", "jpeg", "webp")
    started = perf_counter()

    for index in range(1, args.operations + 1):
        source = sources[(index - 1) % len(sources)]
        output_format = formats[(index - 1) % len(formats)]
        output = workspace / f"operation-{index:04d}.{output_format}"
        injection = (
            "cancel" if index == args.cancel_at else "failure" if index == args.failure_at else None
        )
        selected_source = workspace / "missing-source.jpg" if injection == "failure" else source
        stage = "startup"
        operation_started = perf_counter()
        error: str | None = None
        output_bytes = 0

        def progress(
            next_stage: str,
            _progress: int,
            current_injection: str | None = injection,
        ) -> None:
            nonlocal stage
            stage = next_stage
            if current_injection == "cancel" and next_stage in {"blending", "saving"}:
                raise RuntimeError("task_cancelled")

        try:
            runner = resolve_image_engine(args.engine_version, get_settings())
            runner(
                selected_source,
                face,
                output,
                {},
                {
                    "processMaxSide": args.process_max_side[
                        (index - 1) % len(args.process_max_side)
                    ],
                    "outputFormat": output_format,
                    "strength": 76 + index % 19,
                    "blend": 58 + index % 23,
                    "watermark": False,
                },
                progress,
            )
            output_bytes = output.stat().st_size
        except Exception as exc:
            error = f"{type(exc).__name__}:{exc}"
        finally:
            output.unlink(missing_ok=True)

        expected_error = injection is not None and error is not None
        operations.append(
            {
                "index": index,
                "source": source.name,
                "format": output_format,
                "processMaxSide": args.process_max_side[(index - 1) % len(args.process_max_side)],
                "injection": injection,
                "success": error is None,
                "expectedError": expected_error,
                "error": error,
                "lastStage": stage,
                "durationMs": round((perf_counter() - operation_started) * 1000, 3),
                "outputBytesBeforeCleanup": output_bytes,
                "outputExistsAfterCleanup": output.exists(),
            }
        )
        if index % args.snapshot_every == 0 or index == args.operations:
            gc.collect()
            checkpoints.append(checkpoint(index, workspace))

    cache_before_clear = engine_session_cache()
    clear_engine_sessions()
    gc.collect()
    after = {
        "resource": resource_snapshot(),
        "engineSessionCache": engine_session_cache(),
        "databasePool": database_pool_snapshot(),
        "workspaceBytes": directory_bytes(workspace),
        "thermal": thermal_snapshot(),
    }
    workspace.rmdir()

    rss_values = [float(item["resource"]["processRssBytes"]) for item in checkpoints]
    tail_rss = rss_values[max(1, len(rss_values) // 2) :]
    steady_checkpoint = checkpoints[1] if len(checkpoints) > 1 else checkpoints[0]
    fd_before = before["resource"].get("processFileDescriptors")
    fd_after = after["resource"].get("processFileDescriptors")
    expected_injections = {value for value in (args.cancel_at, args.failure_at) if value}
    unexpected = [
        item
        for item in operations
        if (item["index"] in expected_injections) != bool(item["expectedError"])
        or item["outputExistsAfterCleanup"]
    ]
    rss_growth = int(after["resource"]["processRssBytes"]) - int(
        before["resource"]["processRssBytes"]
    )
    steady_rss_growth = int(after["resource"]["processRssBytes"]) - int(
        steady_checkpoint["resource"]["processRssBytes"]
    )
    checks = {
        "allOperationsAccountedFor": len(operations) == args.operations,
        "injectionsObserved": not unexpected,
        "workspaceReturnedToBaseline": after["workspaceBytes"] == before["workspaceBytes"],
        "steadyStateRssGrowthWithin128MiB": steady_rss_growth <= 128 * 1024 * 1024,
        "tailRssSlopeWithin16MiBPerCheckpoint": linear_slope(tail_rss) <= 16 * 1024 * 1024,
        "fileDescriptorsStable": (
            True if fd_before is None or fd_after is None else int(fd_after) - int(fd_before) <= 2
        ),
        "databaseConnectionsReturned": (after["databasePool"].get("checkedOut") or 0) == 0,
        "threadCountStable": int(after["resource"]["processThreads"])
        - int(steady_checkpoint["resource"]["processThreads"])
        <= 2,
        "singleModelSessionLoaded": cache_before_clear["misses"] <= 1
        and cache_before_clear["currentSize"] <= 1,
        "modelSessionReleased": after["engineSessionCache"]["currentSize"] == 0,
        "noThermalWarning": not thermal_warning(before["thermal"])
        and not thermal_warning(after["thermal"]),
    }
    normal = [item for item in operations if item["injection"] is None]
    durations = [float(item["durationMs"]) for item in normal if item["success"]]
    return {
        "schemaVersion": 1,
        "reportType": "long_run_image_stability",
        "generatedAt": datetime.now(UTC).isoformat(),
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "configuration": {
            "operations": args.operations,
            "snapshotEvery": args.snapshot_every,
            "engineVersion": args.engine_version,
            "processMaxSide": args.process_max_side,
            "sourceCount": len(sources),
            "cancelAt": args.cancel_at,
            "failureAt": args.failure_at,
        },
        "before": before,
        "checkpoints": checkpoints,
        "after": after,
        "operations": operations,
        "summary": {
            "elapsedSeconds": round(perf_counter() - started, 3),
            "successful": sum(item["success"] for item in operations),
            "expectedFailures": sum(item["expectedError"] for item in operations),
            "unexpected": len(unexpected),
            "rssGrowthBytes": rss_growth,
            "steadyStateRssGrowthBytes": steady_rss_growth,
            "tailRssSlopeBytesPerCheckpoint": round(linear_slope(tail_rss), 3),
            "durationMs": {
                "mean": round(statistics.fmean(durations), 3) if durations else 0,
                "max": round(max(durations), 3) if durations else 0,
            },
            "engineSessionCacheBeforeClear": cache_before_clear,
            "checks": checks,
            "passed": all(checks.values()),
        },
        "limitations": [
            "This image run does not satisfy the separate 30-minute short-video gate.",
            "OS thermal telemetry is limited to the signals exposed by pmset on this host.",
            "Injected cancellation and missing-input failure are deterministic engineering probes.",
        ],
    }


def main() -> None:
    repository_root = Path(__file__).resolve().parents[1]
    dataset_root = (
        repository_root
        / "storage/data/benchmarks/datasets/public-domain-v1-expanded/originals"
    )
    parser = argparse.ArgumentParser(description="Run the long-duration image stability matrix")
    parser.add_argument("--source", action="append", type=Path)
    parser.add_argument("--face", type=Path, default=dataset_root / "barack-obama.jpg")
    parser.add_argument("--operations", type=int, default=100)
    parser.add_argument("--snapshot-every", type=int, default=10)
    parser.add_argument(
        "--engine-version",
        choices=["preview-v3", "landmark-preview-v1"],
        default="landmark-preview-v1",
    )
    parser.add_argument("--process-max-side", action="append", type=int)
    parser.add_argument("--cancel-at", type=int, default=37)
    parser.add_argument("--failure-at", type=int, default=73)
    parser.add_argument(
        "--output-root",
        type=Path,
        default=repository_root / "storage/data/benchmarks/long-run-stability",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=repository_root / "storage/data/benchmarks/long-run-stability.json",
    )
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    args.source = args.source or sorted(dataset_root.glob("*.jpg"))
    args.process_max_side = args.process_max_side or [1024, 2048]
    if args.operations < 1 or args.snapshot_every < 1:
        parser.error("operations and snapshot-every must be positive")
    if any(
        value and not 1 <= value <= args.operations
        for value in (args.cancel_at, args.failure_at)
    ):
        parser.error("injection points must be within the operation range")
    if args.report.exists() and not args.force:
        parser.error(f"report already exists: {args.report}")
    payload = run_stability(args)
    write_json(args.report.expanduser().resolve(), payload)
    print(json.dumps({"report": str(args.report), "summary": payload["summary"]}, indent=2))


if __name__ == "__main__":
    main()
