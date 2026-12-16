import hashlib
import json
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from backend.app.config import get_settings
from backend.app.database import get_session
from backend.app.engine_catalog import (
    EngineMode,
    default_engine_mode,
    engine_capability,
    engine_provenance,
    engine_version,
)
from backend.app.models import (
    Asset,
    AssetPurpose,
    AssetStatus,
    Creation,
    FaceProfile,
    FaceStatus,
    SwapTask,
    TaskArtifact,
    TaskStageTrace,
    TaskStatus,
    WorkspacePreferences,
    utc_now,
)
from backend.app.performance import PRESETS, PerformancePreset
from backend.app.responses import api_success

settings = get_settings()
router = APIRouter(prefix=f"{settings.api_prefix}/swap-tasks", tags=["swap-tasks"])
SessionDep = Annotated[Session, Depends(get_session)]


class SubmitSwapRequest(BaseModel):
    source_asset_ids: list[str] = Field(min_length=1, max_length=20)
    face_profile_id: str
    strength: int = Field(default=82, ge=0, le=100)
    blend: int = Field(default=68, ge=0, le=100)
    output_format: Literal["png", "jpeg", "webp", "mp4", "gif"] = "png"
    engine_mode: EngineMode = default_engine_mode(settings)
    performance_preset: PerformancePreset = "balanced"
    target_face_indices: list[int] | Literal["all"] | None = None

    @field_validator("target_face_indices")
    @classmethod
    def validate_target_face_indices(
        cls, value: list[int] | Literal["all"] | None
    ) -> list[int] | Literal["all"] | None:
        if isinstance(value, list):
            if not value or len(value) > 8 or len(set(value)) != len(value):
                raise ValueError("target face indices must contain 1-8 unique values")
            if any(index < 0 for index in value):
                raise ValueError("target face indices cannot be negative")
        return value


def _media_url(storage_key: str | None) -> str | None:
    return f"/media/{storage_key}" if storage_key else None


def _cache_key(
    source: Asset,
    face: FaceProfile,
    face_asset: Asset,
    settings_snapshot: dict[str, Any],
    selected_engine_version: str,
) -> str:
    payload = {
        "schemaVersion": 2,
        "source": source.sha256,
        "faceProfile": {
            "id": face.id,
            "sourceSha256": face_asset.sha256,
            "crop": face.crop,
        },
        "settings": settings_snapshot,
        "engine": selected_engine_version,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _task_row(session: Session, task_id: str) -> tuple[SwapTask, Asset, FaceProfile, Asset]:
    face_asset = aliased(Asset)
    row = session.execute(
        select(SwapTask, Asset, FaceProfile, face_asset)
        .join(Asset, Asset.id == SwapTask.source_asset_id)
        .join(FaceProfile, FaceProfile.id == SwapTask.face_profile_id)
        .join(face_asset, face_asset.id == FaceProfile.source_asset_id)
        .where(SwapTask.id == task_id, SwapTask.owner_id == "local-owner")
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Swap task not found")
    task, source, face, face_asset_row = row
    return task, source, face, face_asset_row


def _serialize_task(
    session: Session,
    row: tuple[SwapTask, Asset, FaceProfile, Asset],
) -> dict[str, Any]:
    task, source, face, face_asset = row
    artifact = session.get(TaskArtifact, task.id)
    creation = session.scalar(select(Creation).where(Creation.task_id == task.id))
    result_asset = session.get(Asset, creation.result_asset_id) if creation else None
    traces = session.scalars(
        select(TaskStageTrace)
        .where(TaskStageTrace.task_id == task.id, TaskStageTrace.attempt == task.attempt)
        .order_by(TaskStageTrace.id)
    ).all()
    duration_ms = (
        max(0.0, (task.finished_at - task.started_at).total_seconds() * 1000)
        if task.started_at and task.finished_at
        else None
    )
    return {
        "id": task.id,
        "status": task.status.value,
        "stage": task.stage,
        "progress": task.progress,
        "attempt": task.attempt,
        "errorCode": task.error_code,
        "errorMessage": task.error_message,
        "engineVersion": task.engine_version,
        "settings": task.settings_snapshot,
        "provenance": task.settings_snapshot.get("provenance", {}),
        "createdAt": task.created_at.isoformat(),
        "startedAt": task.started_at.isoformat() if task.started_at else None,
        "finishedAt": task.finished_at.isoformat() if task.finished_at else None,
        "source": {
            "id": source.id,
            "name": source.original_name,
            "previewUrl": _media_url(source.thumbnail_key or source.storage_key),
            "width": source.width,
            "height": source.height,
        },
        "face": {
            "id": face.id,
            "name": face.name,
            "previewUrl": _media_url(face.preview_key or face_asset.storage_key),
        },
        "result": None
        if result_asset is None or creation is None
        else {
            "creationId": creation.id,
            "name": creation.name,
            "mediaUrl": _media_url(result_asset.storage_key),
            "thumbnailUrl": _media_url(result_asset.thumbnail_key or result_asset.storage_key),
            "mimeType": result_asset.mime_type,
            "width": result_asset.width,
            "height": result_asset.height,
            "sizeBytes": result_asset.size_bytes,
        },
        "cacheHit": bool(artifact and artifact.cache_hit),
        "performance": {
            "durationMs": round(duration_ms, 3) if duration_ms is not None else None,
            "stages": [
                {
                    "stage": trace.stage,
                    "durationMs": trace.duration_ms,
                    "startedAt": trace.started_at.isoformat(),
                    "finishedAt": trace.finished_at.isoformat(),
                    "details": trace.details,
                }
                for trace in traces
            ],
        },
    }


def _validate_source(asset: Asset) -> None:
    if asset.deleted_at or asset.status != AssetStatus.READY:
        raise HTTPException(status_code=409, detail=f"Source asset is not ready: {asset.id}")
    if asset.purpose != AssetPurpose.SOURCE:
        raise HTTPException(status_code=422, detail=f"Invalid source asset: {asset.id}")
    if asset.mime_type not in {
        "image/png",
        "image/jpeg",
        "image/webp",
        "image/gif",
        "video/mp4",
        "video/quicktime",
        "video/x-msvideo",
    }:
        raise HTTPException(status_code=422, detail=f"Unsupported source format: {asset.mime_type}")
    if asset.media_type == "video":
        return
    if asset.width <= 0 or asset.height <= 0:
        raise HTTPException(status_code=422, detail=f"Image dimensions are unavailable: {asset.id}")
    if asset.width > settings.max_image_side or asset.height > settings.max_image_side:
        raise HTTPException(
            status_code=413, detail=f"Image side exceeds {settings.max_image_side}px"
        )
    if asset.width * asset.height > settings.max_image_pixels:
        raise HTTPException(
            status_code=413, detail="Image pixel count exceeds the processing limit"
        )


@router.post("")
def submit_swap_tasks(payload: SubmitSwapRequest, session: SessionDep) -> dict[str, Any]:
    capability = engine_capability(payload.engine_mode, settings)
    if not capability["available"]:
        raise HTTPException(
            status_code=409,
            detail=f"Engine is unavailable: {capability['reason']}",
        )
    selected_engine_version = engine_version(payload.engine_mode)
    active_count = int(
        session.scalar(
            select(func.count())
            .select_from(SwapTask)
            .where(SwapTask.status.in_([TaskStatus.QUEUED, TaskStatus.PROCESSING]))
        )
        or 0
    )
    if active_count + len(payload.source_asset_ids) > settings.max_queue_size:
        raise HTTPException(status_code=429, detail="Task queue is full")
    face = session.scalar(
        select(FaceProfile).where(
            FaceProfile.id == payload.face_profile_id,
            FaceProfile.owner_id == "local-owner",
            FaceProfile.deleted_at.is_(None),
        )
    )
    if face is None or face.status != FaceStatus.READY:
        raise HTTPException(status_code=409, detail="Face profile is not ready")
    face_asset = session.get(Asset, face.source_asset_id)
    if face_asset is None or face_asset.status != AssetStatus.READY:
        raise HTTPException(status_code=409, detail="Face source asset is not ready")

    sources = session.scalars(
        select(Asset).where(
            Asset.id.in_(payload.source_asset_ids),
            Asset.owner_id == "local-owner",
        )
    ).all()
    source_map = {source.id: source for source in sources}
    if len(source_map) != len(set(payload.source_asset_ids)):
        raise HTTPException(status_code=404, detail="One or more source assets were not found")

    preset_contract = PRESETS[payload.performance_preset]
    settings_snapshot = {
        "strength": payload.strength,
        "blend": payload.blend,
        "outputFormat": payload.output_format,
        "engineMode": payload.engine_mode,
        "performancePreset": payload.performance_preset,
        "processMaxSide": preset_contract["processMaxSide"],
        "blendMode": preset_contract["blendMode"],
        "colorTransfer": preset_contract["colorTransfer"],
        "colorTransferStrength": preset_contract["colorTransferStrength"],
        "restoration": preset_contract["restoration"],
        "provider": preset_contract["provider"],
        "watermark": bool(
            (
                session.get(WorkspacePreferences, "local-owner") or WorkspacePreferences()
            ).watermark_enabled
        ),
        "provenance": engine_provenance(payload.engine_mode, settings),
    }
    if payload.target_face_indices is not None:
        settings_snapshot["targetFaceIndices"] = payload.target_face_indices
    task_ids: list[str] = []
    for source_id in payload.source_asset_ids:
        source = source_map[source_id]
        _validate_source(source)
        expected_format = (
            "mp4"
            if source.media_type == "video"
            else "gif"
            if source.media_type == "gif"
            else payload.output_format
        )
        source_settings = {**settings_snapshot, "outputFormat": expected_format}
        task = SwapTask(
            id=str(uuid4()),
            owner_id="local-owner",
            source_asset_id=source.id,
            face_profile_id=face.id,
            status=TaskStatus.QUEUED,
            stage="queued",
            progress=0,
            engine_version=selected_engine_version,
            settings_snapshot=source_settings,
        )
        session.add(task)
        session.add(
            TaskArtifact(
                task_id=task.id,
                cache_key=_cache_key(
                    source,
                    face,
                    face_asset,
                    source_settings,
                    selected_engine_version,
                ),
            )
        )
        task_ids.append(task.id)
    session.commit()
    return api_success(
        {"tasks": [_serialize_task(session, _task_row(session, task_id)) for task_id in task_ids]}
    )


@router.get("/{task_id}")
def get_swap_task(task_id: str, session: SessionDep) -> dict[str, Any]:
    return api_success(_serialize_task(session, _task_row(session, task_id)))


@router.post("/{task_id}/retry")
def retry_swap_task(task_id: str, session: SessionDep) -> dict[str, Any]:
    task, _, _, _ = _task_row(session, task_id)
    if task.status not in {TaskStatus.FAILED, TaskStatus.CANCELLED}:
        raise HTTPException(status_code=409, detail="Only failed or cancelled tasks can be retried")
    task.status = TaskStatus.QUEUED
    task.stage = "queued"
    task.progress = 0
    task.attempt += 1
    task.error_code = None
    task.error_message = None
    task.started_at = None
    task.finished_at = None
    task.cancelled_at = None
    session.commit()
    return api_success(_serialize_task(session, _task_row(session, task_id)))


@router.post("/{task_id}/cancel")
def cancel_swap_task(task_id: str, session: SessionDep) -> dict[str, Any]:
    task, _, _, _ = _task_row(session, task_id)
    if task.status not in {TaskStatus.QUEUED, TaskStatus.PROCESSING}:
        raise HTTPException(status_code=409, detail="Task cannot be cancelled")
    task.status = TaskStatus.CANCELLED
    task.stage = "cancelled"
    task.cancelled_at = utc_now()
    task.finished_at = task.cancelled_at
    session.commit()
    return api_success(_serialize_task(session, _task_row(session, task_id)))
