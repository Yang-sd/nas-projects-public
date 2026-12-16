#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import platform
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

import cv2
from PIL import Image, ImageOps

from backend.app.config import get_settings
from backend.app.model_registry import ModelRegistry
from worker.app.face_detection import DetectedFace, DetectionResult, YuNetFaceDetector

if __package__:
    from .benchmark_engine import ResourceSampler, file_sha256, percentile
else:
    from benchmark_engine import ResourceSampler, file_sha256, percentile


def face_iou(first: DetectedFace, second: DetectedFace) -> float:
    first_left, first_top, first_width, first_height = first.box
    second_left, second_top, second_width, second_height = second.box
    first_right = first_left + first_width
    first_bottom = first_top + first_height
    second_right = second_left + second_width
    second_bottom = second_top + second_height
    intersection_width = max(0.0, min(first_right, second_right) - max(first_left, second_left))
    intersection_height = max(0.0, min(first_bottom, second_bottom) - max(first_top, second_top))
    intersection = intersection_width * intersection_height
    union = first.area + second.area - intersection
    return intersection / union if union > 0 else 0.0


def normalized_4k(image: Image.Image, maximum_side: int) -> Image.Image:
    width, height = image.size
    scale = maximum_side / max(width, height)
    size = (round(width * scale), round(height * scale))
    if size == image.size:
        return image.copy()
    return image.resize(size, Image.Resampling.LANCZOS)


def timed_detection(
    detector: YuNetFaceDetector,
    image: Image.Image,
    cache_identity: str | None = None,
) -> tuple[DetectionResult, float, dict[str, float | int | None]]:
    sampler = ResourceSampler()
    sampler.start()
    started = perf_counter()
    result = detector.detect_with_diagnostics(image, cache_identity=cache_identity)
    elapsed_ms = round((perf_counter() - started) * 1000, 3)
    resources = sampler.stop()
    return result, elapsed_ms, resources


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Compare fixed and dynamic YuNet detection")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=root / "storage/data/benchmarks/datasets/public-domain-v1-expanded.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=root / "storage/data/benchmarks/dynamic-detector-m1-20260817.json",
    )
    parser.add_argument("--maximum-side", type=int, default=4096)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()

    settings = get_settings()
    status = ModelRegistry(settings).verify(settings.face_detector_model_id)
    if not status.verified or not status.actual_sha256:
        raise SystemExit("face detector model is not installed and verified")
    dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
    cases = [case for case in dataset["cases"] if case.get("mediaType") == "image"]
    if args.limit is not None:
        cases = cases[: args.limit]
    fixed = YuNetFaceDetector(
        Path(status.path),
        detector_version=status.actual_sha256,
        dynamic=False,
        result_cache_size=0,
    )
    dynamic = YuNetFaceDetector(
        Path(status.path),
        detector_version=status.actual_sha256,
        dynamic=True,
        result_cache_size=max(128, len(cases) + 1),
    )

    with Image.open(root / cases[0]["source"]["path"]) as warmup_source:
        warmup = normalized_4k(ImageOps.exif_transpose(warmup_source).convert("RGB"), 1024)
    fixed.detect(warmup)
    dynamic.detect(warmup)
    dynamic.clear_cache()

    rows: list[dict[str, Any]] = []
    for index, case in enumerate(cases):
        source_path = root / case["source"]["path"]
        with Image.open(source_path) as source:
            original = ImageOps.exif_transpose(source).convert("RGB")
        image = normalized_4k(original, args.maximum_side)
        cache_identity = f"dataset-sha256:{case['source']['sha256']}@{args.maximum_side}"
        if index % 2 == 0:
            fixed_result, fixed_ms, fixed_resources = timed_detection(fixed, image)
            dynamic_result, dynamic_ms, dynamic_resources = timed_detection(
                dynamic, image, cache_identity
            )
        else:
            dynamic_result, dynamic_ms, dynamic_resources = timed_detection(
                dynamic, image, cache_identity
            )
            fixed_result, fixed_ms, fixed_resources = timed_detection(fixed, image)
        qualified = bool(fixed_result.faces)
        selected_iou = (
            face_iou(fixed_result.faces[0], dynamic_result.faces[0])
            if qualified and dynamic_result.faces
            else None
        )
        rows.append(
            {
                "caseId": case["id"],
                "difficultyTags": case.get("difficultyTags", []),
                "source": str(source_path.relative_to(root)),
                "originalSize": list(original.size),
                "benchmarkSize": list(image.size),
                "baseline": {
                    "elapsedMs": fixed_ms,
                    "faces": len(fixed_result.faces),
                    "attemptedSides": list(fixed_result.attempted_sides),
                    "peakRssBytes": fixed_resources["peakRssBytes"],
                },
                "dynamic": {
                    "elapsedMs": dynamic_ms,
                    "faces": len(dynamic_result.faces),
                    "attemptedSides": list(dynamic_result.attempted_sides),
                    "retryReasons": list(dynamic_result.retry_reasons),
                    "peakRssBytes": dynamic_resources["peakRssBytes"],
                },
                "qualified": qualified,
                "selectedFaceIou": (round(selected_iou, 6) if selected_iou is not None else None),
                "selectedFaceMatched": not qualified
                or bool(dynamic_result.faces and selected_iou is not None and selected_iou >= 0.5),
                "qualifiedFaceCountNotReduced": not qualified
                or len(dynamic_result.faces) >= len(fixed_result.faces),
            }
        )

    first_path = root / cases[0]["source"]["path"]
    with Image.open(first_path) as first_source:
        cache_image = normalized_4k(
            ImageOps.exif_transpose(first_source).convert("RGB"), args.maximum_side
        )
    first_cache_identity = f"dataset-sha256:{cases[0]['source']['sha256']}@{args.maximum_side}"
    cached = dynamic.detect_with_diagnostics(
        cache_image,
        cache_identity=first_cache_identity,
    )
    changed_version = YuNetFaceDetector(
        Path(status.path),
        detector_version=f"{status.actual_sha256}-changed",
        dynamic=True,
        result_cache_size=1,
    ).detect_with_diagnostics(cache_image, cache_identity=first_cache_identity)

    fixed_times = [row["baseline"]["elapsedMs"] for row in rows]
    dynamic_times = [row["dynamic"]["elapsedMs"] for row in rows]
    fixed_p95 = percentile(fixed_times, 0.95)
    dynamic_p95 = percentile(dynamic_times, 0.95)
    p95_improvement = (fixed_p95 - dynamic_p95) / fixed_p95 if fixed_p95 else 0.0
    qualified_rows = [row for row in rows if row["qualified"]]
    gates = {
        "selectedFace100Percent": all(row["selectedFaceMatched"] for row in qualified_rows),
        "qualifiedFaceCountNotReduced": all(
            row["qualifiedFaceCountNotReduced"] for row in qualified_rows
        ),
        "fourKDetectionP95ImprovedAtLeast10Percent": p95_improvement >= 0.10,
        "retryBoundedToThreeAttempts": all(
            len(row["dynamic"]["attemptedSides"]) <= 3 for row in rows
        ),
        "cacheHitVerified": cached.cache_hit,
        "cacheVersionIsolated": cached.cache_key != changed_version.cache_key,
    }
    payload = {
        "schemaVersion": 1,
        "reportType": "dynamic_detector_cascade",
        "generatedAt": datetime.now(UTC).isoformat(),
        "configuration": {
            "dataset": str(args.dataset.relative_to(root)),
            "datasetSha256": file_sha256(args.dataset),
            "cases": len(cases),
            "benchmarkMaximumSide": args.maximum_side,
            "baseline": "single_yunet_1600",
            "candidate": "dynamic_yunet_640_960_1600",
            "modelSha256": status.actual_sha256,
            "provider": "opencv-cpu",
        },
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "opencv": cv2.__version__,
        },
        "summary": {
            "cases": len(rows),
            "qualifiedCases": len(qualified_rows),
            "singlePassCases": sum(len(row["dynamic"]["attemptedSides"]) == 1 for row in rows),
            "cascadeCases": sum(len(row["dynamic"]["attemptedSides"]) > 1 for row in rows),
            "baselineP50Ms": round(percentile(fixed_times, 0.5), 3),
            "baselineP95Ms": round(fixed_p95, 3),
            "dynamicP50Ms": round(percentile(dynamic_times, 0.5), 3),
            "dynamicP95Ms": round(dynamic_p95, 3),
            "p95Improvement": round(p95_improvement, 6),
            "baselineMaximumPeakRssBytes": max(
                int(row["baseline"]["peakRssBytes"]) for row in rows
            ),
            "dynamicMaximumPeakRssBytes": max(int(row["dynamic"]["peakRssBytes"]) for row in rows),
            "gates": gates,
            "passed": all(gates.values()),
        },
        "cache": {
            **dynamic.cache_info(),
            "repeatCacheHit": cached.cache_hit,
            "versionIsolated": cached.cache_key != changed_version.cache_key,
        },
        "rows": rows,
        "limitations": [
            "Public-domain images are resampled to 4K to measure compute, not added source detail.",
            (
                "YuNet resolution retry is a cascade; no independently licensed backup "
                "detector exists."
            ),
            (
                "The fixed YuNet 1600 result is the automated selection reference, not "
                "human identity review."
            ),
        ],
    }
    write_json(args.output, payload)
    print(json.dumps({"output": str(args.output), "summary": payload["summary"]}, indent=2))


if __name__ == "__main__":
    main()
