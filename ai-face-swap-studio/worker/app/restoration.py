from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from time import perf_counter
from typing import Literal

import cv2
import numpy as np

from worker.app.face_detection import DetectedFace

RestorationAdapter = Callable[[np.ndarray], np.ndarray]
IdentityVerifier = Callable[[np.ndarray, np.ndarray], float | None]
RestorationStatus = Literal["skipped", "fallback", "applied"]

RESTORATION_STRATEGY_VERSION = "conditional-restoration-gate-v1"


@dataclass(frozen=True)
class RestorationDiagnostics:
    strategy: str
    status: RestorationStatus
    reason: str
    model_id: str | None
    face_min_side: int
    sharpness: float
    identity_similarity: float | None
    elapsed_ms: float

    def as_dict(self) -> dict[str, str | int | float | None]:
        return asdict(self)


def _face_bounds(face: DetectedFace, image: np.ndarray) -> tuple[int, int, int, int]:
    x, y, width, height = face.box
    left = max(0, round(x))
    top = max(0, round(y))
    right = min(image.shape[1], round(x + width))
    bottom = min(image.shape[0], round(y + height))
    return left, top, right, bottom


def _sharpness(image: np.ndarray) -> float:
    if image.size == 0:
        return 0.0
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_32F).var())


def conditionally_restore_face(
    image: np.ndarray,
    face: DetectedFace,
    *,
    enabled: bool,
    model_id: str | None = None,
    adapter: RestorationAdapter | None = None,
    identity_verifier: IdentityVerifier | None = None,
    minimum_face_side: int = 192,
    minimum_sharpness: float = 60.0,
    minimum_identity_similarity: float = 0.92,
) -> tuple[np.ndarray, RestorationDiagnostics]:
    started = perf_counter()
    left, top, right, bottom = _face_bounds(face, image)
    roi = image[top:bottom, left:right]
    face_min_side = min(max(0, right - left), max(0, bottom - top))
    sharpness = 0.0

    def finish(
        status: RestorationStatus,
        reason: str,
        result: np.ndarray,
        similarity: float | None = None,
    ) -> tuple[np.ndarray, RestorationDiagnostics]:
        return result, RestorationDiagnostics(
            strategy=RESTORATION_STRATEGY_VERSION,
            status=status,
            reason=reason,
            model_id=model_id or None,
            face_min_side=face_min_side,
            sharpness=round(sharpness, 3),
            identity_similarity=(round(similarity, 6) if similarity is not None else None),
            elapsed_ms=round((perf_counter() - started) * 1000, 3),
        )

    if not enabled:
        return finish("skipped", "restoration_disabled", image)
    sharpness = _sharpness(roi)
    if roi.size == 0:
        return finish("fallback", "face_region_invalid", image)
    needs_restoration = face_min_side < minimum_face_side or sharpness < minimum_sharpness
    if not needs_restoration:
        return finish("skipped", "restoration_not_needed", image)
    if not model_id or adapter is None:
        return finish("skipped", "restoration_model_unavailable", image)
    if identity_verifier is None:
        return finish("fallback", "identity_verifier_unavailable", image)
    try:
        candidate = adapter(roi.copy())
    except Exception:
        return finish("fallback", "restoration_adapter_failed", image)
    if not isinstance(candidate, np.ndarray) or candidate.shape != roi.shape:
        return finish("fallback", "restoration_output_invalid", image)
    try:
        similarity = identity_verifier(roi, candidate)
    except Exception:
        return finish("fallback", "identity_verifier_failed", image)
    if similarity is None:
        return finish("fallback", "identity_verifier_unavailable", image)
    similarity = float(similarity)
    if not np.isfinite(similarity) or similarity < minimum_identity_similarity:
        return finish("fallback", "identity_drift", image, similarity)

    mask = np.zeros(roi.shape[:2], dtype=np.uint8)
    center = (max(0, roi.shape[1] // 2), max(0, roi.shape[0] // 2))
    axes = (max(1, round(roi.shape[1] * 0.46)), max(1, round(roi.shape[0] * 0.48)))
    cv2.ellipse(mask, center, axes, 0, 0, 360, 255, -1, cv2.LINE_AA)
    feather = max(3, round(face_min_side * 0.04))
    if feather % 2 == 0:
        feather += 1
    mask = cv2.GaussianBlur(mask, (feather, feather), 0)
    alpha = (mask.astype(np.float32) / 255.0 * 0.75)[:, :, None]
    blended = np.clip(
        roi.astype(np.float32) * (1 - alpha) + candidate.astype(np.float32) * alpha,
        0,
        255,
    ).astype(np.uint8)
    result = image.copy()
    result[top:bottom, left:right] = blended
    return finish("applied", "identity_verified", result, similarity)
