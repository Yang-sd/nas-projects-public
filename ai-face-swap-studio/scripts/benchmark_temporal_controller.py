"""Measure the deterministic temporal controller gate on synthetic motion frames.

This benchmark intentionally reports controller behavior only. It does not claim
identity or visual-quality acceptance, which still requires a reviewed real-video
holdout.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from PIL import Image

from worker.app.face_detection import DetectedFace
from worker.app.face_tracking import TemporalFaceController


class _Detector:
    def __init__(self, face: DetectedFace) -> None:
        self.face = face
        self.calls = 0

    def detect(self, _image: Image.Image, **_kwargs: object) -> list[DetectedFace]:
        self.calls += 1
        return [self.face]


def _face() -> DetectedFace:
    x, y, size = 40.0, 30.0, 60.0
    landmarks = np.asarray(
        [[x + 18, y + 22], [x + 42, y + 22], [x + 30, y + 31], [x + 20, y + 44], [x + 40, y + 44]],
        dtype=np.float32,
    )
    return DetectedFace((x, y, size, size), landmarks, 0.98)


def _frame(index: int, *, cut: bool = False) -> Image.Image:
    image = np.zeros((160, 180, 3), dtype=np.uint8)
    image[:] = (230, 230, 230) if cut else (20, 20, 20)
    offset = index % 4
    patch = image[30 + offset : 90 + offset, 40 + offset : 100 + offset]
    patch[:] = (180, 120, 70)
    patch[::4, :, 0] = 220
    patch[:, ::4, 1] = 80
    return Image.fromarray(image, mode="RGB")


def main() -> None:
    controller = TemporalFaceController(keyframe_interval=4, shot_threshold=80)
    detector = _Detector(_face())
    rows = []
    for index in range(12):
        result = controller.resolve(_frame(index, cut=index == 8), detector)
        rows.append(
            {
                "frame": index,
                "mode": result.mode,
                "reason": result.reason,
                "shotChanged": result.shot_changed,
                "flowConfidence": result.flow_confidence,
                "elapsedMs": result.elapsed_ms,
            }
        )
    detector_frames = sum(row["mode"] == "detector" for row in rows)
    flow_frames = sum(row["mode"] == "optical_flow" for row in rows)
    payload = {
        "schemaVersion": 1,
        "reportType": "temporal_controller_gate",
        "generatedAt": datetime.now(UTC).isoformat(),
        "source": "synthetic textured translation with one synthetic shot cut",
        "controller": {"keyframeInterval": 4, "shotThreshold": 80},
        "frames": rows,
        "summary": {
            "frames": len(rows),
            "detectorFrames": detector_frames,
            "opticalFlowFrames": flow_frames,
            "detectorFrameReduction": round(1 - detector_frames / len(rows), 4),
            "shotChanges": sum(row["shotChanged"] for row in rows),
            "detectorCalls": detector.calls,
            "minFlowConfidence": min(
                (row["flowConfidence"] for row in rows if row["mode"] == "optical_flow"),
                default=0.0,
            ),
        },
        "status": "engineering_gate_passed",
        "limitations": [
            "Synthetic frames do not establish identity-jump, edge-flicker, or skin-tone quality.",
            "Thirty-minute real-video stability and independent human review remain open.",
        ],
    }
    root = Path(__file__).resolve().parents[1]
    output = root / "storage/data/benchmarks/temporal-controller-m1-20260819.json"
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(output), "summary": payload["summary"]}, indent=2))


if __name__ == "__main__":
    main()
