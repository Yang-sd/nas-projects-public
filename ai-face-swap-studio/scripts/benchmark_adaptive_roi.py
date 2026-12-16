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
import numpy as np
from PIL import Image, ImageOps

from backend.app.config import get_settings
from backend.app.model_registry import ModelRegistry
from worker.app.face_detection import YuNetFaceDetector
from worker.app.landmark_engine import (
    _clamped_box,
    _face_mask,
    _swap_detected_face,
    build_alignment_plan,
)

if __package__:
    from .benchmark_engine import ResourceSampler, file_sha256, percentile
else:
    from benchmark_engine import ResourceSampler, file_sha256, percentile


def normalized_image(image: Image.Image, maximum_side: int) -> Image.Image:
    width, height = image.size
    scale = maximum_side / max(width, height)
    return image.resize(
        (round(width * scale), round(height * scale)),
        Image.Resampling.LANCZOS,
    )


def timed_swap(
    target: np.ndarray,
    identity: np.ndarray,
    target_face: Any,
    identity_face: Any,
    image_size: tuple[int, int],
    *,
    adaptive_roi: bool,
) -> tuple[np.ndarray, float, dict[str, float | int | None]]:
    sampler = ResourceSampler()
    sampler.start()
    started = perf_counter()
    output = _swap_detected_face(
        target.copy(),
        identity,
        target_face,
        identity_face,
        image_size,
        blend=68,
        strength=0.82,
        color_transfer="lab_stats",
        color_strength=1.0,
        blend_mode="seamless",
        robust_alignment=True,
        adaptive_roi=adaptive_roi,
    )
    elapsed_ms = round((perf_counter() - started) * 1000, 3)
    return output, elapsed_ms, sampler.stop()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Compare full-canvas and adaptive ROI blending")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=root / "storage/data/benchmarks/datasets/public-domain-v1-expanded.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=root / "storage/data/benchmarks/adaptive-roi-m1-20260817.json",
    )
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
    case = next(
        item
        for item in dataset["cases"]
        if item.get("mediaType") == "image" and "frontal" in item.get("difficultyTags", [])
    )
    settings = get_settings()
    status = ModelRegistry(settings).verify(settings.face_detector_model_id)
    if not status.verified or not status.actual_sha256:
        raise SystemExit("face detector model is not installed and verified")
    detector = YuNetFaceDetector(
        Path(status.path),
        detector_version=status.actual_sha256,
        dynamic=True,
        result_cache_size=8,
    )
    with Image.open(root / case["source"]["path"]) as source:
        source_image = ImageOps.exif_transpose(source).convert("RGB")
    with Image.open(root / case["face"]["path"]) as face_source:
        identity_image = ImageOps.exif_transpose(face_source).convert("RGB")
    identity_faces = detector.detect(
        identity_image,
        cache_identity=f"dataset-sha256:{case['face']['sha256']}",
    )
    if not identity_faces:
        raise SystemExit("identity_face_not_found")
    identity_bgr = cv2.cvtColor(np.asarray(identity_image), cv2.COLOR_RGB2BGR)

    rows: list[dict[str, Any]] = []
    for maximum_side in (2048, 4096):
        target_image = normalized_image(source_image, maximum_side)
        target_faces = detector.detect(
            target_image,
            cache_identity=f"dataset-sha256:{case['source']['sha256']}@{maximum_side}",
        )
        if not target_faces:
            raise SystemExit(f"target_face_not_found:{maximum_side}")
        target_face = target_faces[0]
        identity_face = identity_faces[0]
        target_bgr = cv2.cvtColor(np.asarray(target_image), cv2.COLOR_RGB2BGR)
        plan = build_alignment_plan(identity_face, target_face)
        left, top, right, bottom = _clamped_box(
            target_face,
            target_image.size,
            plan.target_geometry,
        )
        full_mask = _face_mask(target_face, target_image.size, 68)
        legacy_times: list[float] = []
        roi_times: list[float] = []
        legacy_peak: list[int] = []
        roi_peak: list[int] = []
        legacy_output = target_bgr
        roi_output = target_bgr
        for index in range(args.runs):
            if index % 2 == 0:
                legacy_output, legacy_ms, legacy_resources = timed_swap(
                    target_bgr,
                    identity_bgr,
                    target_face,
                    identity_face,
                    target_image.size,
                    adaptive_roi=False,
                )
                roi_output, roi_ms, roi_resources = timed_swap(
                    target_bgr,
                    identity_bgr,
                    target_face,
                    identity_face,
                    target_image.size,
                    adaptive_roi=True,
                )
            else:
                roi_output, roi_ms, roi_resources = timed_swap(
                    target_bgr,
                    identity_bgr,
                    target_face,
                    identity_face,
                    target_image.size,
                    adaptive_roi=True,
                )
                legacy_output, legacy_ms, legacy_resources = timed_swap(
                    target_bgr,
                    identity_bgr,
                    target_face,
                    identity_face,
                    target_image.size,
                    adaptive_roi=False,
                )
            legacy_times.append(legacy_ms)
            roi_times.append(roi_ms)
            legacy_peak.append(int(legacy_resources["peakRssBytes"]))
            roi_peak.append(int(roi_resources["peakRssBytes"]))

        roi_pixels = (right - left) * (bottom - top)
        outside_roi = np.ones(target_bgr.shape[:2], dtype=bool)
        outside_roi[top:bottom, left:right] = False
        face_region = full_mask > 64
        difference = np.abs(roi_output.astype(np.int16) - legacy_output.astype(np.int16))
        legacy_p95 = percentile(legacy_times, 0.95)
        roi_p95 = percentile(roi_times, 0.95)
        rows.append(
            {
                "maximumSide": maximum_side,
                "imageSize": list(target_image.size),
                "roi": [left, top, right, bottom],
                "roiPixelRatio": round(roi_pixels / (target_image.width * target_image.height), 6),
                "legacy": {
                    "p50Ms": round(percentile(legacy_times, 0.5), 3),
                    "p95Ms": round(legacy_p95, 3),
                    "maximumPeakRssBytes": max(legacy_peak),
                },
                "adaptiveRoi": {
                    "p50Ms": round(percentile(roi_times, 0.5), 3),
                    "p95Ms": round(roi_p95, 3),
                    "maximumPeakRssBytes": max(roi_peak),
                },
                "p95Improvement": round(
                    (legacy_p95 - roi_p95) / legacy_p95 if legacy_p95 else 0.0,
                    6,
                ),
                "outsideRoiChangedPixels": int(
                    (np.any(roi_output != target_bgr, axis=2) & outside_roi).sum()
                ),
                "legacyOutsideMaskChangedPixels": int(
                    (np.any(legacy_output != target_bgr, axis=2) & (full_mask == 0)).sum()
                ),
                "roiOutsideMaskChangedPixels": int(
                    (np.any(roi_output != target_bgr, axis=2) & (full_mask == 0)).sum()
                ),
                "faceRegionMeanAbsoluteDifferenceVsLegacy": round(
                    float(difference[face_region].mean()), 6
                ),
                "faceRegionMaximumAbsoluteDifferenceVsLegacy": int(difference[face_region].max()),
            }
        )

    gates = {
        "twoKAndFourKP95ImprovedAtLeast10Percent": all(
            row["p95Improvement"] >= 0.10 for row in rows
        ),
        "outsideRoiUnchanged": all(row["outsideRoiChangedPixels"] == 0 for row in rows),
        "backgroundProtectionPassed": all(
            row["legacyOutsideMaskChangedPixels"] == 0 and row["roiOutsideMaskChangedPixels"] == 0
            for row in rows
        ),
        "faceRegionMeanDifferenceBelow1": all(
            row["faceRegionMeanAbsoluteDifferenceVsLegacy"] < 1.0 for row in rows
        ),
        "highCostPixelsBelow25Percent": all(row["roiPixelRatio"] < 0.25 for row in rows),
        "peakRssNotIncreasedByMoreThan64MiB": all(
            row["adaptiveRoi"]["maximumPeakRssBytes"]
            <= row["legacy"]["maximumPeakRssBytes"] + 64 * 1024 * 1024
            for row in rows
        ),
    }
    payload = {
        "schemaVersion": 1,
        "reportType": "adaptive_roi_harmonizing",
        "generatedAt": datetime.now(UTC).isoformat(),
        "configuration": {
            "dataset": str(args.dataset.relative_to(root)),
            "datasetSha256": file_sha256(args.dataset),
            "caseId": case["id"],
            "runsPerVariant": args.runs,
            "sizes": [2048, 4096],
            "modelSha256": status.actual_sha256,
            "provider": "opencv-cpu",
        },
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "opencv": cv2.__version__,
        },
        "summary": {
            "rows": len(rows),
            "gates": gates,
            "passed": all(gates.values()),
        },
        "rows": rows,
        "limitations": [
            "The fixed matrix uses one public-domain frontal identity pair at 2K and 4K.",
            "Automatic pixel comparison does not replace difficult hairline or occlusion review.",
            "Seamless clone still receives the full destination image for final compositing.",
        ],
    }
    write_json(args.output, payload)
    print(json.dumps({"output": str(args.output), "summary": payload["summary"]}, indent=2))


if __name__ == "__main__":
    main()
