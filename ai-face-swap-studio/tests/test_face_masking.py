from __future__ import annotations

import numpy as np

from worker.app.face_detection import DetectedFace
from worker.app.face_masking import build_face_mask, clear_mask_cache, mask_cache_info


def face(x: float = 40, y: float = 24, size: float = 120) -> DetectedFace:
    return DetectedFace(
        (x, y, size, size * 1.2),
        np.asarray(
            [
                [x + size * 0.3, y + size * 0.39],
                [x + size * 0.7, y + size * 0.39],
                [x + size * 0.5, y + size * 0.61],
                [x + size * 0.35, y + size * 0.83],
                [x + size * 0.65, y + size * 0.83],
            ],
            dtype=np.float32,
        ),
        0.97,
    )


def test_conservative_mask_keeps_background_zero_and_uses_geometry_cache() -> None:
    clear_mask_cache()
    target = np.full((210, 210, 3), (132, 156, 184), dtype=np.uint8)

    first, first_diagnostics = build_face_mask(target, face(), 68)
    second, second_diagnostics = build_face_mask(target, face(), 68)

    assert first.shape == target.shape[:2]
    assert np.array_equal(first, second)
    assert first[0, 0] == 0
    assert first_diagnostics.cache_hit is False
    assert second_diagnostics.cache_hit is True
    assert mask_cache_info()["hits"] == 1


def test_boundary_connected_occluder_is_removed_from_swap_mask() -> None:
    plain = np.full((210, 210, 3), (132, 156, 184), dtype=np.uint8)
    occluded = plain.copy()
    occluded[92:124, :105] = (18, 18, 18)
    detected = face()

    plain_mask, _ = build_face_mask(plain, detected, 68)
    occluded_mask, diagnostics = build_face_mask(occluded, detected, 68)

    assert diagnostics.protected_pixels > 0
    assert float(occluded_mask[96:120, 68:100].mean()) < float(
        plain_mask[96:120, 68:100].mean()
    )
    assert int((occluded_mask > 16).sum()) >= round(int((plain_mask > 16).sum()) * 0.45)


def test_disabled_mask_uses_documented_geometry_only_fallback() -> None:
    target = np.full((210, 210, 3), (132, 156, 184), dtype=np.uint8)

    mask, diagnostics = build_face_mask(target, face(), 68, enabled=False)

    assert np.any(mask)
    assert diagnostics.strategy == "geometry-only-v1"
    assert diagnostics.reason == "occlusion_mask_disabled"
    assert diagnostics.protected_pixels == 0
