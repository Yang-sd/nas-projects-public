from __future__ import annotations

import cv2
import numpy as np

from worker.app.face_detection import DetectedFace
from worker.app.restoration import conditionally_restore_face


def face(size: float = 96) -> DetectedFace:
    return DetectedFace(
        (32, 24, size, size),
        np.asarray([[54, 60], [98, 60], [76, 78], [58, 102], [94, 102]], np.float32),
        0.98,
    )


def soft_image() -> np.ndarray:
    image = np.full((180, 180, 3), 126, dtype=np.uint8)
    cv2.circle(image, (80, 74), 26, (140, 132, 124), -1)
    return cv2.GaussianBlur(image, (9, 9), 3)


def test_disabled_or_missing_model_is_pixel_identical() -> None:
    image = soft_image()

    disabled, disabled_diagnostics = conditionally_restore_face(
        image, face(), enabled=False
    )
    missing, missing_diagnostics = conditionally_restore_face(
        image, face(), enabled=True
    )

    assert np.array_equal(disabled, image)
    assert disabled is image
    assert disabled_diagnostics.reason == "restoration_disabled"
    assert np.array_equal(missing, image)
    assert missing is image
    assert missing_diagnostics.reason == "restoration_model_unavailable"


def test_identity_drift_rejects_candidate_and_keeps_unrestored_result() -> None:
    image = soft_image()

    result, diagnostics = conditionally_restore_face(
        image,
        face(),
        enabled=True,
        model_id="test-restorer",
        adapter=lambda roi: np.clip(roi.astype(np.int16) + 24, 0, 255).astype(np.uint8),
        identity_verifier=lambda _before, _after: 0.84,
    )

    assert np.array_equal(result, image)
    assert result is image
    assert diagnostics.status == "fallback"
    assert diagnostics.reason == "identity_drift"
    assert diagnostics.identity_similarity == 0.84


def test_verified_candidate_changes_only_face_roi() -> None:
    image = soft_image()

    result, diagnostics = conditionally_restore_face(
        image,
        face(),
        enabled=True,
        model_id="test-restorer",
        adapter=lambda roi: cv2.detailEnhance(roi, sigma_s=10, sigma_r=0.15),
        identity_verifier=lambda _before, _after: 0.97,
    )

    assert diagnostics.status == "applied"
    assert diagnostics.reason == "identity_verified"
    assert np.any(result[24:120, 32:128] != image[24:120, 32:128])
    assert np.array_equal(result[:20], image[:20])
    assert np.array_equal(result[:, :24], image[:, :24])


def test_sharp_large_face_does_not_invoke_adapter() -> None:
    image = np.indices((260, 260)).sum(axis=0).astype(np.uint8)
    image = np.repeat(image[:, :, None], 3, axis=2)
    called = False

    def adapter(roi: np.ndarray) -> np.ndarray:
        nonlocal called
        called = True
        return roi

    result, diagnostics = conditionally_restore_face(
        image,
        face(210),
        enabled=True,
        model_id="test-restorer",
        adapter=adapter,
        identity_verifier=lambda _before, _after: 1.0,
    )

    assert np.array_equal(result, image)
    assert diagnostics.reason == "restoration_not_needed"
    assert called is False
