from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from time import perf_counter

import cv2
import numpy as np
from PIL import Image

from worker.app.face_detection import DetectedFace


def _quantize(value: float, step: float) -> int:
    return round(value / step)


def static_face_id(face: DetectedFace, image_size: tuple[int, int]) -> str:
    image_width, image_height = image_size
    x, y, width, height = face.box
    normalized = [
        _quantize((x + width / 2) / image_width, 0.05),
        _quantize((y + height / 2) / image_height, 0.05),
    ]
    digest = hashlib.sha256(json.dumps(normalized, separators=(",", ":")).encode()).hexdigest()
    return f"face-{digest[:16]}"


def _center(face: DetectedFace) -> np.ndarray:
    x, y, width, height = face.box
    return np.asarray([x + width / 2, y + height / 2], dtype=np.float64)


def _iou(first: DetectedFace, second: DetectedFace) -> float:
    first_x, first_y, first_width, first_height = first.box
    second_x, second_y, second_width, second_height = second.box
    intersection_width = max(
        0.0,
        min(first_x + first_width, second_x + second_width) - max(first_x, second_x),
    )
    intersection_height = max(
        0.0,
        min(first_y + first_height, second_y + second_height) - max(first_y, second_y),
    )
    intersection = intersection_width * intersection_height
    union = first.area + second.area - intersection
    return intersection / union if union > 0 else 0.0


def _spatial_faces(faces: list[DetectedFace], image_size: tuple[int, int]) -> list[DetectedFace]:
    _, image_height = image_size
    return sorted(
        faces,
        key=lambda face: (
            round(float(_center(face)[1]) / max(image_height, 1) / 0.08),
            float(_center(face)[0]),
            -face.area,
        ),
    )


@dataclass
class FaceTrack:
    id: str
    face: DetectedFace
    order: int
    velocity: np.ndarray
    missed_frames: int = 0


@dataclass(frozen=True)
class TrackingResult:
    faces: tuple[DetectedFace, ...]
    face_ids: tuple[str, ...]
    decision: str
    reason: str | None
    matching_cost_ms: float
    new_face_ids: tuple[str, ...]
    missing_face_ids: tuple[str, ...]


@dataclass(frozen=True)
class TemporalDetection:
    faces: tuple[DetectedFace, ...]
    mode: str
    reason: str | None
    shot_changed: bool
    flow_confidence: float
    elapsed_ms: float


def _translated_face(face: DetectedFace, displacement: np.ndarray) -> DetectedFace:
    dx, dy = (float(value) for value in displacement)
    x, y, width, height = face.box
    return DetectedFace(
        (x + dx, y + dy, width, height),
        face.landmarks + np.asarray([dx, dy], dtype=np.float32),
        face.score,
    )


class TemporalFaceController:
    """Use periodic detector keyframes and conservative optical-flow intermediates."""

    def __init__(
        self,
        *,
        keyframe_interval: int = 5,
        shot_threshold: float = 28.0,
        maximum_flow_error: float = 24.0,
    ) -> None:
        self.keyframe_interval = max(1, int(keyframe_interval))
        self.shot_threshold = max(1.0, float(shot_threshold))
        self.maximum_flow_error = max(1.0, float(maximum_flow_error))
        self.frame_index = 0
        self.previous_gray: np.ndarray | None = None
        self.previous_faces: list[DetectedFace] = []

    def reset(self) -> None:
        self.frame_index = 0
        self.previous_gray = None
        self.previous_faces = []

    def resolve(
        self,
        image: Image.Image,
        detector: object,
        *,
        task_type: str = "video",
        cache_identity: str | None = None,
    ) -> TemporalDetection:
        started = perf_counter()
        rgb = np.asarray(image.convert("RGB"))
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        self.frame_index += 1
        if self.previous_gray is None or not self.previous_faces:
            faces = detector.detect(image, task_type=task_type, cache_identity=cache_identity)
            self.previous_gray = gray
            self.previous_faces = list(faces)
            return self._result(faces, "detector", None, False, 1.0, started)

        delta = cv2.absdiff(gray, self.previous_gray)
        shot_changed = float(delta.mean()) >= self.shot_threshold
        keyframe = (self.frame_index - 1) % self.keyframe_interval == 0
        if shot_changed or keyframe:
            faces = detector.detect(image, task_type=task_type, cache_identity=cache_identity)
            self.previous_gray = gray
            self.previous_faces = list(faces)
            reason = "shot_change" if shot_changed else "keyframe"
            return self._result(faces, "detector", reason, shot_changed, 1.0, started)

        points = np.concatenate(
            [face.landmarks.astype(np.float32) for face in self.previous_faces], axis=0
        ).reshape(-1, 1, 2)
        next_points, status, errors = cv2.calcOpticalFlowPyrLK(
            self.previous_gray,
            gray,
            points,
            None,
            winSize=(21, 21),
            maxLevel=3,
            criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, 0.03),
        )
        if next_points is None or status is None or errors is None:
            return self._redetect(
                image, detector, task_type, cache_identity, "flow_unavailable", started
            )
        valid = status.reshape(-1).astype(bool)
        error_values = errors.reshape(-1)
        if not valid.all() or float(error_values.max(initial=0.0)) > self.maximum_flow_error:
            return self._redetect(
                image, detector, task_type, cache_identity, "flow_confidence_low", started
            )
        next_points = next_points.reshape(-1, 2)
        height, width = gray.shape
        if np.any(next_points[:, 0] < 0) or np.any(next_points[:, 0] >= width):
            return self._redetect(
                image, detector, task_type, cache_identity, "flow_out_of_bounds", started
            )
        if np.any(next_points[:, 1] < 0) or np.any(next_points[:, 1] >= height):
            return self._redetect(
                image, detector, task_type, cache_identity, "flow_out_of_bounds", started
            )
        displacements: list[np.ndarray] = []
        cursor = 0
        tracked_faces: list[DetectedFace] = []
        for face in self.previous_faces:
            current = next_points[cursor:cursor + len(face.landmarks)]
            old = face.landmarks
            displacement = np.median(current - old, axis=0)
            displacements.append(displacement)
            tracked_faces.append(_translated_face(face, displacement))
            cursor += len(face.landmarks)
        self.previous_gray = gray
        self.previous_faces = tracked_faces
        confidence = float(
            np.clip(1.0 - float(error_values.mean()) / self.maximum_flow_error, 0.0, 1.0)
        )
        return self._result(tracked_faces, "optical_flow", None, False, confidence, started)

    def _redetect(
        self,
        image: Image.Image,
        detector: object,
        task_type: str,
        cache_identity: str | None,
        reason: str,
        started: float,
    ) -> TemporalDetection:
        faces = detector.detect(image, task_type=task_type, cache_identity=cache_identity)
        self.previous_gray = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2GRAY)
        self.previous_faces = list(faces)
        return self._result(faces, "detector", reason, False, 0.0, started)

    @staticmethod
    def _result(
        faces: list[DetectedFace],
        mode: str,
        reason: str | None,
        shot_changed: bool,
        confidence: float,
        started: float,
    ) -> TemporalDetection:
        return TemporalDetection(
            faces=tuple(faces),
            mode=mode,
            reason=reason,
            shot_changed=shot_changed,
            flow_confidence=round(confidence, 6),
            elapsed_ms=round((perf_counter() - started) * 1000, 6),
        )


class FaceTracker:
    def __init__(
        self,
        *,
        maximum_cost: float = 0.62,
        ambiguity_margin: float = 0.06,
        maximum_missed_frames: int = 2,
    ) -> None:
        self.maximum_cost = maximum_cost
        self.ambiguity_margin = ambiguity_margin
        self.maximum_missed_frames = maximum_missed_frames
        self.tracks: list[FaceTrack] = []
        self._sequence = 0
        self._id_counts: dict[str, int] = {}

    def reset(self) -> None:
        self.tracks.clear()
        self._sequence = 0
        self._id_counts.clear()

    def update(
        self,
        faces: list[DetectedFace],
        image_size: tuple[int, int],
    ) -> TrackingResult:
        started = perf_counter()
        ordered_input = _spatial_faces(faces, image_size)
        if not self.tracks:
            new_tracks = [self._new_track(face, image_size) for face in ordered_input]
            self.tracks.extend(new_tracks)
            return self._result(new_tracks, "pass", None, started, new_tracks, [])

        costs = self._cost_matrix(ordered_input, image_size)
        candidates = sorted(
            (
                (float(costs[track_index, face_index]), track_index, face_index)
                for track_index in range(len(self.tracks))
                for face_index in range(len(ordered_input))
            ),
            key=lambda item: item[0],
        )
        matched_tracks: set[int] = set()
        matched_faces: set[int] = set()
        assignments: list[tuple[int, int, float]] = []
        for cost, track_index, face_index in candidates:
            if cost > self.maximum_cost:
                break
            if track_index in matched_tracks or face_index in matched_faces:
                continue
            matched_tracks.add(track_index)
            matched_faces.add(face_index)
            assignments.append((track_index, face_index, cost))

        ambiguous = self._ambiguous(costs, assignments)
        visible_tracks: list[FaceTrack] = []
        for track_index, face_index, _ in assignments:
            track = self.tracks[track_index]
            face = ordered_input[face_index]
            movement = _center(face) - _center(track.face)
            track.velocity = track.velocity * 0.5 + movement * 0.5
            track.face = face
            track.missed_frames = 0
            visible_tracks.append(track)

        missing_tracks = [
            track for index, track in enumerate(self.tracks) if index not in matched_tracks
        ]
        for track in missing_tracks:
            track.missed_frames += 1
        new_tracks = [
            self._new_track(face, image_size)
            for index, face in enumerate(ordered_input)
            if index not in matched_faces
        ]
        self.tracks.extend(new_tracks)
        visible_tracks.extend(new_tracks)
        self.tracks = [
            track for track in self.tracks if track.missed_frames <= self.maximum_missed_frames
        ]

        decision = "pass"
        reason = None
        if ambiguous:
            decision = "confirm"
            reason = "ambiguous_face_tracking"
        elif missing_tracks and new_tracks:
            decision = "confirm"
            reason = "face_exit_and_entry"
        elif missing_tracks:
            decision = "confirm"
            reason = "tracked_face_missing"
        elif new_tracks and len(self.tracks) > len(new_tracks):
            decision = "confirm"
            reason = "new_face_entered"
        return self._result(
            visible_tracks,
            decision,
            reason,
            started,
            new_tracks,
            missing_tracks,
        )

    def _new_track(self, face: DetectedFace, image_size: tuple[int, int]) -> FaceTrack:
        self._sequence += 1
        base_id = static_face_id(face, image_size)
        self._id_counts[base_id] = self._id_counts.get(base_id, 0) + 1
        track_id = (
            base_id
            if self._id_counts[base_id] == 1
            else f"{base_id}-{self._id_counts[base_id]:02d}"
        )
        return FaceTrack(
            id=track_id,
            face=face,
            order=self._sequence,
            velocity=np.zeros(2, dtype=np.float64),
        )

    def _cost_matrix(
        self,
        faces: list[DetectedFace],
        image_size: tuple[int, int],
    ) -> np.ndarray:
        diagonal = max(float(np.hypot(*image_size)), 1.0)
        matrix = np.ones((len(self.tracks), len(faces)), dtype=np.float64)
        for track_index, track in enumerate(self.tracks):
            predicted_center = _center(track.face) + track.velocity
            for face_index, face in enumerate(faces):
                center_cost = float(np.linalg.norm(_center(face) - predicted_center)) / diagonal
                scale_cost = abs(np.log(max(face.area, 1.0) / max(track.face.area, 1.0)))
                landmark_cost = (
                    float(np.linalg.norm(face.landmarks - track.face.landmarks, axis=1).mean())
                    / diagonal
                )
                matrix[track_index, face_index] = (
                    0.55 * (1 - _iou(track.face, face))
                    + 1.8 * center_cost
                    + 0.15 * min(scale_cost, 2.0)
                    + 0.8 * landmark_cost
                )
        return matrix

    def _ambiguous(
        self,
        costs: np.ndarray,
        assignments: list[tuple[int, int, float]],
    ) -> bool:
        if min(costs.shape, default=0) < 2:
            return False
        for track_index, face_index, assigned_cost in assignments:
            alternatives = [
                float(costs[track_index, index])
                for index in range(costs.shape[1])
                if index != face_index
            ]
            alternatives.extend(
                float(costs[index, face_index])
                for index in range(costs.shape[0])
                if index != track_index
            )
            if alternatives and min(alternatives) - assigned_cost < self.ambiguity_margin:
                return True
        return False

    @staticmethod
    def _result(
        tracks: list[FaceTrack],
        decision: str,
        reason: str | None,
        started: float,
        new_tracks: list[FaceTrack],
        missing_tracks: list[FaceTrack],
    ) -> TrackingResult:
        ordered = sorted(tracks, key=lambda track: track.order)
        return TrackingResult(
            faces=tuple(track.face for track in ordered),
            face_ids=tuple(track.id for track in ordered),
            decision=decision,
            reason=reason,
            matching_cost_ms=round((perf_counter() - started) * 1000, 6),
            new_face_ids=tuple(track.id for track in new_tracks),
            missing_face_ids=tuple(track.id for track in missing_tracks),
        )


def select_tracked_faces(
    result: TrackingResult,
    face_ids: list[str],
) -> list[DetectedFace]:
    current = dict(zip(result.face_ids, result.faces, strict=True))
    if any(face_id not in current for face_id in face_ids):
        raise RuntimeError("face_tracking_lost")
    return [current[face_id] for face_id in face_ids]
