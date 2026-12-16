from __future__ import annotations

from dataclasses import asdict, dataclass
from functools import lru_cache
from hashlib import sha256

import cv2
import numpy as np

from worker.app.face_detection import DetectedFace

MASK_STRATEGY_VERSION = "conservative-occlusion-v1"


@dataclass(frozen=True)
class MaskDiagnostics:
    strategy: str
    fallback: bool
    reason: str | None
    protected_pixels: int
    mask_pixels: int
    cache_hit: bool

    def as_dict(self) -> dict[str, str | bool | int | None]:
        return asdict(self)


def _odd(value: int) -> int:
    value = max(3, value)
    return value if value % 2 else value + 1


def _geometry_key(
    image_size: tuple[int, int], face: DetectedFace, blend: int
) -> tuple[int, ...]:
    return (
        *image_size,
        *(round(value) for value in face.box),
        *(round(float(value) * 4) for value in face.landmarks.reshape(-1)),
        int(blend),
    )


@lru_cache(maxsize=128)
def _cached_geometry_mask(key: tuple[int, ...]) -> bytes:
    image_width, image_height, x, y, width, height, *remaining = key
    blend = remaining[-1]
    landmarks = np.asarray(remaining[:-1], dtype=np.float32).reshape(5, 2) / 4
    right_eye, left_eye = landmarks[:2]
    eye_delta = left_eye - right_eye
    angle = float(np.degrees(np.arctan2(eye_delta[1], eye_delta[0])))

    # Keep the swap below the likely hairline and inside the jaw. This is intentionally
    # conservative when no licensed face-parsing model is installed.
    center = (round(x + width * 0.5), round(y + height * 0.54))
    axes = (max(1, round(width * 0.46)), max(1, round(height * 0.53)))
    mask = np.zeros((image_height, image_width), dtype=np.uint8)
    cv2.ellipse(mask, center, axes, angle, 0, 360, 255, -1, cv2.LINE_AA)

    face_scale = max(1, min(width, height))
    close_size = _odd(round(face_scale * 0.012))
    if close_size > 3:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (close_size, close_size))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    feather = _odd(round(face_scale * (0.012 + max(0, min(100, blend)) / 2800)))
    mask = cv2.GaussianBlur(mask, (feather, feather), 0)
    return mask.tobytes()


def _geometry_mask(
    image_size: tuple[int, int], face: DetectedFace, blend: int
) -> tuple[np.ndarray, bool]:
    key = _geometry_key(image_size, face, blend)
    before = _cached_geometry_mask.cache_info().hits
    payload = _cached_geometry_mask(key)
    cache_hit = _cached_geometry_mask.cache_info().hits > before
    width, height = image_size
    return np.frombuffer(payload, dtype=np.uint8).reshape(height, width).copy(), cache_hit


def clear_mask_cache() -> None:
    _cached_geometry_mask.cache_clear()


def mask_cache_info() -> dict[str, int]:
    info = _cached_geometry_mask.cache_info()
    return {"hits": info.hits, "misses": info.misses, "size": info.currsize, "maxSize": 128}


def _foreground_protection(target_bgr: np.ndarray, base_mask: np.ndarray) -> np.ndarray:
    maximum_analysis_side = 256
    if max(target_bgr.shape[:2]) > maximum_analysis_side:
        scale = maximum_analysis_side / max(target_bgr.shape[:2])
        analysis_size = (
            max(1, round(target_bgr.shape[1] * scale)),
            max(1, round(target_bgr.shape[0] * scale)),
        )
        reduced_target = cv2.resize(target_bgr, analysis_size, interpolation=cv2.INTER_AREA)
        reduced_mask = cv2.resize(base_mask, analysis_size, interpolation=cv2.INTER_AREA)
        reduced_protection = _foreground_protection(reduced_target, reduced_mask)
        return cv2.resize(
            reduced_protection,
            (target_bgr.shape[1], target_bgr.shape[0]),
            interpolation=cv2.INTER_LINEAR,
        )
    selected = base_mask > 96
    selected_count = int(selected.sum())
    if selected_count < 256:
        return np.zeros_like(base_mask)

    gray = cv2.cvtColor(target_bgr, cv2.COLOR_BGR2GRAY)
    face_scale = max(16, round(selected_count**0.5))
    edge = cv2.Canny(gray, 48, 112, L2gradient=True) > 0
    edge_kernel = _odd(round(face_scale * 0.018))
    edge = cv2.dilate(
        edge.astype(np.uint8),
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (edge_kernel, edge_kernel)),
    ) > 0

    erode_size = _odd(round(face_scale * 0.12))
    core = cv2.erode(
        selected.astype(np.uint8),
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (erode_size, erode_size)),
    ) > 0
    boundary = selected & ~core

    lab = cv2.cvtColor(target_bgr, cv2.COLOR_BGR2LAB).astype(np.int16)
    reference_pixels = lab[core]
    if len(reference_pixels) < 64:
        return (edge & boundary).astype(np.uint8) * 255
    reference = np.median(reference_pixels, axis=0)
    delta = np.abs(lab - reference)
    appearance_outlier = (delta[:, :, 0] > 34) | ((delta[:, :, 1] + delta[:, :, 2]) > 42)
    candidate = selected & (edge | appearance_outlier)

    component_count, labels, stats, _ = cv2.connectedComponentsWithStats(
        candidate.astype(np.uint8), connectivity=8
    )
    protection = np.zeros_like(selected)
    minimum_area = max(8, round(selected_count * 0.0008))
    for label in range(1, component_count):
        area = int(stats[label, cv2.CC_STAT_AREA])
        component = labels == label
        if area >= minimum_area and np.any(component & boundary):
            protection |= component

    # A broad component is more likely a lighting or background classification failure.
    # Retain edge-only protection in that case rather than punching out most of the face.
    if int(protection.sum()) > round(selected_count * 0.35):
        protection = edge & boundary
    protection &= selected
    protection = cv2.dilate(
        protection.astype(np.uint8),
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)),
    )
    return cv2.GaussianBlur(protection * 255, (5, 5), 0)


def build_face_mask(
    target_bgr: np.ndarray,
    face: DetectedFace,
    blend: int,
    *,
    enabled: bool = True,
) -> tuple[np.ndarray, MaskDiagnostics]:
    if target_bgr.ndim != 3 or target_bgr.shape[2] != 3:
        raise ValueError("mask_target_invalid")
    image_size = (target_bgr.shape[1], target_bgr.shape[0])
    base_mask, cache_hit = _geometry_mask(image_size, face, blend)
    mask_pixels = int((base_mask > 16).sum())
    if not enabled:
        return base_mask, MaskDiagnostics(
            "geometry-only-v1", False, "occlusion_mask_disabled", 0, mask_pixels, cache_hit
        )
    try:
        protection = _foreground_protection(target_bgr, base_mask)
        protected_pixels = int((protection > 32).sum())
        mask = cv2.subtract(base_mask, cv2.min(base_mask, protection))
        if int((mask > 32).sum()) < max(128, round(mask_pixels * 0.45)):
            raise RuntimeError("mask_too_small")
        return mask, MaskDiagnostics(
            MASK_STRATEGY_VERSION,
            False,
            None,
            protected_pixels,
            int((mask > 16).sum()),
            cache_hit,
        )
    except (cv2.error, RuntimeError, ValueError):
        return base_mask, MaskDiagnostics(
            "geometry-only-v1", True, "foreground_protection_failed", 0, mask_pixels, cache_hit
        )


def mask_fingerprint(mask: np.ndarray) -> str:
    return sha256(mask.tobytes()).hexdigest()
