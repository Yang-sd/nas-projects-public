#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import platform
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

from backend.app.config import get_settings
from backend.app.model_registry import ModelRegistry
from worker.app.face_detection import (
    DetectedFace,
    YuNetFaceDetector,
    analyze_landmark_geometry,
)
from worker.app.landmark_engine import build_alignment_plan

if __package__:
    from .benchmark_engine import file_sha256, percentile
else:
    from benchmark_engine import file_sha256, percentile


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def timed_alignment(
    identity: DetectedFace,
    target: DetectedFace,
    iterations: int = 5,
) -> tuple[float, float, bool]:
    legacy_times: list[float] = []
    robust_times: list[float] = []
    unchanged = True
    for _ in range(iterations):
        started = perf_counter()
        legacy, _ = cv2.estimateAffinePartial2D(
            identity.landmarks,
            target.landmarks,
            method=cv2.LMEDS,
        )
        legacy_times.append((perf_counter() - started) * 1000)
        started = perf_counter()
        plan = build_alignment_plan(identity, target)
        robust_times.append((perf_counter() - started) * 1000)
        unchanged = unchanged and legacy is not None and np.allclose(plan.transform, legacy)
    return (
        percentile(legacy_times, 0.5),
        percentile(robust_times, 0.5),
        unchanged,
    )


def injected_defects(face: DetectedFace) -> dict[str, DetectedFace]:
    points = face.landmarks.copy()
    crossed_eyes = points.copy()
    crossed_eyes[[0, 1]] = crossed_eyes[[1, 0]]
    crossed_mouth = points.copy()
    crossed_mouth[[3, 4]] = crossed_mouth[[4, 3]]
    nose_outside = points.copy()
    nose_outside[2, 0] = face.box[0] + face.box[2] * 1.8
    vertical = points.copy()
    vertical[3:, 1] = min(points[0, 1], points[1, 1])
    non_finite = points.copy()
    non_finite[2, 0] = np.nan
    return {
        "crossed_eyes": DetectedFace(face.box, crossed_eyes, face.score),
        "crossed_mouth": DetectedFace(face.box, crossed_mouth, face.score),
        "nose_outside": DetectedFace(face.box, nose_outside, face.score),
        "vertical_order": DetectedFace(face.box, vertical, face.score),
        "non_finite": DetectedFace(face.box, non_finite, face.score),
    }


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Benchmark landmark geometry safeguards")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=root / "storage/data/benchmarks/datasets/public-domain-v1-expanded.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=root / "storage/data/benchmarks/landmark-robustness-m1-20260817.json",
    )
    args = parser.parse_args()
    settings = get_settings()
    status = ModelRegistry(settings).verify(settings.face_detector_model_id)
    if not status.verified or not status.actual_sha256:
        raise SystemExit("face detector model is not installed and verified")
    dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
    cases = [case for case in dataset["cases"] if case.get("mediaType") == "image"]
    detector = YuNetFaceDetector(
        Path(status.path),
        detector_version=status.actual_sha256,
        dynamic=True,
        result_cache_size=256,
    )

    rows: list[dict[str, Any]] = []
    legacy_times: list[float] = []
    robust_times: list[float] = []
    first_pair: tuple[DetectedFace, DetectedFace] | None = None
    for case in cases:
        source_path = root / case["source"]["path"]
        identity_path = root / case["face"]["path"]
        with Image.open(source_path) as source:
            target_image = ImageOps.exif_transpose(source).convert("RGB")
        with Image.open(identity_path) as identity_source:
            identity_image = ImageOps.exif_transpose(identity_source).convert("RGB")
        target_result = detector.detect_with_diagnostics(
            target_image,
            cache_identity=f"dataset-sha256:{case['source']['sha256']}",
        )
        identity_result = detector.detect_with_diagnostics(
            identity_image,
            cache_identity=f"dataset-sha256:{case['face']['sha256']}",
        )
        if not target_result.faces or not identity_result.faces:
            rows.append(
                {
                    "caseId": case["id"],
                    "difficultyTags": case.get("difficultyTags", []),
                    "detected": False,
                    "targetRetryReasons": list(target_result.retry_reasons),
                }
            )
            continue
        target_face = target_result.faces[0]
        identity_face = identity_result.faces[0]
        if first_pair is None:
            first_pair = (identity_face, target_face)
        geometry = analyze_landmark_geometry(target_face)
        identity_geometry = analyze_landmark_geometry(identity_face)
        legacy_ms = None
        robust_ms = None
        matrix_unchanged = False
        if geometry.valid and identity_geometry.valid:
            legacy_ms, robust_ms, matrix_unchanged = timed_alignment(identity_face, target_face)
            legacy_times.append(legacy_ms)
            robust_times.append(robust_ms)
        rows.append(
            {
                "caseId": case["id"],
                "difficultyTags": case.get("difficultyTags", []),
                "detected": True,
                "geometryValid": geometry.valid,
                "geometryReasons": list(geometry.reasons),
                "template": geometry.template,
                "rollDegrees": geometry.roll_degrees,
                "yaw": geometry.yaw,
                "pitch": geometry.pitch,
                "padding": [round(value, 6) for value in geometry.padding],
                "legacyAlignmentP50Ms": round(legacy_ms, 6) if legacy_ms else None,
                "robustAlignmentP50Ms": round(robust_ms, 6) if robust_ms else None,
                "matrixUnchanged": matrix_unchanged,
                "targetRetryReasons": list(target_result.retry_reasons),
            }
        )

    if first_pair is None:
        raise SystemExit("no detected landmark pair")
    identity_face, target_face = first_pair
    injections = []
    for name, malformed in injected_defects(target_face).items():
        geometry = analyze_landmark_geometry(malformed)
        try:
            build_alignment_plan(identity_face, malformed)
        except RuntimeError as exc:
            rejected_code = str(exc)
        else:
            rejected_code = None
        injections.append(
            {
                "name": name,
                "geometryValid": geometry.valid,
                "reasons": list(geometry.reasons),
                "rejectedCode": rejected_code,
            }
        )

    detected_rows = [row for row in rows if row["detected"]]
    valid_rows = [row for row in detected_rows if row["geometryValid"]]
    pose_rows = [
        row
        for row in detected_rows
        if {"pose_stress", "rotation"}.intersection(row["difficultyTags"])
    ]
    template_counts = Counter(row["template"] for row in valid_rows)
    gates = {
        "allDetectedGeometryValid": len(valid_rows) == len(detected_rows),
        "poseStressGeometryPassRate100Percent": all(row["geometryValid"] for row in pose_rows),
        "fixedFrontalMatricesUnchanged": all(
            row["matrixUnchanged"] for row in valid_rows if "frontal" in row["difficultyTags"]
        ),
        "injectedDefectsExplicitlyRejected": all(
            not row["geometryValid"] and row["rejectedCode"] == "landmark_geometry_invalid"
            for row in injections
        ),
        "robustAlignmentP95Below1Ms": percentile(robust_times, 0.95) < 1.0,
    }
    payload = {
        "schemaVersion": 1,
        "reportType": "landmark_geometry_robustness",
        "generatedAt": datetime.now(UTC).isoformat(),
        "configuration": {
            "dataset": str(args.dataset.relative_to(root)),
            "datasetSha256": file_sha256(args.dataset),
            "cases": len(cases),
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
            "detectedCases": len(detected_rows),
            "missingCases": len(rows) - len(detected_rows),
            "validGeometryCases": len(valid_rows),
            "poseStressCases": len(pose_rows),
            "templateCounts": dict(sorted(template_counts.items())),
            "legacyAlignmentP95Ms": round(percentile(legacy_times, 0.95), 6),
            "robustAlignmentP95Ms": round(percentile(robust_times, 0.95), 6),
            "injectedDefects": len(injections),
            "injectedDefectsRejected": sum(
                row["rejectedCode"] == "landmark_geometry_invalid" for row in injections
            ),
            "gates": gates,
            "engineeringGatesPassed": all(gates.values()),
            "releaseStatus": "experimental",
        },
        "injectedDefects": injections,
        "rows": rows,
        "limitations": [
            "Automated geometry checks do not measure perceived identity or facial naturalness.",
            (
                "The fixed dataset has rotation and pose-stress transforms but no labeled real "
                "profile-view holdout."
            ),
            "Human review is still required before claiming fewer visible alignment defects.",
        ],
    }
    write_json(args.output, payload)
    print(json.dumps({"output": str(args.output), "summary": payload["summary"]}, indent=2))


if __name__ == "__main__":
    main()
