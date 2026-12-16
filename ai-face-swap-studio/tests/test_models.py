import hashlib
import json
from collections import OrderedDict
from pathlib import Path
from threading import RLock
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw

from backend.app.config import Settings
from backend.app.model_registry import ModelRegistry, ModelRegistryError
from worker.app.face_detection import (
    DetectedFace,
    YuNetFaceDetector,
    analyze_landmark_geometry,
    detection_retry_reason,
    dynamic_detection_sides,
    select_detected_faces,
)
from worker.app.input_policy import classify_image_input, stable_face_id
from worker.app.landmark_engine import (
    _match_lab_color,
    _multiband_blend,
    build_alignment_plan,
    run_landmark_preview_engine,
)


def make_manifest(
    path: Path,
    source: Path,
    payload: bytes,
    distribution: str = "permissive",
) -> None:
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "models": [
                    {
                        "id": "test-model",
                        "kind": "face_detector",
                        "filename": "test-model.onnx",
                        "sourceUrl": source.as_uri(),
                        "sha256": hashlib.sha256(payload).hexdigest(),
                        "sizeBytes": len(payload),
                        "license": "MIT",
                        "licenseUrl": "https://example.test/license",
                        "distribution": distribution,
                        "usedBy": ["test-engine"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )


def test_model_registry_installs_verifies_and_blocks_restricted_models(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = b"verified-model-payload"
    source = tmp_path / "source.onnx"
    source.write_bytes(payload)
    manifest = tmp_path / "manifest.json"
    make_manifest(manifest, source, payload)
    settings = Settings(
        _env_file=None,
        storage_root=tmp_path / "storage",
        model_manifest_path=manifest,
    )
    registry = ModelRegistry(settings)

    installed = registry.install("test-model")
    assert installed.verified is True
    assert Path(installed.path).read_bytes() == payload

    offline = registry.install_from_file("test-model", source)
    assert offline.verified is True
    target = Path(offline.path)
    backup = target.with_suffix(target.suffix + ".bak")
    assert backup.read_bytes() == payload

    target.write_bytes(b"corrupt")
    rolled_back = registry.rollback("test-model")
    assert rolled_back.verified is True
    assert target.read_bytes() == payload

    monkeypatch.setattr(
        "backend.app.model_registry.shutil.disk_usage",
        lambda _: SimpleNamespace(free=0),
    )
    with pytest.raises(ModelRegistryError, match="model_insufficient_space"):
        registry.install_from_file("test-model", source)
    monkeypatch.undo()

    Path(installed.path).write_bytes(b"corrupt")
    assert registry.verify("test-model").state == "size_mismatch"

    make_manifest(manifest, source, payload, distribution="authorization_required")
    restricted_registry = ModelRegistry(settings)
    with pytest.raises(ModelRegistryError, match="model_license_blocked"):
        restricted_registry.install("test-model")


class StubDetector:
    def __init__(self, faces: list[DetectedFace]) -> None:
        self.faces = iter(faces)

    def detect(self, _: Image.Image, **_kwargs: object) -> list[DetectedFace]:
        return [next(self.faces)]


class BatchStubDetector:
    def __init__(self, batches: list[list[DetectedFace]]) -> None:
        self.batches = iter(batches)

    def detect(self, _: Image.Image, **_kwargs: object) -> list[DetectedFace]:
        return next(self.batches)


def test_face_selection_supports_indices_all_and_validation() -> None:
    faces = [
        DetectedFace((index * 10, 0, 10, 10), np.zeros((5, 2), dtype=np.float32), 0.9)
        for index in range(3)
    ]
    assert select_detected_faces(faces, [2, 0, 2]) == [faces[2], faces[0]]
    assert select_detected_faces(faces, "all", maximum_faces=3) == faces
    with pytest.raises(ValueError, match="too_large"):
        select_detected_faces(faces, "all", maximum_faces=2)
    with pytest.raises(ValueError, match="out_of_range"):
        select_detected_faces(faces, 3)


def test_dynamic_detector_uses_bounded_task_and_face_aware_sides() -> None:
    assert dynamic_detection_sides((4096, 3072)) == (640, 960, 1600)
    assert dynamic_detection_sides((4096, 3072), historical_face_ratio=0.002) == (
        960,
        1600,
    )
    assert dynamic_detection_sides((500, 400)) == (500,)
    assert dynamic_detection_sides((4096, 3072), dynamic=False) == (1600,)
    assert dynamic_detection_sides((4096, 3072), maximum_side=500) == (500,)


def test_dynamic_detector_retries_only_for_declared_bounded_reasons() -> None:
    strong = DetectedFace(
        (20, 20, 160, 180),
        np.asarray(
            [[65, 80], [135, 80], [100, 110], [72, 145], [128, 145]],
            dtype=np.float32,
        ),
        0.96,
    )
    weak = DetectedFace(strong.box, strong.landmarks, 0.85)
    assert (
        detection_retry_reason(
            [],
            detector_scale=0.5,
            minimum_faces=1,
            retry_score_threshold=0.9,
            minimum_detector_face_side=56,
            previous_face_count=None,
        )
        == "required_faces_missing"
    )
    assert (
        detection_retry_reason(
            [weak],
            detector_scale=0.5,
            minimum_faces=1,
            retry_score_threshold=0.9,
            minimum_detector_face_side=56,
            previous_face_count=None,
        )
        == "low_confidence"
    )
    assert (
        detection_retry_reason(
            [strong],
            detector_scale=0.5,
            minimum_faces=1,
            retry_score_threshold=0.9,
            minimum_detector_face_side=56,
            previous_face_count=None,
        )
        is None
    )
    assert (
        detection_retry_reason(
            [strong, strong],
            detector_scale=0.5,
            minimum_faces=1,
            retry_score_threshold=0.9,
            minimum_detector_face_side=56,
            previous_face_count=None,
        )
        is None
    )


def test_dynamic_detector_cache_is_versioned_and_returns_diagnostics() -> None:
    class FakeDetector(YuNetFaceDetector):
        def __init__(self, version: str) -> None:
            self.max_detection_side = 1600
            self.initial_detection_side = 640
            self.retry_detection_sides = (960, 1600)
            self.retry_score_threshold = 0.9
            self.minimum_detector_face_side = 56
            self.detector_version = version
            self.dynamic = True
            self.result_cache_size = 2
            self._result_cache = OrderedDict()
            self._cache_hits = 0
            self._cache_misses = 0
            self._lock = RLock()

        def _detect_at_side(
            self, _rgb: np.ndarray, detection_side: int
        ) -> tuple[list[DetectedFace], float]:
            return [
                DetectedFace(
                    (100, 80, 200, 240),
                    np.asarray(
                        [[150, 160], [250, 160], [200, 210], [160, 260], [240, 260]],
                        dtype=np.float32,
                    ),
                    0.96,
                )
            ], detection_side / 1000

    image = Image.new("RGB", (1000, 800), (80, 100, 120))
    detector = FakeDetector("model-a")
    first = detector.detect_with_diagnostics(image)
    second = detector.detect_with_diagnostics(image)
    changed = FakeDetector("model-b").detect_with_diagnostics(image)

    assert first.attempted_sides == (640,)
    assert first.cache_hit is False
    assert second.cache_hit is True
    assert second.faces == first.faces
    assert changed.cache_key != first.cache_key
    assert detector.cache_info() == {
        "hits": 1,
        "misses": 1,
        "maxSize": 2,
        "currentSize": 1,
    }


def test_landmark_geometry_rejects_crossed_or_displaced_points() -> None:
    valid_points = np.asarray(
        [[65, 80], [135, 80], [100, 110], [72, 145], [128, 145]],
        dtype=np.float32,
    )
    valid = DetectedFace((20, 20, 160, 180), valid_points, 0.96)
    crossed = DetectedFace((20, 20, 160, 180), valid_points[[1, 0, 2, 3, 4]], 0.96)
    displaced_points = valid_points.copy()
    displaced_points[2] = [200, 110]
    displaced = DetectedFace((20, 20, 160, 180), displaced_points, 0.96)

    geometry = analyze_landmark_geometry(valid)

    assert geometry.valid is True
    assert geometry.template == "frontal"
    assert "eye_order_invalid" in analyze_landmark_geometry(crossed).reasons
    assert "nose_horizontal_invalid" in analyze_landmark_geometry(displaced).reasons
    with pytest.raises(RuntimeError, match="landmark_geometry_invalid"):
        build_alignment_plan(valid, crossed)


def test_alignment_plan_preserves_legacy_frontal_transform_and_inverse() -> None:
    identity = DetectedFace(
        (20, 20, 160, 180),
        np.asarray(
            [[65, 80], [135, 80], [100, 110], [72, 145], [128, 145]],
            dtype=np.float32,
        ),
        0.96,
    )
    target = DetectedFace(
        (40, 35, 180, 200),
        np.asarray(
            [[90, 100], [170, 100], [130, 135], [98, 175], [162, 175]],
            dtype=np.float32,
        ),
        0.97,
    )
    legacy, _ = cv2.estimateAffinePartial2D(
        identity.landmarks,
        target.landmarks,
        method=cv2.LMEDS,
    )

    plan = build_alignment_plan(identity, target)

    assert legacy is not None
    assert np.allclose(plan.transform, legacy)
    homogeneous = np.vstack([plan.transform, [0, 0, 1]])
    inverse = np.vstack([plan.inverse_transform, [0, 0, 1]])
    assert np.allclose(homogeneous @ inverse, np.eye(3), atol=1e-5)


def test_input_policy_returns_stable_ids_and_actionable_boundaries() -> None:
    image = Image.new("RGB", (320, 240), (90, 110, 130))
    face = DetectedFace(
        (80, 40, 100, 140),
        np.asarray([[110, 85], [150, 85], [130, 110], [112, 140], [148, 140]], dtype=np.float32),
        0.95,
    )
    face_id = stable_face_id(face, image.size)
    assert stable_face_id(face, image.size) == face_id
    allowed = classify_image_input(image, [face])
    missing = classify_image_input(image, [])
    crowded = classify_image_input(image, [face] * 9)
    multiple = classify_image_input(image, [face, face])

    assert allowed["decision"] == "warning"
    assert any(item["code"] == "strong_blur" for item in allowed["warnings"])
    assert allowed["faces"][0]["id"] == face_id
    assert missing["errorCode"] == "target_face_not_found"
    assert crowded["errorCode"] == "too_many_faces"
    assert any(item["code"] == "face_confirmation_required" for item in multiple["warnings"])


@pytest.mark.parametrize("mode", ["lab_mean", "lab_stats", "histogram"])
def test_color_matching_reduces_masked_mean_distance(mode: str) -> None:
    source = np.full((40, 40, 3), (40, 80, 170), dtype=np.uint8)
    target = np.full((40, 40, 3), (120, 150, 90), dtype=np.uint8)
    mask = np.full((40, 40), 255, dtype=np.uint8)
    matched = _match_lab_color(source, target, mask, mode=mode)
    before = np.linalg.norm(source.mean(axis=(0, 1)) - target.mean(axis=(0, 1)))
    after = np.linalg.norm(matched.mean(axis=(0, 1)) - target.mean(axis=(0, 1)))
    assert after < before


def test_color_matching_is_local_and_validates_mode() -> None:
    source = np.full((40, 40, 3), (40, 80, 170), dtype=np.uint8)
    target = np.full((40, 40, 3), (120, 150, 90), dtype=np.uint8)
    mask = np.zeros((40, 40), dtype=np.uint8)
    mask[10:30, 10:30] = 255
    matched = _match_lab_color(source, target, mask, mode="lab_stats", strength=0.5)
    assert np.array_equal(matched[0, 0], source[0, 0])
    assert not np.array_equal(matched[20, 20], source[20, 20])
    with pytest.raises(ValueError, match="color_transfer_invalid"):
        _match_lab_color(source, target, mask, mode="unknown")


def test_multiband_blend_preserves_pixels_outside_mask() -> None:
    source = np.full((96, 96, 3), (30, 180, 220), dtype=np.uint8)
    target = np.full((96, 96, 3), (120, 70, 40), dtype=np.uint8)
    mask = np.zeros((96, 96), dtype=np.uint8)
    cv2 = pytest.importorskip("cv2")
    cv2.circle(mask, (48, 48), 24, 255, -1)
    blended = _multiband_blend(source, target, mask)
    assert np.array_equal(blended[0, 0], target[0, 0])
    assert not np.array_equal(blended[48, 48], target[48, 48])


def test_landmark_preview_changes_face_without_touching_background(tmp_path: Path) -> None:
    target = Image.new("RGB", (240, 280), (45, 72, 92))
    target_draw = ImageDraw.Draw(target)
    target_draw.ellipse((70, 35, 170, 175), fill=(160, 112, 86))
    target_draw.ellipse((98, 85, 106, 93), fill=(20, 20, 20))
    target_draw.ellipse((134, 85, 142, 93), fill=(20, 20, 20))
    identity = Image.new("RGB", (220, 260), (205, 205, 210))
    identity_draw = ImageDraw.Draw(identity)
    identity_draw.ellipse((55, 30, 165, 180), fill=(225, 174, 132))
    identity_draw.rectangle((80, 105, 140, 125), fill=(80, 40, 35))
    target_path = tmp_path / "target.png"
    identity_path = tmp_path / "identity.png"
    output_path = tmp_path / "output.png"
    target.save(target_path)
    identity.save(identity_path)
    target_face = DetectedFace(
        (70, 35, 100, 140),
        np.asarray([[100, 88], [140, 88], [120, 112], [102, 140], [138, 140]], dtype=np.float32),
        0.99,
    )
    identity_face = DetectedFace(
        (55, 30, 110, 150),
        np.asarray([[88, 82], [132, 82], [110, 110], [90, 142], [130, 142]], dtype=np.float32),
        0.99,
    )

    engine_settings = {
        "outputFormat": "png",
        "strength": 90,
        "blend": 70,
        "processMaxSide": 512,
    }
    run_landmark_preview_engine(
        target_path,
        identity_path,
        output_path,
        {},
        engine_settings,
        lambda *_: None,
        StubDetector([target_face, identity_face]),  # type: ignore[arg-type]
    )

    result = np.asarray(Image.open(output_path).convert("RGB"))
    original = np.asarray(target)
    assert np.array_equal(result[0, 0], original[0, 0])
    assert np.array_equal(result[-1, -1], original[-1, -1])
    assert np.mean(np.abs(result[90:155, 85:155].astype(int) - original[90:155, 85:155])) > 1
    assert engine_settings["_qualityDecisions"][0]["decision"] == "pass"


def test_landmark_preview_can_replace_multiple_selected_faces(tmp_path: Path) -> None:
    target = Image.new("RGB", (320, 220), (40, 58, 70))
    draw = ImageDraw.Draw(target)
    draw.ellipse((35, 35, 135, 175), fill=(155, 108, 82))
    draw.ellipse((185, 35, 285, 175), fill=(170, 120, 88))
    identity = Image.new("RGB", (180, 220), (205, 205, 210))
    ImageDraw.Draw(identity).ellipse((40, 30, 140, 175), fill=(225, 174, 132))
    target_path = tmp_path / "targets.png"
    identity_path = tmp_path / "identity.png"
    output_path = tmp_path / "multiple.png"
    target.save(target_path)
    identity.save(identity_path)
    left = DetectedFace(
        (35, 35, 100, 140),
        np.asarray([[65, 85], [105, 85], [85, 112], [67, 140], [103, 140]], dtype=np.float32),
        0.99,
    )
    right = DetectedFace(
        (185, 35, 100, 140),
        np.asarray([[215, 85], [255, 85], [235, 112], [217, 140], [253, 140]], dtype=np.float32),
        0.98,
    )
    source = DetectedFace(
        (40, 30, 100, 145),
        np.asarray([[70, 82], [110, 82], [90, 110], [72, 140], [108, 140]], dtype=np.float32),
        0.99,
    )
    engine_settings = {
        "outputFormat": "png",
        "strength": 90,
        "blend": 70,
        "processMaxSide": 512,
        "targetFaceIndices": [0, 1],
    }
    run_landmark_preview_engine(
        target_path,
        identity_path,
        output_path,
        {},
        engine_settings,
        lambda *_: None,
        BatchStubDetector([[left, right], [source]]),  # type: ignore[arg-type]
    )
    result = np.asarray(Image.open(output_path).convert("RGB"))
    original = np.asarray(target)
    assert np.mean(np.abs(result[80:155, 55:120].astype(int) - original[80:155, 55:120])) > 1
    assert np.mean(np.abs(result[80:155, 205:270].astype(int) - original[80:155, 205:270])) > 1
    assert [item["decision"] for item in engine_settings["_qualityDecisions"]] == ["pass", "pass"]
