#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np

from worker.app.face_detection import DetectedFace
from worker.app.restoration import conditionally_restore_face


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round((len(ordered) - 1) * fraction))]


def detected_face(size: int) -> DetectedFace:
    x, y = 40.0, 32.0
    return DetectedFace(
        (x, y, float(size), float(size)),
        np.asarray(
            [
                [x + size * 0.30, y + size * 0.38],
                [x + size * 0.70, y + size * 0.38],
                [x + size * 0.50, y + size * 0.58],
                [x + size * 0.34, y + size * 0.80],
                [x + size * 0.66, y + size * 0.80],
            ],
            np.float32,
        ),
        0.98,
    )


def synthetic_image(index: int, blur: bool) -> np.ndarray:
    height = width = 288
    yy, xx = np.indices((height, width))
    base = np.stack(
        [
            92 + (xx % 31),
            118 + (yy % 37),
            142 + ((xx + yy + index * 3) % 41),
        ],
        axis=2,
    ).astype(np.uint8)
    cv2.circle(base, (128, 116), 58, (124, 156, 188), -1, cv2.LINE_AA)
    return cv2.GaussianBlur(base, (11, 11), 3) if blur else base


def run() -> dict[str, object]:
    cases = []
    elapsed = []
    for index in range(20):
        size = 72 + (index % 10) * 18
        image = synthetic_image(index, blur=index % 2 == 0)
        result, diagnostics = conditionally_restore_face(
            image,
            detected_face(size),
            enabled=True,
        )
        changed = int(np.any(result != image, axis=2).sum())
        elapsed.append(diagnostics.elapsed_ms)
        cases.append(
            {
                "id": f"synthetic-{index + 1:02d}",
                "faceMinSide": diagnostics.face_min_side,
                "sharpness": diagnostics.sharpness,
                "status": diagnostics.status,
                "reason": diagnostics.reason,
                "changedPixels": changed,
                "elapsedMs": diagnostics.elapsed_ms,
            }
        )

    image = synthetic_image(100, blur=True)

    def test_adapter(roi: np.ndarray) -> np.ndarray:
        return cv2.detailEnhance(roi, sigma_s=10, sigma_r=0.15)

    drifted, drifted_diagnostics = conditionally_restore_face(
        image,
        detected_face(96),
        enabled=True,
        model_id="synthetic-test-adapter",
        adapter=test_adapter,
        identity_verifier=lambda _before, _after: 0.84,
    )
    verified, verified_diagnostics = conditionally_restore_face(
        image,
        detected_face(96),
        enabled=True,
        model_id="synthetic-test-adapter",
        adapter=test_adapter,
        identity_verifier=lambda _before, _after: 0.97,
    )
    return {
        "reportVersion": 1,
        "generatedAt": datetime.now(UTC).isoformat(),
        "strategy": "conditional-restoration-gate-v1",
        "caseCount": len(cases),
        "cases": cases,
        "summary": {
            "missingModelPixelIdentical": all(item["changedPixels"] == 0 for item in cases),
            "missingModelSkipCount": sum(
                item["reason"] == "restoration_model_unavailable" for item in cases
            ),
            "restorationP50Ms": round(percentile(elapsed, 0.50), 3),
            "restorationP95Ms": round(percentile(elapsed, 0.95), 3),
            "identityDriftPixelIdentical": bool(np.array_equal(drifted, image)),
            "identityDriftReason": drifted_diagnostics.reason,
            "verifiedCandidateApplied": verified_diagnostics.status == "applied",
            "verifiedOutsideRoiChangedPixels": int(
                np.any(verified[:28] != image[:28], axis=2).sum()
                + np.any(verified[:, :28] != image[:, :28], axis=2).sum()
            ),
        },
        "decision": "adjust",
        "blockers": [
            "licensed restoration model unavailable",
            "independent identity verifier unavailable",
            "P-155 human identity A/B incomplete",
        ],
        "caveat": (
            "Synthetic safety-gate checks do not establish restoration quality or identity "
            "preservation on real people."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark the conditional restoration gate")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("storage/data/benchmarks/conditional-restoration-m1-20260817.json"),
    )
    arguments = parser.parse_args()
    report = run()
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
