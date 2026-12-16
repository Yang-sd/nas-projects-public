from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from dataclasses import dataclass, replace
from pathlib import Path
from threading import RLock
from typing import Literal

import cv2
import numpy as np
from PIL import Image

DETECTION_STRATEGY_VERSION = "dynamic-yunet-v1"
DetectionTaskType = Literal["image", "video", "gif"]


@dataclass(frozen=True)
class DetectedFace:
    box: tuple[float, float, float, float]
    landmarks: np.ndarray
    score: float

    @property
    def area(self) -> float:
        return self.box[2] * self.box[3]


@dataclass(frozen=True)
class DetectionResult:
    faces: tuple[DetectedFace, ...]
    attempted_sides: tuple[int, ...]
    retry_reasons: tuple[str, ...]
    cache_hit: bool
    cache_key: str | None
    strategy_version: str
    detector_version: str


@dataclass(frozen=True)
class LandmarkGeometry:
    valid: bool
    reasons: tuple[str, ...]
    roll_degrees: float
    yaw: float
    pitch: float
    template: str
    padding: tuple[float, float, float, float]


def analyze_landmark_geometry(face: DetectedFace) -> LandmarkGeometry:
    points = np.asarray(face.landmarks, dtype=np.float64)
    reasons: list[str] = []
    x, y, width, height = face.box
    if points.shape != (5, 2) or not np.isfinite(points).all():
        return LandmarkGeometry(
            False,
            ("landmarks_not_finite",),
            0.0,
            0.0,
            0.5,
            "invalid",
            (0.16, 0.18, 0.16, 0.22),
        )
    if width <= 0 or height <= 0:
        reasons.append("face_box_invalid")
    right_eye, left_eye, nose, right_mouth, left_mouth = points
    eye_vector = left_eye - right_eye
    interocular = float(np.linalg.norm(eye_vector))
    mouth_width = float(np.linalg.norm(left_mouth - right_mouth))
    safe_width = max(float(width), 1.0)
    safe_height = max(float(height), 1.0)
    if left_eye[0] <= right_eye[0]:
        reasons.append("eye_order_invalid")
    if left_mouth[0] <= right_mouth[0]:
        reasons.append("mouth_order_invalid")
    if not 0.15 <= interocular / safe_width <= 0.8:
        reasons.append("interocular_ratio_invalid")
    if not 0.08 <= mouth_width / safe_width <= 0.75:
        reasons.append("mouth_ratio_invalid")
    eye_y = float((right_eye[1] + left_eye[1]) / 2)
    mouth_y = float((right_mouth[1] + left_mouth[1]) / 2)
    if mouth_y - eye_y < safe_height * 0.12:
        reasons.append("vertical_order_invalid")
    if not eye_y - safe_height * 0.08 <= nose[1] <= mouth_y + safe_height * 0.08:
        reasons.append("nose_vertical_invalid")
    eye_min_x = min(right_eye[0], left_eye[0]) - interocular * 0.3
    eye_max_x = max(right_eye[0], left_eye[0]) + interocular * 0.3
    if not eye_min_x <= nose[0] <= eye_max_x:
        reasons.append("nose_horizontal_invalid")
    margin_x = safe_width * 0.2
    margin_y = safe_height * 0.2
    if (
        float(points[:, 0].min()) < x - margin_x
        or float(points[:, 0].max()) > x + width + margin_x
        or float(points[:, 1].min()) < y - margin_y
        or float(points[:, 1].max()) > y + height + margin_y
    ):
        reasons.append("landmarks_outside_face_box")

    roll = float(np.degrees(np.arctan2(eye_vector[1], eye_vector[0])))
    eye_center_x = float((right_eye[0] + left_eye[0]) / 2)
    yaw = float((nose[0] - eye_center_x) / max(interocular, 1.0))
    pitch = float((nose[1] - eye_y) / max(mouth_y - eye_y, 1.0))
    if yaw <= -0.18:
        template = "profile_left"
    elif yaw >= 0.18:
        template = "profile_right"
    elif pitch < 0.34:
        template = "pitch_up"
    elif pitch > 0.72:
        template = "pitch_down"
    elif abs(roll) >= 15:
        template = "rolled"
    else:
        template = "frontal"
    side_boost = min(0.16, abs(yaw) * 0.24)
    left_padding = 0.16 + (side_boost if yaw > 0 else 0)
    right_padding = 0.16 + (side_boost if yaw < 0 else 0)
    top_padding = 0.18 + min(0.08, max(0.0, 0.42 - pitch) * 0.2)
    bottom_padding = 0.22 + min(0.08, max(0.0, pitch - 0.55) * 0.2)
    return LandmarkGeometry(
        not reasons,
        tuple(reasons),
        round(roll, 6),
        round(yaw, 6),
        round(pitch, 6),
        template,
        (left_padding, top_padding, right_padding, bottom_padding),
    )


def dynamic_detection_sides(
    image_size: tuple[int, int],
    *,
    task_type: DetectionTaskType = "image",
    historical_face_ratio: float | None = None,
    initial_side: int = 640,
    retry_sides: tuple[int, ...] = (960, 1600),
    dynamic: bool = True,
    maximum_side: int = 1600,
) -> tuple[int, ...]:
    longest = max(image_size)
    if not dynamic:
        return (min(longest, maximum_side),)
    selected_initial = initial_side
    if historical_face_ratio is not None and historical_face_ratio < 0.006:
        selected_initial = max(selected_initial, 960)
    if task_type in {"video", "gif"}:
        selected_initial = min(selected_initial, 640)
    values = [selected_initial, *retry_sides, maximum_side]
    return tuple(dict.fromkeys(min(longest, maximum_side, value) for value in values if value > 0))


def detection_retry_reason(
    faces: list[DetectedFace],
    *,
    detector_scale: float,
    minimum_faces: int,
    retry_score_threshold: float,
    minimum_detector_face_side: int,
    previous_face_count: int | None,
) -> str | None:
    if len(faces) < minimum_faces:
        return "required_faces_missing"
    if any(not analyze_landmark_geometry(face).valid for face in faces):
        return "invalid_landmark_geometry"
    if any(face.score < retry_score_threshold for face in faces):
        return "low_confidence"
    if any(
        min(face.box[2], face.box[3]) * detector_scale < minimum_detector_face_side
        for face in faces
    ):
        return "small_face"
    if previous_face_count is not None and len(faces) != previous_face_count:
        return "unstable_face_count"
    return None


class YuNetFaceDetector:
    def __init__(
        self,
        model_path: Path,
        score_threshold: float = 0.82,
        nms_threshold: float = 0.3,
        top_k: int = 5000,
        max_detection_side: int = 1600,
        initial_detection_side: int = 640,
        retry_detection_sides: tuple[int, ...] = (960, 1600),
        retry_score_threshold: float = 0.9,
        minimum_detector_face_side: int = 56,
        detector_version: str = "unknown",
        dynamic: bool = True,
        result_cache_size: int = 128,
    ) -> None:
        if not model_path.is_file():
            raise RuntimeError("model_missing")
        self.detector = cv2.FaceDetectorYN.create(
            str(model_path),
            "",
            (320, 320),
            score_threshold,
            nms_threshold,
            top_k,
        )
        self.max_detection_side = max_detection_side
        self.initial_detection_side = initial_detection_side
        self.retry_detection_sides = retry_detection_sides
        self.retry_score_threshold = retry_score_threshold
        self.minimum_detector_face_side = minimum_detector_face_side
        self.detector_version = detector_version
        self.dynamic = dynamic
        self.result_cache_size = max(0, result_cache_size)
        self._result_cache: OrderedDict[str, DetectionResult] = OrderedDict()
        self._cache_hits = 0
        self._cache_misses = 0
        self._lock = RLock()

    def detect(
        self,
        image: Image.Image,
        *,
        task_type: DetectionTaskType = "image",
        historical_face_ratio: float | None = None,
        minimum_faces: int = 1,
        cache_identity: str | None = None,
    ) -> list[DetectedFace]:
        return list(
            self.detect_with_diagnostics(
                image,
                task_type=task_type,
                historical_face_ratio=historical_face_ratio,
                minimum_faces=minimum_faces,
                cache_identity=cache_identity,
            ).faces
        )

    def detect_with_diagnostics(
        self,
        image: Image.Image,
        *,
        task_type: DetectionTaskType = "image",
        historical_face_ratio: float | None = None,
        minimum_faces: int = 1,
        cache_identity: str | None = None,
    ) -> DetectionResult:
        rgb = np.asarray(image.convert("RGB"))
        image_height, image_width = rgb.shape[:2]
        sides = dynamic_detection_sides(
            (image_width, image_height),
            task_type=task_type,
            historical_face_ratio=historical_face_ratio,
            initial_side=self.initial_detection_side,
            retry_sides=self.retry_detection_sides,
            dynamic=self.dynamic,
            maximum_side=self.max_detection_side,
        )
        cache_key = self._cache_key(
            rgb,
            task_type=task_type,
            historical_face_ratio=historical_face_ratio,
            minimum_faces=minimum_faces,
            sides=sides,
            cache_identity=cache_identity,
        )
        with self._lock:
            if cache_key is not None and cache_key in self._result_cache:
                cached = self._result_cache.pop(cache_key)
                self._result_cache[cache_key] = cached
                self._cache_hits += 1
                return replace(cached, cache_hit=True)
            self._cache_misses += 1
            best_faces: list[DetectedFace] = []
            attempted_sides: list[int] = []
            retry_reasons: list[str] = []
            previous_face_count: int | None = None
            for side in sides:
                faces, detector_scale = self._detect_at_side(rgb, side)
                attempted_sides.append(side)
                if self._face_rank(faces) > self._face_rank(best_faces):
                    best_faces = faces
                reason = detection_retry_reason(
                    faces,
                    detector_scale=detector_scale,
                    minimum_faces=minimum_faces,
                    retry_score_threshold=self.retry_score_threshold,
                    minimum_detector_face_side=self.minimum_detector_face_side,
                    previous_face_count=previous_face_count,
                )
                if reason is None or side == sides[-1]:
                    break
                retry_reasons.append(reason)
                previous_face_count = len(faces)
            result = DetectionResult(
                faces=tuple(best_faces),
                attempted_sides=tuple(attempted_sides),
                retry_reasons=tuple(retry_reasons),
                cache_hit=False,
                cache_key=cache_key,
                strategy_version=DETECTION_STRATEGY_VERSION,
                detector_version=self.detector_version,
            )
            if cache_key is not None:
                self._result_cache[cache_key] = result
                while len(self._result_cache) > self.result_cache_size:
                    self._result_cache.popitem(last=False)
            return result

    def _detect_at_side(
        self, rgb: np.ndarray, detection_side: int
    ) -> tuple[list[DetectedFace], float]:
        image_height, image_width = rgb.shape[:2]
        scale = min(1.0, detection_side / max(image_width, image_height))
        if scale < 1:
            detector_rgb = cv2.resize(
                rgb,
                (round(image_width * scale), round(image_height * scale)),
                interpolation=cv2.INTER_AREA,
            )
        else:
            detector_rgb = rgb
        detector_height, detector_width = detector_rgb.shape[:2]
        self.detector.setInputSize((detector_width, detector_height))
        _, rows = self.detector.detect(cv2.cvtColor(detector_rgb, cv2.COLOR_RGB2BGR))
        if rows is None:
            return [], scale
        inverse_scale = 1 / scale
        detected: list[DetectedFace] = []
        for row in rows:
            box = tuple(float(value) * inverse_scale for value in row[:4])
            landmarks = np.asarray(row[4:14], dtype=np.float32).reshape(5, 2) * inverse_scale
            detected.append(DetectedFace(box, landmarks, float(row[14])))
        return self._sorted_faces(detected), scale

    def _cache_key(
        self,
        rgb: np.ndarray,
        *,
        task_type: DetectionTaskType,
        historical_face_ratio: float | None,
        minimum_faces: int,
        sides: tuple[int, ...],
        cache_identity: str | None,
    ) -> str | None:
        if self.result_cache_size == 0:
            return None
        content_identity = cache_identity or hashlib.sha256(rgb.tobytes()).hexdigest()
        identity = {
            "contentIdentity": content_identity,
            "size": [int(rgb.shape[1]), int(rgb.shape[0])],
            "detectorVersion": self.detector_version,
            "strategyVersion": DETECTION_STRATEGY_VERSION,
            "taskType": task_type,
            "historicalFaceRatio": historical_face_ratio,
            "minimumFaces": minimum_faces,
            "sides": sides,
            "scoreThreshold": self.retry_score_threshold,
            "minimumDetectorFaceSide": self.minimum_detector_face_side,
        }
        return hashlib.sha256(
            json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()

    def cache_info(self) -> dict[str, int]:
        with self._lock:
            return {
                "hits": self._cache_hits,
                "misses": self._cache_misses,
                "maxSize": self.result_cache_size,
                "currentSize": len(self._result_cache),
            }

    def clear_cache(self) -> None:
        with self._lock:
            self._result_cache.clear()
            self._cache_hits = 0
            self._cache_misses = 0

    @staticmethod
    def _face_rank(faces: list[DetectedFace]) -> tuple[int, float, float]:
        return (
            sum(analyze_landmark_geometry(face).valid for face in faces),
            min((face.score for face in faces), default=0.0),
            sum(face.area for face in faces),
        )

    @staticmethod
    def _sorted_faces(faces: list[DetectedFace]) -> list[DetectedFace]:
        return sorted(
            faces,
            key=lambda face: (-face.area, face.box[0], face.box[1], -face.score),
        )


def select_detected_faces(
    faces: list[DetectedFace],
    selection: int | list[int] | str | None,
    *,
    maximum_faces: int = 8,
) -> list[DetectedFace]:
    if not faces:
        return []
    if selection is None:
        indices = [0]
    elif selection == "all":
        if len(faces) > maximum_faces:
            raise ValueError("face_selection_too_large")
        indices = list(range(len(faces)))
    elif isinstance(selection, int) and not isinstance(selection, bool):
        indices = [selection]
    elif isinstance(selection, list) and all(
        isinstance(index, int) and not isinstance(index, bool) for index in selection
    ):
        indices = list(dict.fromkeys(selection))
    else:
        raise ValueError("face_selection_invalid")
    if not indices:
        raise ValueError("face_selection_empty")
    if len(indices) > maximum_faces:
        raise ValueError("face_selection_too_large")
    if any(index < 0 or index >= len(faces) for index in indices):
        raise ValueError("face_selection_out_of_range")
    return [faces[index] for index in indices]
