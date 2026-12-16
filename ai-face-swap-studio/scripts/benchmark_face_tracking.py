#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import platform
import random
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

from backend.app.config import get_settings
from backend.app.model_registry import ModelRegistry
from worker.app.face_detection import DetectedFace, YuNetFaceDetector
from worker.app.face_tracking import FaceTracker, select_tracked_faces

if __package__:
    from .benchmark_engine import percentile
else:
    from benchmark_engine import percentile


CASES = {
    "two_faces": 2,
    "four_faces": 4,
    "eight_faces": 8,
    "four_similar_faces": 4,
}


def shifted(face: DetectedFace, dx: float, dy: float) -> DetectedFace:
    x, y, width, height = face.box
    return DetectedFace(
        (x + dx, y + dy, width, height),
        face.landmarks + np.asarray([dx, dy], dtype=np.float32),
        face.score,
    )


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Benchmark stable multi-face tracking")
    parser.add_argument(
        "--input-root",
        type=Path,
        default=root / "storage/data/benchmarks/input-boundaries-20260817/inputs",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=root / "storage/data/benchmarks/face-tracking-m1-20260817.json",
    )
    args = parser.parse_args()
    settings = get_settings()
    status = ModelRegistry(settings).verify(settings.face_detector_model_id)
    if not status.verified or not status.actual_sha256:
        raise SystemExit("face detector model is not installed and verified")
    detector = YuNetFaceDetector(
        Path(status.path),
        detector_version=status.actual_sha256,
        dynamic=True,
        result_cache_size=0,
    )

    rows: list[dict[str, Any]] = []
    all_costs: list[float] = []
    detected_by_case: dict[str, tuple[list[DetectedFace], tuple[int, int]]] = {}
    for case_id, expected_count in CASES.items():
        path = args.input_root / f"{case_id}.jpg"
        with Image.open(path) as source:
            image = source.convert("RGB")
        rgb = np.asarray(image)
        low_faces, _ = detector._detect_at_side(rgb, 640)
        high_faces, _ = detector._detect_at_side(rgb, 1600)
        low_initial = FaceTracker().update(list(reversed(low_faces)), image.size)
        high_initial = FaceTracker().update(high_faces, image.size)
        tracker = FaceTracker()
        first = tracker.update(list(reversed(high_faces)), image.size)
        stable = True
        costs = [first.matching_cost_ms]
        for frame_index in range(1, 21):
            moved = [
                shifted(
                    face,
                    ((frame_index + index) % 3) - 1,
                    ((frame_index * 2 + index) % 3) - 1,
                )
                for index, face in enumerate(high_faces)
            ]
            random.Random(frame_index).shuffle(moved)
            result = tracker.update(moved, image.size)
            costs.append(result.matching_cost_ms)
            stable = stable and result.decision == "pass" and result.face_ids == first.face_ids
        all_costs.extend(costs)
        detected_by_case[case_id] = (high_faces, image.size)
        rows.append(
            {
                "caseId": case_id,
                "expectedFaces": expected_count,
                "lowResolutionFaces": len(low_faces),
                "highResolutionFaces": len(high_faces),
                "resolutionStableIds": set(low_initial.face_ids) == set(high_initial.face_ids),
                "shuffledTwentyFrameIdsStable": stable,
                "matchingCostP95Ms": round(percentile(costs, 0.95), 6),
                "faceIds": list(first.face_ids),
            }
        )

    two_faces, image_size = detected_by_case["two_faces"]
    entry_tracker = FaceTracker()
    entry_tracker.update(two_faces, image_size)
    new_face = shifted(two_faces[0], image_size[0] * 0.65, image_size[1] * 0.45)
    entry_result = entry_tracker.update([shifted(two_faces[0], 2, 1), new_face], image_size)
    occlusion_tracker = FaceTracker()
    occlusion_first = occlusion_tracker.update(two_faces, image_size)
    occlusion_result = occlusion_tracker.update([shifted(two_faces[0], 2, 1)], image_size)
    try:
        select_tracked_faces(occlusion_result, [occlusion_first.face_ids[0]])
    except RuntimeError as exc:
        missing_selection_error = str(exc)
    else:
        missing_selection_error = None

    crossing_tracker = FaceTracker(maximum_cost=1.2, ambiguity_margin=0.2)
    crossing_tracker.update(two_faces, image_size)
    first_center = np.asarray([two_faces[0].box[0] + two_faces[0].box[2] / 2, two_faces[0].box[1]])
    second_center = np.asarray([two_faces[1].box[0] + two_faces[1].box[2] / 2, two_faces[1].box[1]])
    midpoint_x = float((first_center[0] + second_center[0]) / 2)
    crossing_faces = [
        shifted(two_faces[0], midpoint_x - first_center[0] - 5, 0),
        shifted(two_faces[1], midpoint_x - second_center[0] + 5, 0),
    ]
    crossing_result = crossing_tracker.update(crossing_faces, image_size)

    gates = {
        "twoFourEightAndSimilarCountsCorrect": all(
            row["lowResolutionFaces"] == row["expectedFaces"]
            and row["highResolutionFaces"] == row["expectedFaces"]
            for row in rows
        ),
        "resolutionStableIds": all(row["resolutionStableIds"] for row in rows),
        "shuffledTrackingStable": all(row["shuffledTwentyFrameIdsStable"] for row in rows),
        "similarFacesStable": next(row for row in rows if row["caseId"] == "four_similar_faces")[
            "shuffledTwentyFrameIdsStable"
        ],
        "entryExitRequiresConfirmation": entry_result.decision == "confirm",
        "occlusionRequiresConfirmation": occlusion_result.decision == "confirm",
        "crossingRequiresConfirmation": crossing_result.decision == "confirm",
        "missingSelectionNeverSubstituted": missing_selection_error == "face_tracking_lost",
        "matchingP95Below2Ms": percentile(all_costs, 0.95) < 2.0,
    }
    payload = {
        "schemaVersion": 1,
        "reportType": "stable_multiface_tracking",
        "generatedAt": datetime.now(UTC).isoformat(),
        "configuration": {
            "cases": list(CASES),
            "resolutionComparison": [640, 1600],
            "jitterFramesPerCase": 20,
            "modelSha256": status.actual_sha256,
            "embedding": "unavailable",
        },
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "opencv": cv2.__version__,
        },
        "summary": {
            "cases": len(rows),
            "trackedFrames": len(rows) * 20,
            "matchingP50Ms": round(percentile(all_costs, 0.5), 6),
            "matchingP95Ms": round(percentile(all_costs, 0.95), 6),
            "gates": gates,
            "engineeringGatesPassed": all(gates.values()),
            "releaseStatus": "experimental",
        },
        "guardrailScenarios": {
            "entryExit": {
                "decision": entry_result.decision,
                "reason": entry_result.reason,
                "missingSelectionError": missing_selection_error,
            },
            "occlusion": {
                "decision": occlusion_result.decision,
                "reason": occlusion_result.reason,
            },
            "crossing": {
                "decision": crossing_result.decision,
                "reason": crossing_result.reason,
            },
        },
        "rows": rows,
        "limitations": [
            "No licensed face embedding is available; ambiguous identity matches fail closed.",
            "Frame motion, entry, exit and crossing are deterministic geometry simulations.",
            "A real independently reviewed video identity holdout is still required.",
        ],
    }
    write_json(args.output, payload)
    print(json.dumps({"output": str(args.output), "summary": payload["summary"]}, indent=2))


if __name__ == "__main__":
    main()
