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
from worker.app.landmark_engine import (
    _clamped_box,
    _face_mask,
    _match_lab_color,
    _match_local_detail,
    _trusted_skin_mask,
)

if __package__:
    from .benchmark_engine import file_sha256, percentile
else:
    from benchmark_engine import file_sha256, percentile


def translated(face: DetectedFace, left: int, top: int) -> DetectedFace:
    offset = np.asarray([left, top], dtype=np.float32)
    return DetectedFace(
        (face.box[0] - left, face.box[1] - top, face.box[2], face.box[3]),
        face.landmarks - offset,
        face.score,
    )


def color_cast(target: np.ndarray) -> np.ndarray:
    multiplier = np.asarray([0.72, 1.08, 1.22], dtype=np.float32)
    offset = np.asarray([-8, 3, 9], dtype=np.float32)
    return np.clip(target.astype(np.float32) * multiplier + offset, 0, 255).astype(np.uint8)


def delta_e76(candidate: np.ndarray, target: np.ndarray, selected: np.ndarray) -> float:
    candidate_lab = cv2.cvtColor(candidate, cv2.COLOR_BGR2LAB).astype(np.float32)
    target_lab = cv2.cvtColor(target, cv2.COLOR_BGR2LAB).astype(np.float32)
    return float(np.linalg.norm(candidate_lab[selected] - target_lab[selected], axis=1).mean())


def run_pair(
    source: np.ndarray,
    target: np.ndarray,
    face: DetectedFace,
    mask: np.ndarray,
    runs: int,
) -> dict[str, Any]:
    trusted = _trusted_skin_mask(target, face, mask)
    selected = trusted > 64
    legacy_times: list[float] = []
    adaptive_times: list[float] = []
    legacy = source
    adaptive = source
    for index in range(runs):
        if index % 2 == 0:
            started = perf_counter()
            legacy = _match_lab_color(source, target, mask)
            legacy_times.append((perf_counter() - started) * 1000)
            started = perf_counter()
            adaptive = _match_lab_color(
                source, target, mask, trusted_mask=trusted, adaptive=True
            )
            adaptive = _match_local_detail(adaptive, target, mask, trusted)
            adaptive_times.append((perf_counter() - started) * 1000)
        else:
            started = perf_counter()
            adaptive = _match_lab_color(
                source, target, mask, trusted_mask=trusted, adaptive=True
            )
            adaptive = _match_local_detail(adaptive, target, mask, trusted)
            adaptive_times.append((perf_counter() - started) * 1000)
            started = perf_counter()
            legacy = _match_lab_color(source, target, mask)
            legacy_times.append((perf_counter() - started) * 1000)
    outside = mask == 0
    return {
        "trustedPixels": int(selected.sum()),
        "legacyDeltaE76": round(delta_e76(legacy, target, selected), 4),
        "adaptiveDeltaE76": round(delta_e76(adaptive, target, selected), 4),
        "legacyP95Ms": round(percentile(legacy_times, 0.95), 3),
        "adaptiveP95Ms": round(percentile(adaptive_times, 0.95), 3),
        "adaptiveOutsideMaskChangedPixels": int(
            (np.any(adaptive != source, axis=2) & outside).sum()
        ),
        "legacyTimes": legacy_times,
        "adaptiveTimes": adaptive_times,
    }


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Benchmark trusted-skin adaptive color matching")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=root / "storage/data/benchmarks/datasets/public-domain-v1-expanded.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=root / "storage/data/benchmarks/adaptive-color-m1-20260817.json",
    )
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    settings = get_settings()
    model = ModelRegistry(settings).verify(settings.face_detector_model_id)
    if not model.verified or not model.actual_sha256:
        raise SystemExit("face detector model is not installed and verified")
    detector = YuNetFaceDetector(
        Path(model.path), detector_version=model.actual_sha256, dynamic=True, result_cache_size=24
    )
    dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
    cases = [case for case in dataset["cases"] if case.get("mediaType") == "image"][:20]
    rows: list[dict[str, Any]] = []
    adaptive_timings: list[float] = []
    for case in cases:
        with Image.open(root / case["source"]["path"]) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
        faces = detector.detect(
            image, cache_identity=f"dataset-sha256:{case['source']['sha256']}"
        )
        if not faces:
            rows.append({"caseId": case["id"], "detected": False})
            continue
        face = faces[0]
        left, top, right, bottom = _clamped_box(face, image.size)
        target = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)[top:bottom, left:right]
        local_face = translated(face, left, top)
        mask = _face_mask(local_face, (target.shape[1], target.shape[0]), 68)
        row = run_pair(color_cast(target), target, local_face, mask, args.runs)
        adaptive_timings.extend(row.pop("adaptiveTimes"))
        row.pop("legacyTimes")
        rows.append({"caseId": case["id"], "detected": True, **row})

    synthetic_target = np.full((240, 220, 3), (98, 148, 194), dtype=np.uint8)
    synthetic_face = DetectedFace(
        (38, 26, 144, 174),
        np.asarray([[82, 92], [138, 92], [110, 125], [88, 166], [132, 166]], np.float32),
        0.99,
    )
    synthetic_mask = _face_mask(synthetic_face, (220, 240), 68)
    synthetic_source = color_cast(synthetic_target)
    synthetic_target[42:92, 54:166] = 255
    synthetic = run_pair(
        synthetic_source, synthetic_target, synthetic_face, synthetic_mask, args.runs
    )
    adaptive_timings.extend(synthetic.pop("adaptiveTimes"))
    synthetic.pop("legacyTimes")

    detected = [row for row in rows if row.get("detected")]
    workload_p95 = percentile(adaptive_timings, 0.95) if adaptive_timings else 0.0
    gates = {
        "realCasesDetected": len(detected) >= 15,
        "realTrustedDeltaENotWorseByMoreThan1": all(
            float(row["adaptiveDeltaE76"]) <= float(row["legacyDeltaE76"]) + 1.0
            for row in detected
        ),
        "syntheticHighlightDeltaEImprovedAtLeast20Percent": (
            float(synthetic["adaptiveDeltaE76"])
            <= float(synthetic["legacyDeltaE76"]) * 0.8
        ),
        "outsideMaskUnchanged": all(
            int(row["adaptiveOutsideMaskChangedPixels"]) == 0 for row in detected
        ),
        "adaptiveWorkloadP95Within45Ms": workload_p95 <= 45.0,
    }
    payload = {
        "schemaVersion": 1,
        "reportType": "trusted_skin_adaptive_color",
        "generatedAt": datetime.now(UTC).isoformat(),
        "configuration": {
            "dataset": str(args.dataset.relative_to(root)),
            "datasetSha256": file_sha256(args.dataset),
            "modelSha256": model.actual_sha256,
            "provider": "opencv-cpu",
            "runsPerCase": args.runs,
        },
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "opencv": cv2.__version__,
        },
        "summary": {
            "detectedRealCases": len(detected),
            "adaptiveWorkloadP95Ms": round(workload_p95, 3),
            "gates": gates,
            "passed": all(gates.values()),
        },
        "syntheticHighlight": synthetic,
        "rows": rows,
        "limitations": [
            "Color casts and the broad highlight are deterministic derived stress conditions.",
            "Delta E on trusted pixels is not a human naturalness or identity score.",
            (
                "Neck tone, mixed lighting, compression grain and plastic appearance still need "
                "blind review."
            ),
        ],
    }
    write_json(args.output, payload)
    print(json.dumps({"output": str(args.output), "summary": payload["summary"]}, indent=2))


if __name__ == "__main__":
    main()
