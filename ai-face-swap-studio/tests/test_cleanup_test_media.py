from datetime import UTC, datetime
from pathlib import Path

import pytest

from backend.app.database import SessionLocal, init_database
from backend.app.models import (
    Asset,
    AssetPurpose,
    AssetStatus,
    Creation,
    CreationState,
    FaceProfile,
    FaceProfileState,
    FaceStatus,
    SwapTask,
    TaskArtifact,
    TaskStageTrace,
    TaskStatus,
)
from scripts.cleanup_test_media import (
    build_cleanup_plan,
    execute_cleanup_plan,
    resolve_storage_key,
)


def make_asset(
    asset_id: str,
    name: str,
    storage_key: str,
    purpose: AssetPurpose,
) -> Asset:
    return Asset(
        id=asset_id,
        owner_id="local-owner",
        purpose=purpose,
        media_type="image",
        original_name=name,
        mime_type="image/png",
        size_bytes=12,
        width=2,
        height=2,
        sha256=asset_id.ljust(64, "0")[:64],
        storage_key=storage_key,
        thumbnail_key=storage_key,
        status=AssetStatus.READY,
    )


def test_cleanup_removes_only_public_validation_media(tmp_path: Path) -> None:
    init_database()
    storage_root = tmp_path / "storage"
    benchmark_image = storage_root / "benchmarks" / "suite" / "result.png"
    benchmark_report = storage_root / "benchmarks" / "suite" / "result.json"
    source_path = storage_root / "uploads" / "source" / "validation-source.png"
    face_path = storage_root / "uploads" / "faces" / "validation-face.png"
    result_path = storage_root / "creations" / "validation-result.png"
    regular_path = storage_root / "uploads" / "source" / "regular.png"
    media_paths = (
        benchmark_image,
        benchmark_report,
        source_path,
        face_path,
        result_path,
        regular_path,
    )
    for path in media_paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"test-media" if path.suffix != ".json" else b"{}")

    now = datetime.now(UTC)
    with SessionLocal.begin() as session:
        session.add_all(
            [
                make_asset(
                    "validation-source",
                    "Obama_Public_Domain_Wikimedia.jpg",
                    "uploads/source/validation-source.png",
                    AssetPurpose.SOURCE,
                ),
                make_asset(
                    "validation-face-asset",
                    "Biden_Public_Domain_Wikimedia.jpg",
                    "uploads/faces/validation-face.png",
                    AssetPurpose.FACE_SOURCE,
                ),
                make_asset(
                    "validation-result",
                    "validation-result.png",
                    "creations/validation-result.png",
                    AssetPurpose.CREATION_OUTPUT,
                ),
                make_asset(
                    "regular-source",
                    "family-photo.png",
                    "uploads/source/regular.png",
                    AssetPurpose.SOURCE,
                ),
                FaceProfile(
                    id="validation-face",
                    owner_id="local-owner",
                    source_asset_id="validation-face-asset",
                    name="Joe Biden · Public Domain",
                    crop={},
                    preview_key="uploads/faces/validation-face.png",
                    status=FaceStatus.READY,
                ),
                FaceProfileState(face_profile_id="validation-face", is_default=False),
                SwapTask(
                    id="validation-task",
                    owner_id="local-owner",
                    source_asset_id="validation-source",
                    face_profile_id="validation-face",
                    status=TaskStatus.COMPLETED,
                    stage="completed",
                    progress=100,
                    engine_version="preview-v3",
                    settings_snapshot={},
                    started_at=now,
                    finished_at=now,
                ),
                TaskStageTrace(
                    task_id="validation-task",
                    attempt=1,
                    stage="completed",
                    started_at=now,
                    finished_at=now,
                    duration_ms=1.0,
                    details={},
                ),
                TaskArtifact(
                    task_id="validation-task",
                    cache_key="a" * 64,
                    result_asset_id="validation-result",
                    cache_hit=False,
                ),
                Creation(
                    id="validation-creation",
                    owner_id="local-owner",
                    task_id="validation-task",
                    source_asset_id="validation-source",
                    face_profile_id="validation-face",
                    result_asset_id="validation-result",
                    name="Validation result",
                ),
                CreationState(creation_id="validation-creation"),
            ]
        )

    with SessionLocal() as session:
        plan = build_cleanup_plan(session, storage_root)
        assert set(plan.asset_ids) == {
            "validation-source",
            "validation-face-asset",
            "validation-result",
        }
        assert plan.task_ids == ("validation-task",)
        assert plan.creation_ids == ("validation-creation",)
        result = execute_cleanup_plan(session, storage_root, plan)
        assert result["removedFiles"] == 4

    with SessionLocal() as session:
        assert session.get(Asset, "validation-source") is None
        assert session.get(Asset, "validation-face-asset") is None
        assert session.get(Asset, "validation-result") is None
        assert session.get(Asset, "regular-source") is not None

    assert not benchmark_image.exists()
    assert benchmark_report.exists()
    assert not source_path.exists()
    assert not face_path.exists()
    assert not result_path.exists()
    assert regular_path.exists()


def test_storage_key_cannot_escape_storage_root(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="path_outside_storage"):
        resolve_storage_key(tmp_path / "storage", "../outside.png")
