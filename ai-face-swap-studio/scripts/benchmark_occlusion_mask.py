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
from worker.app.face_detection import DetectedFace, YuNetFaceDetector
from worker.app.face_masking import build_face_mask, clear_mask_cache, mask_cache_info
from worker.app.landmark_engine import _clamped_box, _face_mask

if __package__:
    from .benchmark_engine import file_sha256, percentile
else:
    from benchmark_engine import file_sha256, percentile


def translated(face: DetectedFace, x: int, y: int) -> DetectedFace:
    return DetectedFace(
        (face.box[0] - x, face.box[1] - y, face.box[2], face.box[3]),
        face.landmarks - np.asarray([x, y], dtype=np.float32),
        face.score,
    )


def timed_mask(
    target_bgr: np.ndarray, face: DetectedFace, runs: int
) -> tuple[np.ndarray, list[float], dict[str, Any]]:
    timings: list[float] = []
    mask = np.zeros(target_bgr.shape[:2], dtype=np.uint8)
    diagnostics: dict[str, Any] = {}
    for _ in range(runs):
        started = perf_counter()
        mask, detail = build_face_mask(target_bgr, face, 68)
        timings.append((perf_counter() - started) * 1000)
        diagnostics = detail.as_dict()
    return mask, timings, diagnostics


def synthetic_case(runs: int) -> dict[str, Any]:
    target = np.full((256, 256, 3), (132, 156, 184), dtype=np.uint8)
    face = DetectedFace(
        (48, 30, 160, 192),
        np.asarray([[96, 102], [160, 102], [128, 140], [104, 182], [152, 182]], np.float32),
        0.98,
    )
    plain, _, _ = timed_mask(target, face, 1)
    target[112:150, :138] = (18, 18, 18)
    masked, timings, diagnostics = timed_mask(target, face, runs)
    sample = np.s_[116:146, 74:126]
    plain_mean = float(plain[sample].mean())
    occluded_mean = float(masked[sample].mean())
    return {
        "caseId": "synthetic-boundary-connected-occluder",
        "plainMaskMeanAtOccluder": round(plain_mean, 3),
        "candidateMaskMeanAtOccluder": round(occluded_mean, 3),
        "occluderAttenuation": round((plain_mean - occluded_mean) / max(plain_mean, 1), 6),
        "maskingP95Ms": round(percentile(timings, 0.95), 3),
        "diagnostics": diagnostics,
    }


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(
        description="Benchmark conservative foreground-aware face masks"
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=root / "storage/data/benchmarks/datasets/public-domain-v1-expanded.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=root / "storage/data/benchmarks/occlusion-mask-m1-20260817.json",
    )
    parser.add_argument("--runs", type=int, default=7)
    args = parser.parse_args()

    settings = get_settings()
    status = ModelRegistry(settings).verify(settings.face_detector_model_id)
    if not status.verified or not status.actual_sha256:
        raise SystemExit("face detector model is not installed and verified")
    detector = YuNetFaceDetector(
        Path(status.path), detector_version=status.actual_sha256, dynamic=True, result_cache_size=16
    )
    dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
    selected_cases = [
        case
        for case in dataset["cases"]
        if case.get("mediaType") == "image"
        and set(case.get("difficultyTags", []))
        & {"glasses", "lower_face_occlusion", "rotation", "profile", "frontal"}
    ][:20]
    rows: list[dict[str, Any]] = []
    workload_timings: list[float] = []
    clear_mask_cache()
    for case in selected_cases:
        with Image.open(root / case["source"]["path"]) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
        faces = detector.detect(
            image,
            task_type="image",
            cache_identity=f"dataset-sha256:{case['source']['sha256']}",
        )
        if not faces:
            rows.append({"caseId": case["id"], "detected": False})
            continue
        face = faces[0]
        left, top, right, bottom = _clamped_box(face, image.size)
        roi = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)[top:bottom, left:right]
        local_face = translated(face, left, top)
        legacy = _face_mask(local_face, (roi.shape[1], roi.shape[0]), 68)
        candidate, timings, diagnostics = timed_mask(roi, local_face, args.runs)
        workload_timings.extend(timings)
        changed = candidate != legacy
        rows.append(
            {
                "caseId": case["id"],
                "difficultyTags": case.get("difficultyTags", []),
                "detected": True,
                "roiSize": [roi.shape[1], roi.shape[0]],
                "maskingP50Ms": round(percentile(timings, 0.5), 3),
                "maskingP95Ms": round(percentile(timings, 0.95), 3),
                "legacyPixels": int((legacy > 16).sum()),
                "candidatePixels": int((candidate > 16).sum()),
                "changedPixels": int(changed.sum()),
                "backgroundMaskPixels": int((candidate[:2, :2] > 0).sum()),
                "diagnostics": diagnostics,
            }
        )

    synthetic = synthetic_case(args.runs)
    detected_rows = [row for row in rows if row.get("detected")]
    workload_p95 = percentile(workload_timings, 0.95) if workload_timings else 0.0
    maximum_case_p95 = max((float(row["maskingP95Ms"]) for row in detected_rows), default=0.0)
    gates = {
        "realCasesDetected": len(detected_rows) >= 10,
        "realMasksRemainNonEmpty": all(int(row["candidatePixels"]) >= 128 for row in detected_rows),
        "roiCornerBackgroundProtected": all(
            int(row["backgroundMaskPixels"]) == 0 for row in detected_rows
        ),
        "syntheticBoundaryOccluderAttenuatedAtLeast40Percent": (
            float(synthetic["occluderAttenuation"]) >= 0.40
        ),
        "workloadMaskingP95Within20Ms": workload_p95 <= 20.0,
        "geometryCacheReused": mask_cache_info()["hits"] > 0,
    }
    payload = {
        "schemaVersion": 1,
        "reportType": "conservative_occlusion_mask",
        "generatedAt": datetime.now(UTC).isoformat(),
        "configuration": {
            "dataset": str(args.dataset.relative_to(root)),
            "datasetSha256": file_sha256(args.dataset),
            "modelSha256": status.actual_sha256,
            "provider": "opencv-cpu",
            "runsPerCase": args.runs,
            "selectedCaseCount": len(selected_cases),
            "licensedParsingModelInstalled": False,
        },
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "opencv": cv2.__version__,
        },
        "summary": {
            "detectedRealCases": len(detected_rows),
            "workloadMaskingP95Ms": round(workload_p95, 3),
            "maximumCaseMaskingP95Ms": round(maximum_case_p95, 3),
            "gates": gates,
            "passed": all(gates.values()),
        },
        "synthetic": synthetic,
        "rows": rows,
        "cache": mask_cache_info(),
        "limitations": [
            "This is a conservative geometry and edge fallback, not semantic face parsing.",
            "Synthetic occluder retention is an engineering check and not a human quality review.",
            (
                "Hands, transparent glasses, fine hair and fully internal occluders require a "
                "licensed parsing model and blind review."
            ),
        ],
    }
    write_json(args.output, payload)
    print(json.dumps({"output": str(args.output), "summary": payload["summary"]}, indent=2))


if __name__ == "__main__":
    main()
