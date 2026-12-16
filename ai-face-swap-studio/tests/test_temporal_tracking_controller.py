from __future__ import annotations

import numpy as np
from PIL import Image

from worker.app.face_detection import DetectedFace
from worker.app.face_tracking import TemporalFaceController


def face(x: float = 40, y: float = 30, size: float = 60) -> DetectedFace:
    return DetectedFace(
        (x, y, size, size),
        np.asarray(
            [
                [x + 18, y + 22],
                [x + 42, y + 22],
                [x + 30, y + 31],
                [x + 20, y + 44],
                [x + 40, y + 44],
            ],
            dtype=np.float32,
        ),
        0.98,
    )


class Detector:
    def __init__(self, faces: list[DetectedFace]) -> None:
        self.faces = faces
        self.calls = 0

    def detect(self, _image: Image.Image, **_kwargs: object) -> list[DetectedFace]:
        self.calls += 1
        return list(self.faces)


def frame(offset: int = 0, *, cut: bool = False) -> Image.Image:
    image = np.zeros((160, 180, 3), dtype=np.uint8)
    image[:] = (20, 20, 20) if not cut else (230, 230, 230)
    patch = image[30 + offset:90 + offset, 40 + offset:100 + offset]
    patch[:] = (180, 120, 70)
    patch[::4, :, 0] = 220
    patch[:, ::4, 1] = 80
    return Image.fromarray(image, mode="RGB")


def test_intermediate_frames_use_flow_and_keyframes_redetect() -> None:
    detector = Detector([face()])
    controller = TemporalFaceController(keyframe_interval=3, shot_threshold=80)

    first = controller.resolve(frame(), detector)
    second = controller.resolve(frame(1), detector)
    third = controller.resolve(frame(2), detector)
    fourth = controller.resolve(frame(3), detector)

    assert first.mode == "detector"
    assert second.mode == "optical_flow"
    assert third.mode == "optical_flow"
    assert fourth.mode == "detector"
    assert detector.calls == 2


def test_shot_change_resets_to_detector_and_reports_reason() -> None:
    detector = Detector([face()])
    controller = TemporalFaceController(keyframe_interval=20, shot_threshold=10)

    controller.resolve(frame(), detector)
    changed = controller.resolve(frame(cut=True), detector)

    assert changed.mode == "detector"
    assert changed.shot_changed is True
    assert changed.reason == "shot_change"
