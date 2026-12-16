import csv
import io
import secrets
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, aliased

from backend.app.config import get_settings
from backend.app.database import get_session
from backend.app.models import (
    Asset,
    Creation,
    CreationState,
    FaceProfile,
    SwapTask,
    TaskArtifact,
    utc_now,
)
from backend.app.responses import api_success

settings = get_settings()
router = APIRouter(prefix=f"{settings.api_prefix}/creations", tags=["creations"])
shared_router = APIRouter(prefix=f"{settings.api_prefix}/shared", tags=["shared"])
SessionDep = Annotated[Session, Depends(get_session)]


class BatchRequest(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=100)


class FavoriteRequest(BaseModel):
    favorite: bool


def _base_query() -> Select[
    tuple[Creation, Asset, FaceProfile, CreationState | None, SwapTask, TaskArtifact | None]
]:
    return (
        select(Creation, Asset, FaceProfile, CreationState, SwapTask, TaskArtifact)
        .join(Asset, Asset.id == Creation.result_asset_id)
        .join(FaceProfile, FaceProfile.id == Creation.face_profile_id)
        .join(SwapTask, SwapTask.id == Creation.task_id)
        .outerjoin(CreationState, CreationState.creation_id == Creation.id)
        .outerjoin(TaskArtifact, TaskArtifact.task_id == Creation.task_id)
        .where(Creation.owner_id == "local-owner", Creation.deleted_at.is_(None))
    )


def _media_url(storage_key: str | None) -> str | None:
    return f"/media/{storage_key}" if storage_key else None


def _serialize(
    row: tuple[Creation, Asset, FaceProfile, CreationState | None, SwapTask, TaskArtifact | None]
) -> dict[str, Any]:
    creation, asset, face, state, task, artifact = row
    duration_ms = (
        max(0.0, (task.finished_at - task.started_at).total_seconds() * 1000)
        if task.started_at and task.finished_at
        else None
    )
    return {
        "id": creation.id,
        "name": creation.name,
        "mediaType": asset.media_type,
        "mimeType": asset.mime_type,
        "width": asset.width,
        "height": asset.height,
        "sizeBytes": asset.size_bytes,
        "createdAt": creation.created_at.isoformat(),
        "updatedAt": creation.updated_at.isoformat(),
        "thumbnailUrl": _media_url(asset.thumbnail_key or asset.storage_key),
        "mediaUrl": _media_url(asset.storage_key),
        "favorite": bool(state and state.is_favorite),
        "shareEnabled": bool(state and state.share_enabled),
        "shareToken": state.share_token if state and state.share_enabled else None,
        "faceName": face.name,
        "engineVersion": task.engine_version,
        "provenance": task.settings_snapshot.get("provenance", {}),
        "cacheHit": bool(artifact and artifact.cache_hit),
        "durationMs": round(duration_ms, 3) if duration_ms is not None else None,
    }


def _get_creation(
    session: Session, creation_id: str
) -> tuple[Creation, Asset, FaceProfile, CreationState | None, SwapTask, TaskArtifact | None]:
    row = session.execute(_base_query().where(Creation.id == creation_id)).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Creation not found")
    return row


def _state_for(session: Session, creation_id: str) -> CreationState:
    state = session.get(CreationState, creation_id)
    if state is None:
        state = CreationState(creation_id=creation_id)
        session.add(state)
    return state


@router.get("")
def list_creations(
    session: SessionDep,
    search: str = "",
    media_type: Literal["all", "image", "video", "gif"] = "all",
    favorite: bool = False,
    sort: Literal["newest", "oldest", "name"] = "newest",
    cursor: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=48)] = 8,
) -> dict[str, Any]:
    filters = [Creation.owner_id == "local-owner", Creation.deleted_at.is_(None)]
    normalized_search = search.strip()
    if normalized_search:
        filters.append(Creation.name.ilike(f"%{normalized_search}%"))
    if media_type != "all":
        filters.append(Asset.media_type == media_type)
    if favorite:
        filters.append(CreationState.is_favorite.is_(True))

    count_query = (
        select(func.count())
        .select_from(Creation)
        .join(Asset, Asset.id == Creation.result_asset_id)
        .outerjoin(CreationState, CreationState.creation_id == Creation.id)
        .where(*filters)
    )
    total = int(session.scalar(count_query) or 0)
    order = {
        "newest": Creation.created_at.desc(),
        "oldest": Creation.created_at.asc(),
        "name": Creation.name.asc(),
    }[sort]
    rows = session.execute(
        _base_query().where(*filters[2:]).order_by(order, Creation.id).offset(cursor).limit(limit)
    ).all()

    count_asset = aliased(Asset)
    count_state = aliased(CreationState)
    count_rows = session.execute(
        select(count_asset.media_type, func.count())
        .select_from(Creation)
        .join(count_asset, count_asset.id == Creation.result_asset_id)
        .where(Creation.owner_id == "local-owner", Creation.deleted_at.is_(None))
        .group_by(count_asset.media_type)
    ).all()
    counts = {"all": sum(int(value) for _, value in count_rows), "image": 0, "video": 0, "gif": 0}
    counts.update({str(kind): int(value) for kind, value in count_rows})
    counts["favorites"] = int(
        session.scalar(
            select(func.count())
            .select_from(Creation)
            .join(count_state, count_state.creation_id == Creation.id)
            .where(
                Creation.owner_id == "local-owner",
                Creation.deleted_at.is_(None),
                count_state.is_favorite.is_(True),
            )
        )
        or 0
    )
    next_cursor = cursor + len(rows) if cursor + len(rows) < total else None
    return api_success(
        {"items": [_serialize(row) for row in rows], "total": total, "counts": counts},
        {"nextCursor": next_cursor},
    )


@router.get("/{creation_id}")
def get_creation(creation_id: str, session: SessionDep) -> dict[str, Any]:
    return api_success(_serialize(_get_creation(session, creation_id)))


@router.patch("/{creation_id}/favorite")
def set_favorite(
    creation_id: str,
    payload: FavoriteRequest,
    session: SessionDep,
) -> dict[str, Any]:
    _get_creation(session, creation_id)
    state = _state_for(session, creation_id)
    state.is_favorite = payload.favorite
    state.updated_at = utc_now()
    session.commit()
    return api_success({"id": creation_id, "favorite": state.is_favorite})


@router.delete("/{creation_id}")
def delete_creation(creation_id: str, session: SessionDep) -> dict[str, Any]:
    creation, _, _, _ = _get_creation(session, creation_id)
    creation.deleted_at = utc_now()
    session.commit()
    return api_success({"deleted": [creation_id]})


@router.post("/batch-delete")
def batch_delete(payload: BatchRequest, session: SessionDep) -> dict[str, Any]:
    creations = session.scalars(
        select(Creation).where(
            Creation.owner_id == "local-owner",
            Creation.id.in_(payload.ids),
            Creation.deleted_at.is_(None),
        )
    ).all()
    now = utc_now()
    for creation in creations:
        creation.deleted_at = now
    session.commit()
    return api_success({"deleted": [creation.id for creation in creations]})


@router.post("/{creation_id}/share")
def create_share(creation_id: str, session: SessionDep) -> dict[str, Any]:
    _get_creation(session, creation_id)
    state = _state_for(session, creation_id)
    state.share_token = state.share_token or secrets.token_urlsafe(24)
    state.share_enabled = True
    state.shared_at = utc_now()
    session.commit()
    return api_success({"token": state.share_token, "path": f"/shared/{state.share_token}"})


@router.delete("/{creation_id}/share")
def revoke_share(creation_id: str, session: SessionDep) -> dict[str, Any]:
    _get_creation(session, creation_id)
    state = _state_for(session, creation_id)
    state.share_enabled = False
    state.updated_at = utc_now()
    session.commit()
    return api_success({"revoked": True})


def _export_rows(session: Session, ids: list[str] | None) -> list[dict[str, Any]]:
    query = _base_query()
    if ids:
        query = query.where(Creation.id.in_(ids))
    result = session.execute(query.order_by(Creation.created_at.desc())).all()
    return [_serialize(row) for row in result]


@router.post("/export/{export_format}")
def export_creations(
    export_format: Literal["json", "csv"],
    session: SessionDep,
    payload: BatchRequest | None = None,
) -> Response:
    rows = _export_rows(session, payload.ids if payload else None)
    stamp = utc_now().strftime("%Y%m%d-%H%M")
    if export_format == "json":
        import json

        body = json.dumps(rows, ensure_ascii=False, indent=2).encode()
        media_type = "application/json"
    else:
        output = io.StringIO()
        fields = [
            "id",
            "name",
            "mediaType",
            "width",
            "height",
            "sizeBytes",
            "createdAt",
            "favorite",
        ]
        writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
        body = output.getvalue().encode("utf-8-sig")
        media_type = "text/csv"
    return Response(
        content=body,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="creations-{stamp}.{export_format}"'
        },
    )


@shared_router.get("/{token}")
def get_shared_creation(token: str, session: SessionDep) -> dict[str, Any]:
    row = session.execute(
        _base_query().where(
            CreationState.share_token == token,
            CreationState.share_enabled.is_(True),
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Shared creation not found")
    return api_success(_serialize(row))
