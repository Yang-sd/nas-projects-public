from __future__ import annotations

import cv2
import numpy as np

from worker.app.face_detection import DetectedFace
from worker.app.landmark_engine import _match_lab_color, _match_local_detail, _trusted_skin_mask


def face() -> DetectedFace:
    return DetectedFace(
        (24, 18, 112, 136),
        np.asarray([[58, 70], [102, 70], [80, 96], [62, 126], [98, 126]], np.float32),
        0.98,
    )


def test_trusted_skin_mask_excludes_hair_eyes_mouth_and_highlight() -> None:
    target = np.full((176, 168, 3), (120, 150, 185), dtype=np.uint8)
    target[30:55, 35:132] = (25, 28, 32)
    target[82:96, 72:88] = (255, 255, 255)
    mask = np.zeros(target.shape[:2], dtype=np.uint8)
    cv2.ellipse(mask, (80, 92), (52, 70), 0, 0, 360, 255, -1)

    trusted = _trusted_skin_mask(target, face(), mask)

    assert trusted[40, 80] == 0
    assert trusted[70, 58] == 0
    assert trusted[126, 80] == 0
    assert trusted[88, 80] == 0
    assert trusted[105, 55] == 255


def test_adaptive_lab_transfer_ignores_broad_highlight_outlier() -> None:
    source = np.full((160, 160, 3), (170, 110, 85), dtype=np.uint8)
    target = np.full((160, 160, 3), (95, 145, 190), dtype=np.uint8)
    target[20:70, 20:140] = 255
    mask = np.full((160, 160), 255, dtype=np.uint8)
    trusted = np.full((160, 160), 255, dtype=np.uint8)
    trusted[20:70, 20:140] = 0

    adaptive = _match_lab_color(
        source, target, mask, trusted_mask=trusted, adaptive=True, mode="lab_stats"
    )
    target_lab = cv2.cvtColor(target, cv2.COLOR_BGR2LAB)
    adaptive_lab = cv2.cvtColor(adaptive, cv2.COLOR_BGR2LAB)

    sample = trusted > 0
    assert np.abs(adaptive_lab[sample].mean(axis=0) - target_lab[sample].mean(axis=0)).max() < 3


def test_detail_match_is_bounded_and_leaves_mask_outside_unchanged() -> None:
    source = np.full((96, 96, 3), 128, dtype=np.uint8)
    target = source.copy()
    target[20:76:2, 20:76] = 155
    mask = np.zeros((96, 96), dtype=np.uint8)
    mask[16:80, 16:80] = 255
    trusted = mask.copy()

    matched = _match_local_detail(source, target, mask, trusted)

    assert np.any(matched[16:80, 16:80] != source[16:80, 16:80])
    assert np.array_equal(matched[mask == 0], source[mask == 0])
