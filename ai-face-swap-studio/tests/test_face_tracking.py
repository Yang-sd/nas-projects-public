from __future__ import annotations

import random

import numpy as np
import pytest

from worker.app.face_detection import DetectedFace
from worker.app.face_tracking import FaceTracker, select_tracked_faces, static_face_id


def face(x: float, y: float, size: float = 80) -> DetectedFace:
    return DetectedFace(
        (x, y, size, size * 1.2),
        np.asarray(
            [
                [x + size * 0.3, y + size * 0.4],
                [x + size * 0.7, y + size * 0.4],
                [x + size * 0.5, y + size * 0.62],
                [x + size * 0.34, y + size * 0.86],
                [x + size * 0.66, y + size * 0.86],
            ],
            dtype=np.float32,
        ),
        0.96,
    )


def jitter(value: DetectedFace, dx: float, dy: float) -> DetectedFace:
    x, y, width, height = value.box
    return DetectedFace(
        (x + dx, y + dy, width, height),
        value.landmarks + np.asarray([dx, dy], dtype=np.float32),
        value.score,
    )


def test_static_face_id_is_resolution_stable_for_equivalent_geometry() -> None:
    original = face(100, 80)
    scaled = DetectedFace(
        tuple(value * 2 for value in original.box),
        original.landmarks * 2,
        original.score,
    )

    assert static_face_id(original, (800, 600)) == static_face_id(scaled, (1600, 1200))


@pytest.mark.parametrize("count", [2, 4, 8])
def test_tracker_keeps_spatial_ids_for_shuffled_multiface_frames(count: int) -> None:
    columns = 2 if count <= 4 else 4
    initial = [
        face(80 + index % columns * 180, 60 + index // columns * 180) for index in range(count)
    ]
    shuffled = initial.copy()
    random.Random(17).shuffle(shuffled)
    tracker = FaceTracker()
    first = tracker.update(shuffled, (900, 600))
    moved = [jitter(value, 3, 2) for value in reversed(initial)]
    second = tracker.update(moved, (900, 600))

    assert first.decision == "pass"
    assert second.decision == "pass"
    assert second.face_ids == first.face_ids
    assert len(second.faces) == count


def test_tracker_requires_confirmation_for_ambiguous_crossing() -> None:
    tracker = FaceTracker(maximum_cost=1.2, ambiguity_margin=0.2)
    tracker.update([face(100, 100), face(240, 100)], (500, 400))

    crossing = tracker.update([face(165, 100), face(175, 100)], (500, 400))

    assert crossing.decision == "confirm"
    assert crossing.reason == "ambiguous_face_tracking"


def test_tracker_reports_entry_exit_and_never_substitutes_missing_selection() -> None:
    tracker = FaceTracker()
    first = tracker.update([face(80, 80), face(260, 80)], (600, 400))
    selected = [first.face_ids[1]]

    changed = tracker.update([face(84, 82), face(440, 220)], (600, 400))

    assert changed.decision == "confirm"
    assert changed.reason == "face_exit_and_entry"
    with pytest.raises(RuntimeError, match="face_tracking_lost"):
        select_tracked_faces(changed, selected)
