#!/usr/bin/env python3

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import shlex
import statistics
import subprocess
import sys
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter, sleep
from typing import Any
from uuid import uuid4

import cv2
import psutil
from PIL import Image
from PIL import __version__ as pillow_version

from backend.app.config import get_settings
from backend.app.engine_catalog import engine_provenance
from worker.app.engine_runtime import resolve_image_engine


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def percentile(values: list[float], quantile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, round((len(ordered) - 1) * quantile))
    return ordered[index]


def repository_value(command: list[str], fallback: str) -> str:
    try:
        return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return fallback


def display_path(path: Path) -> str:
    resolved = path.resolve()
    try:
        return str(resolved.relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(resolved)


def mode_for_engine(engine_version: str) -> str:
    return {
        "preview-v3": "preview",
        "landmark-preview-v1": "landmark_preview",
        "high-quality-v1": "high_quality",
    }[engine_version]


def onnx_runtime_snapshot() -> dict[str, Any]:
    try:
        import onnxruntime  # type: ignore[import-not-found]
    except ImportError:
        return {"version": None, "availableProviders": []}
    return {
        "version": onnxruntime.__version__,
        "availableProviders": onnxruntime.get_available_providers(),
    }


@dataclass
class ResourceSampler:
    interval_seconds: float = 0.02

    def __post_init__(self) -> None:
        self.process = psutil.Process()
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.started_at = 0.0
        self.peak_rss_bytes = 0
        self.cpu_start = self.process.cpu_times()
        self.io_start = self._io_counters()

    def _io_counters(self) -> Any | None:
        try:
            return self.process.io_counters()
        except (AttributeError, psutil.Error):
            return None

    def _sample(self) -> None:
        while not self.stop_event.is_set():
            try:
                self.peak_rss_bytes = max(
                    self.peak_rss_bytes,
                    self.process.memory_info().rss,
                )
            except psutil.Error:
                return
            sleep(self.interval_seconds)

    def start(self) -> None:
        self.started_at = perf_counter()
        self.cpu_start = self.process.cpu_times()
        self.io_start = self._io_counters()
        self._sample_once()
        self.thread = threading.Thread(target=self._sample, daemon=True)
        self.thread.start()

    def _sample_once(self) -> None:
        try:
            self.peak_rss_bytes = max(self.peak_rss_bytes, self.process.memory_info().rss)
        except psutil.Error:
            pass

    def stop(self) -> dict[str, float | int | None]:
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=max(0.1, self.interval_seconds * 4))
        self._sample_once()
        wall_seconds = max(0.000001, perf_counter() - self.started_at)
        cpu_end = self.process.cpu_times()
        io_end = self._io_counters()
        user_seconds = max(0.0, cpu_end.user - self.cpu_start.user)
        system_seconds = max(0.0, cpu_end.system - self.cpu_start.system)
        read_bytes = None
        write_bytes = None
        if self.io_start is not None and io_end is not None:
            read_bytes = max(0, io_end.read_bytes - self.io_start.read_bytes)
            write_bytes = max(0, io_end.write_bytes - self.io_start.write_bytes)
        return {
            "peakRssBytes": self.peak_rss_bytes,
            "cpuUserMs": round(user_seconds * 1000, 3),
            "cpuSystemMs": round(system_seconds * 1000, 3),
            "cpuPercentOfOneCore": round((user_seconds + system_seconds) / wall_seconds * 100, 1),
            "readBytes": read_bytes,
            "writeBytes": write_bytes,
        }


def run_benchmark(
    source: Path,
    face: Path,
    engine_version: str,
    runs: int,
    warmups: int,
    output_path: Path,
    process_max_side: int,
    dataset_case: dict[str, Any] | None = None,
    engine_settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    runner = resolve_image_engine(engine_version, settings)
    run_id = str(uuid4())
    output_path.parent.mkdir(parents=True, exist_ok=True)
    run_settings = {
        "processMaxSide": process_max_side,
        "outputFormat": output_path.suffix.removeprefix(".") or "png",
        "strength": 88,
        "blend": 72,
        "watermark": False,
        **(engine_settings or {}),
    }
    measured: list[dict[str, Any]] = []
    total_iterations = warmups + runs
    for index in range(total_iterations):
        stage_started = perf_counter()
        current_stage = "startup"
        stage_values: dict[str, float] = {}

        def progress(stage: str, _: int, values: dict[str, float] = stage_values) -> None:
            nonlocal current_stage, stage_started
            now = perf_counter()
            values[current_stage] = values.get(current_stage, 0.0) + (
                now - stage_started
            ) * 1000
            current_stage = stage
            stage_started = now

        iteration_output = output_path.parent / (
            f"{output_path.stem}-{run_id[:8]}-{index:03d}{output_path.suffix}"
        )
        started = perf_counter()
        sampler = ResourceSampler()
        sampler.start()
        failure: dict[str, str] | None = None
        output_size: tuple[int, int] | None = None
        try:
            output_size = runner(
                source,
                face,
                iteration_output,
                {},
                run_settings,
                progress,
            )
        except Exception as exc:
            failure = {
                "type": type(exc).__name__,
                "code": str(exc) or "benchmark_iteration_failed",
            }
            iteration_output.unlink(missing_ok=True)
        finished = perf_counter()
        resources = sampler.stop()
        stage_values[current_stage] = stage_values.get(current_stage, 0.0) + (
            finished - stage_started
        ) * 1000
        if index < warmups:
            continue
        measured.append(
            {
                "index": index - warmups,
                "runClass": "warm",
                "success": failure is None,
                "totalMs": round((finished - started) * 1000, 3),
                "stageMs": {key: round(value, 3) for key, value in stage_values.items()},
                "resources": resources,
                "outputPath": display_path(iteration_output) if failure is None else None,
                "outputSha256": file_sha256(iteration_output) if failure is None else None,
                "outputSize": list(output_size) if output_size else None,
                "outputBytes": iteration_output.stat().st_size if failure is None else None,
                "error": failure,
            }
        )

    successful = [item for item in measured if item["success"]]
    totals = [float(item["totalMs"]) for item in successful]
    all_stages = sorted({stage for item in successful for stage in item["stageMs"]})
    peak_values = [int(item["resources"]["peakRssBytes"]) for item in successful]
    provenance = engine_provenance(mode_for_engine(engine_version), settings)
    return {
        "schemaVersion": 2,
        "runId": run_id,
        "createdAt": datetime.now(UTC).isoformat(),
        "runClass": "warm",
        "cachePolicy": "business_cache_bypassed",
        "engineVersion": engine_version,
        "pipelineVersion": provenance["pipelineVersion"],
        "provenance": provenance,
        "reproduceCommand": shlex.join([sys.executable, *sys.argv]),
        "repository": {
            "commit": repository_value(["git", "rev-parse", "HEAD"], "unknown"),
            "dirty": bool(repository_value(["git", "status", "--porcelain"], "")),
        },
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "python": platform.python_version(),
            "opencv": cv2.__version__,
            "pillow": pillow_version,
            "psutil": psutil.__version__,
            "onnxRuntime": onnx_runtime_snapshot(),
            "configuredDevice": settings.gpu_device,
            "cpuPhysicalCores": psutil.cpu_count(logical=False),
            "cpuLogicalCores": psutil.cpu_count(logical=True),
            "memoryTotalBytes": psutil.virtual_memory().total,
        },
        "datasetCase": dataset_case,
        "inputs": {
            "source": display_path(source),
            "sourceSha256": file_sha256(source),
            "face": display_path(face),
            "faceSha256": file_sha256(face),
            "sourceSize": list(Image.open(source).size),
            "faceSize": list(Image.open(face).size),
            **run_settings,
            "randomSeed": 0,
        },
        "iterations": measured,
        "summary": {
            "runs": runs,
            "warmups": warmups,
            "successCount": len(successful),
            "failureCount": len(measured) - len(successful),
            "successRate": round(len(successful) / len(measured), 4) if measured else 0,
            "totalMs": {
                "mean": round(statistics.fmean(totals), 3) if totals else 0,
                "p50": round(percentile(totals, 0.5), 3),
                "p95": round(percentile(totals, 0.95), 3),
            },
            "peakRssBytes": {
                "max": max(peak_values, default=0),
                "p50": round(percentile([float(value) for value in peak_values], 0.5)),
                "p95": round(percentile([float(value) for value in peak_values], 0.95)),
            },
            "stageP50Ms": {
                stage: round(
                    percentile(
                        [float(item["stageMs"].get(stage, 0.0)) for item in successful],
                        0.5,
                    ),
                    3,
                )
                for stage in all_stages
            },
            "stageP95Ms": {
                stage: round(
                    percentile(
                        [float(item["stageMs"].get(stage, 0.0)) for item in successful],
                        0.95,
                    ),
                    3,
                )
                for stage in all_stages
            },
        },
    }


def append_history(report: dict[str, Any], jsonl_path: Path, csv_path: Path) -> None:
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    with jsonl_path.open("a", encoding="utf-8") as handle:
        for iteration in report["iterations"]:
            handle.write(
                json.dumps(
                    {
                        "schemaVersion": report["schemaVersion"],
                        "runId": report["runId"],
                        "createdAt": report["createdAt"],
                        "engineVersion": report["engineVersion"],
                        "pipelineVersion": report["pipelineVersion"],
                        "datasetCaseId": (report.get("datasetCase") or {}).get("id"),
                        "sourceSha256": report["inputs"]["sourceSha256"],
                        "faceSha256": report["inputs"]["faceSha256"],
                        **iteration,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )

    csv_fields = [
        "runId",
        "createdAt",
        "engineVersion",
        "pipelineVersion",
        "datasetCaseId",
        "index",
        "success",
        "totalMs",
        "peakRssBytes",
        "outputBytes",
        "errorCode",
    ]
    write_header = not csv_path.exists() or csv_path.stat().st_size == 0
    with csv_path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=csv_fields)
        if write_header:
            writer.writeheader()
        for iteration in report["iterations"]:
            writer.writerow(
                {
                    "runId": report["runId"],
                    "createdAt": report["createdAt"],
                    "engineVersion": report["engineVersion"],
                    "pipelineVersion": report["pipelineVersion"],
                    "datasetCaseId": (report.get("datasetCase") or {}).get("id"),
                    "index": iteration["index"],
                    "success": iteration["success"],
                    "totalMs": iteration["totalMs"],
                    "peakRssBytes": iteration["resources"]["peakRssBytes"],
                    "outputBytes": iteration["outputBytes"],
                    "errorCode": (iteration.get("error") or {}).get("code"),
                }
            )


def dataset_case(dataset_path: Path, case_id: str | None) -> tuple[Path, Path, dict[str, Any]]:
    payload = json.loads(dataset_path.read_text(encoding="utf-8"))
    cases = payload.get("cases", [])
    selected = next(
        (item for item in cases if case_id is None or item.get("id") == case_id),
        None,
    )
    if selected is None:
        raise SystemExit(f"dataset case not found: {case_id or '<first>'}")
    source = Path(str(selected["source"]["path"])).expanduser().resolve()
    face = Path(str(selected["face"]["path"])).expanduser().resolve()
    return source, face, selected


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark a configured face-swap image engine")
    parser.add_argument("--source", type=Path)
    parser.add_argument("--face", type=Path)
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--case")
    parser.add_argument(
        "--engine-version",
        choices=["preview-v3", "landmark-preview-v1", "high-quality-v1"],
        default="preview-v3",
    )
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--process-max-side", type=int, default=2048)
    parser.add_argument("--strength", type=int, default=88)
    parser.add_argument("--blend", type=int, default=72)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    if args.runs < 1 or args.warmups < 0:
        raise SystemExit("runs must be positive and warmups cannot be negative")
    selected_case = None
    if args.dataset:
        source, face, selected_case = dataset_case(args.dataset.resolve(), args.case)
    elif args.source and args.face:
        source, face = args.source.resolve(), args.face.resolve()
    else:
        raise SystemExit("provide --dataset or both --source and --face")
    if not source.is_file() or not face.is_file():
        raise SystemExit("source and face files must exist")

    settings = get_settings()
    output = (args.output or settings.resolved_benchmark_root / "benchmark.png").resolve()
    report_path = (args.report or output.with_suffix(".json")).resolve()
    if report_path.exists() and not args.force:
        raise SystemExit(f"report already exists: {report_path}; pass --force to replace it")
    result = run_benchmark(
        source,
        face,
        args.engine_version,
        args.runs,
        args.warmups,
        output,
        args.process_max_side,
        selected_case,
        {"strength": args.strength, "blend": args.blend},
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    append_history(
        result,
        settings.resolved_benchmark_root / "benchmark-runs.jsonl",
        settings.resolved_benchmark_root / "benchmark-runs.csv",
    )
    print(
        json.dumps(
            {"report": str(report_path), "runId": result["runId"], "summary": result["summary"]},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
