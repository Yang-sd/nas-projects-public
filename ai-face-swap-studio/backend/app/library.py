import hashlib
import re
import struct
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from backend.app.config import get_settings
from backend.app.database import get_session
from backend.app.model_registry import ModelRegistry, ModelRegistryError
from backend.app.models import (
    Asset,
    AssetPurpose,
    AssetStatus,
    FaceProfile,
    FaceProfileState,
    FaceStatus,
    utc_now,
)
from backend.app.responses import api_success
from worker.app.face_detection import YuNetFaceDetector

settings = get_settings()
assets_router = APIRouter(prefix=f"{settings.api_prefix}/assets", tags=["assets"])
faces_router = APIRouter(prefix=f"{settings.api_prefix}/faces", tags=["faces"])
SessionDep = Annotated[Session, Depends(get_session)]

ALLOWED_MIME_TYPES = {
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/gif",
    "video/mp4",
    "video/webm",
    "video/quicktime",
    "video/x-msvideo",
}
MIME_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
    "video/x-msvideo": ".avi",
}


class BatchAssetRequest(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=100)


class RenameFaceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)


def _media_url(storage_key: str | None) -> str | None:
    return f"/media/{storage_key}" if storage_key else None


@lru_cache(maxsize=2)
def _candidate_detector(model_path: str, detector_version: str) -> YuNetFaceDetector:
    return YuNetFaceDetector(
        Path(model_path),
        detector_version=detector_version,
        dynamic=settings.dynamic_detector_enabled,
    )


def _media_type(mime_type: str) -> str:
    if mime_type == "image/gif":
        return "gif"
    return "video" if mime_type.startswith("video/") else "image"


def _image_dimensions(content: bytes, mime_type: str) -> tuple[int, int]:
    try:
        if mime_type == "image/png" and content.startswith(b"\x89PNG"):
            return struct.unpack(">II", content[16:24])
        if mime_type == "image/gif" and content[:6] in {b"GIF87a", b"GIF89a"}:
            return struct.unpack("<HH", content[6:10])
        if mime_type == "image/jpeg" and content.startswith(b"\xff\xd8"):
            cursor = 2
            while cursor + 9 < len(content):
                if content[cursor] != 0xFF:
                    cursor += 1
                    continue
                marker = content[cursor + 1]
                segment_length = int.from_bytes(content[cursor + 2 : cursor + 4], "big")
                if marker in {
                    0xC0,
                    0xC1,
                    0xC2,
                    0xC3,
                    0xC5,
                    0xC6,
                    0xC7,
                    0xC9,
                    0xCA,
                    0xCB,
                    0xCD,
                    0xCE,
                    0xCF,
                }:
                    height = int.from_bytes(content[cursor + 5 : cursor + 7], "big")
                    width = int.from_bytes(content[cursor + 7 : cursor + 9], "big")
                    return width, height
                cursor += 2 + segment_length
        if mime_type == "image/webp" and content[8:12] == b"WEBP":
            chunk = content[12:16]
            if chunk == b"VP8X" and len(content) >= 30:
                width = int.from_bytes(content[24:27], "little") + 1
                height = int.from_bytes(content[27:30], "little") + 1
                return width, height
            if chunk == b"VP8L" and len(content) >= 25 and content[20] == 0x2F:
                width = 1 + content[21] + ((content[22] & 0x3F) << 8)
                height = 1 + (content[22] >> 6) + (content[23] << 2) + ((content[24] & 0x0F) << 10)
                return width, height
            marker = content.find(b"\x9d\x01\x2a", 20)
            if marker >= 0 and marker + 7 <= len(content):
                width = int.from_bytes(content[marker + 3 : marker + 5], "little") & 0x3FFF
                height = int.from_bytes(content[marker + 5 : marker + 7], "little") & 0x3FFF
                return width, height
    except (IndexError, struct.error):
        pass
    return 0, 0


def _validated_image_dimensions(content: bytes, mime_type: str) -> tuple[int, int]:
    expected_format = {
        "image/jpeg": "JPEG",
        "image/png": "PNG",
        "image/webp": "WEBP",
        "image/gif": "GIF",
    }[mime_type]
    try:
        with Image.open(BytesIO(content)) as image:
            width, height = image.size
            detected_format = image.format
            image.verify()
    except (Image.DecompressionBombError, OSError, UnidentifiedImageError, ValueError):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_image_content",
                "message": "图片已损坏或无法完整解码",
                "recovery": "请重新导出为 PNG、JPEG、WebP 或 GIF 后再上传",
            },
        ) from None
    if detected_format != expected_format or width <= 0 or height <= 0:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "image_format_mismatch",
                "message": "图片内容与声明格式不一致",
                "recovery": "请使用与文件内容一致的扩展名和格式重新上传",
            },
        )
    return width, height


def _safe_name(value: str) -> str:
    cleaned = re.sub(r"[\x00-\x1f/\\]+", "-", Path(value).name).strip(" .")
    return cleaned[:255] or "untitled"


def _serialize_asset(asset: Asset) -> dict[str, Any]:
    return {
        "id": asset.id,
        "name": asset.original_name,
        "purpose": asset.purpose.value,
        "mediaType": asset.media_type,
        "mimeType": asset.mime_type,
        "sizeBytes": asset.size_bytes,
        "width": asset.width,
        "height": asset.height,
        "status": asset.status.value,
        "createdAt": asset.created_at.isoformat(),
        "updatedAt": asset.updated_at.isoformat(),
        "deletedAt": asset.deleted_at.isoformat() if asset.deleted_at else None,
        "thumbnailUrl": _media_url(asset.thumbnail_key or asset.storage_key),
        "mediaUrl": _media_url(asset.storage_key),
    }


def _serialize_face(
    face: FaceProfile, asset: Asset, state: FaceProfileState | None
) -> dict[str, Any]:
    return {
        "id": face.id,
        "name": face.name,
        "status": face.status.value,
        "createdAt": face.created_at.isoformat(),
        "updatedAt": face.updated_at.isoformat(),
        "isDefault": bool(state and state.is_default),
        "previewUrl": _media_url(face.preview_key or asset.thumbnail_key or asset.storage_key),
        "sourceUrl": _media_url(asset.storage_key),
        "width": asset.width,
        "height": asset.height,
        "sizeBytes": asset.size_bytes,
        "crop": face.crop,
    }


def _get_asset(session: Session, asset_id: str, include_deleted: bool = False) -> Asset:
    query = select(Asset).where(
        Asset.id == asset_id,
        Asset.owner_id == "local-owner",
        Asset.purpose == AssetPurpose.SOURCE,
    )
    if not include_deleted:
        query = query.where(Asset.deleted_at.is_(None))
    asset = session.scalar(query)
    if asset is None:
        raise HTTPException(status_code=404, detail="Asset not found")
    return asset


def _get_face(session: Session, face_id: str) -> tuple[FaceProfile, Asset, FaceProfileState | None]:
    row = session.execute(
        select(FaceProfile, Asset, FaceProfileState)
        .join(Asset, Asset.id == FaceProfile.source_asset_id)
        .outerjoin(FaceProfileState, FaceProfileState.face_profile_id == FaceProfile.id)
        .where(
            FaceProfile.id == face_id,
            FaceProfile.owner_id == "local-owner",
            FaceProfile.deleted_at.is_(None),
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Face profile not found")
    return row


@assets_router.get("")
def list_assets(
    session: SessionDep,
    search: str = "",
    media_type: Literal["all", "image", "video", "gif"] = "all",
    sort: Literal["newest", "oldest", "name", "size"] = "newest",
    trash: bool = False,
    cursor: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=48)] = 12,
) -> dict[str, Any]:
    filters = [Asset.owner_id == "local-owner", Asset.purpose == AssetPurpose.SOURCE]
    filters.append(Asset.deleted_at.is_not(None) if trash else Asset.deleted_at.is_(None))
    if search.strip():
        filters.append(Asset.original_name.ilike(f"%{search.strip()}%"))
    if media_type != "all":
        filters.append(Asset.media_type == media_type)
    total = int(session.scalar(select(func.count()).select_from(Asset).where(*filters)) or 0)
    order = {
        "newest": Asset.created_at.desc(),
        "oldest": Asset.created_at.asc(),
        "name": Asset.original_name.asc(),
        "size": Asset.size_bytes.desc(),
    }[sort]
    assets = session.scalars(
        select(Asset).where(*filters).order_by(order, Asset.id).offset(cursor).limit(limit)
    ).all()
    active_base = [
        Asset.owner_id == "local-owner",
        Asset.purpose == AssetPurpose.SOURCE,
        Asset.deleted_at.is_(None),
    ]
    count_rows = session.execute(
        select(Asset.media_type, func.count()).where(*active_base).group_by(Asset.media_type)
    ).all()
    counts = {"all": 0, "image": 0, "video": 0, "gif": 0, "trash": 0}
    counts.update({str(kind): int(value) for kind, value in count_rows})
    counts["all"] = sum(counts[kind] for kind in ("image", "video", "gif"))
    counts["trash"] = int(
        session.scalar(
            select(func.count())
            .select_from(Asset)
            .where(
                Asset.owner_id == "local-owner",
                Asset.purpose == AssetPurpose.SOURCE,
                Asset.deleted_at.is_not(None),
            )
        )
        or 0
    )
    next_cursor = cursor + len(assets) if cursor + len(assets) < total else None
    return api_success(
        {"items": [_serialize_asset(asset) for asset in assets], "total": total, "counts": counts},
        {"nextCursor": next_cursor},
    )


@assets_router.post("/upload")
async def upload_asset(
    request: Request,
    session: SessionDep,
    name: str = Query(min_length=1, max_length=255),
    purpose: Literal["source", "face_source"] = "source",
) -> dict[str, Any]:
    mime_type = (request.headers.get("content-type") or "application/octet-stream").split(";")[0]
    if mime_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(status_code=415, detail="Unsupported file type")
    if purpose == "face_source" and not mime_type.startswith("image/"):
        raise HTTPException(status_code=415, detail="Face references must be images")
    content = await request.body()
    if not content:
        raise HTTPException(status_code=400, detail="File is empty")
    if len(content) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"File exceeds {settings.max_upload_mb} MB")
    width, height = (
        _validated_image_dimensions(content, mime_type)
        if mime_type.startswith("image/")
        else _image_dimensions(content, mime_type)
    )

    asset_id = str(uuid4())
    original_name = _safe_name(name)
    suffix = Path(original_name).suffix.lower() or MIME_EXTENSIONS[mime_type]
    directory = "faces" if purpose == "face_source" else "source"
    storage_key = f"uploads/{directory}/{asset_id}{suffix}"
    file_path = settings.resolved_storage_root / storage_key
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_bytes(content)
    asset = Asset(
        id=asset_id,
        owner_id="local-owner",
        purpose=AssetPurpose(purpose),
        media_type=_media_type(mime_type),
        original_name=original_name,
        mime_type=mime_type,
        size_bytes=len(content),
        width=width,
        height=height,
        sha256=hashlib.sha256(content).hexdigest(),
        storage_key=storage_key,
        thumbnail_key=storage_key if mime_type.startswith("image/") else None,
        status=AssetStatus.READY,
    )
    session.add(asset)
    session.flush()
    result: dict[str, Any] = {"asset": _serialize_asset(asset), "face": None}
    if purpose == "face_source":
        face = FaceProfile(
            id=str(uuid4()),
            owner_id="local-owner",
            source_asset_id=asset.id,
            name=Path(original_name).stem[:80] or "New face",
            crop={"x": 0.15, "y": 0.10, "width": 0.70, "height": 0.70},
            preview_key=storage_key,
            status=FaceStatus.READY,
        )
        session.add(face)
        session.flush()
        has_default = bool(
            session.scalar(
                select(func.count())
                .select_from(FaceProfileState)
                .where(FaceProfileState.is_default.is_(True))
            )
        )
        state = FaceProfileState(face_profile_id=face.id, is_default=not has_default)
        session.add(state)
        result["face"] = _serialize_face(face, asset, state)
    session.commit()
    return api_success(result)


@assets_router.get("/{asset_id}/face-candidates")
def list_face_candidates(asset_id: str, session: SessionDep) -> dict[str, Any]:
    """Return stable, clickable face boxes for an image source asset."""
    asset = _get_asset(session, asset_id)
    if asset.media_type != "image":
        raise HTTPException(status_code=422, detail="Face selection is available for images only")
    try:
        registry = ModelRegistry(settings)
        detector_status = registry.verify(settings.face_detector_model_id)
    except ModelRegistryError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "face_detector_unavailable",
                "message": "人脸检测模型尚未就绪",
                "recovery": str(exc),
            },
        ) from None
    if not detector_status.verified:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "face_detector_unavailable",
                "message": "人脸检测模型尚未就绪",
                "recovery": detector_status.state,
            },
        )
    path = settings.resolved_storage_root / asset.storage_key
    try:
        with Image.open(path) as image:
            target = ImageOps.exif_transpose(image).convert("RGB")
        detection = _candidate_detector(
            detector_status.path,
            detector_status.actual_sha256 or "unknown",
        ).detect(
            target,
            task_type="image",
            cache_identity=f"asset-sha256:{asset.sha256}",
        )
    except (FileNotFoundError, UnidentifiedImageError) as exc:
        raise HTTPException(status_code=409, detail="源图片已不可用") from exc
    candidates = []
    for index, face in enumerate(detection.faces):
        x, y, width, height = face.box
        candidates.append(
            {
                "index": index,
                "box": {
                    "x": round(max(0.0, x / target.width), 6),
                    "y": round(max(0.0, y / target.height), 6),
                    "width": round(max(0.0, width / target.width), 6),
                    "height": round(max(0.0, height / target.height), 6),
                },
                "score": round(float(face.score), 6),
            }
        )
    return api_success(
        {
            "assetId": asset.id,
            "width": target.width,
            "height": target.height,
            "candidates": candidates,
            "strategyVersion": detection.strategy_version,
            "detectorVersion": detection.detector_version,
            "attemptedSides": list(detection.attempted_sides),
            "retryReasons": list(detection.retry_reasons),
        }
    )


@assets_router.get("/{asset_id}")
def get_asset(asset_id: str, session: SessionDep) -> dict[str, Any]:
    return api_success(_serialize_asset(_get_asset(session, asset_id, include_deleted=True)))


@assets_router.delete("/{asset_id}")
def delete_asset(asset_id: str, session: SessionDep) -> dict[str, Any]:
    asset = _get_asset(session, asset_id)
    asset.deleted_at = utc_now()
    asset.status = AssetStatus.DELETED
    session.commit()
    return api_success({"deleted": [asset.id]})


@assets_router.post("/{asset_id}/restore")
def restore_asset(asset_id: str, session: SessionDep) -> dict[str, Any]:
    asset = _get_asset(session, asset_id, include_deleted=True)
    asset.deleted_at = None
    asset.status = AssetStatus.READY
    session.commit()
    return api_success({"restored": [asset.id]})


@assets_router.post("/batch-delete")
def batch_delete_assets(payload: BatchAssetRequest, session: SessionDep) -> dict[str, Any]:
    assets = session.scalars(
        select(Asset).where(
            Asset.owner_id == "local-owner",
            Asset.purpose == AssetPurpose.SOURCE,
            Asset.id.in_(payload.ids),
            Asset.deleted_at.is_(None),
        )
    ).all()
    now = utc_now()
    for asset in assets:
        asset.deleted_at = now
        asset.status = AssetStatus.DELETED
    session.commit()
    return api_success({"deleted": [asset.id for asset in assets]})


@faces_router.get("")
def list_faces(
    session: SessionDep,
    search: str = "",
    sort: Literal["newest", "oldest", "name"] = "newest",
) -> dict[str, Any]:
    query = (
        select(FaceProfile, Asset, FaceProfileState)
        .join(Asset, Asset.id == FaceProfile.source_asset_id)
        .outerjoin(FaceProfileState, FaceProfileState.face_profile_id == FaceProfile.id)
        .where(FaceProfile.owner_id == "local-owner", FaceProfile.deleted_at.is_(None))
    )
    if search.strip():
        query = query.where(FaceProfile.name.ilike(f"%{search.strip()}%"))
    order = {
        "newest": FaceProfile.created_at.desc(),
        "oldest": FaceProfile.created_at.asc(),
        "name": FaceProfile.name.asc(),
    }[sort]
    rows = session.execute(query.order_by(FaceProfileState.is_default.desc(), order)).all()
    return api_success({"items": [_serialize_face(*row) for row in rows], "total": len(rows)})


@faces_router.get("/{face_id}")
def get_face(face_id: str, session: SessionDep) -> dict[str, Any]:
    return api_success(_serialize_face(*_get_face(session, face_id)))


@faces_router.patch("/{face_id}")
def rename_face(face_id: str, payload: RenameFaceRequest, session: SessionDep) -> dict[str, Any]:
    face, asset, state = _get_face(session, face_id)
    face.name = payload.name.strip()
    if not face.name:
        raise HTTPException(status_code=422, detail="Name cannot be empty")
    session.commit()
    return api_success(_serialize_face(face, asset, state))


@faces_router.post("/{face_id}/default")
def set_default_face(face_id: str, session: SessionDep) -> dict[str, Any]:
    face, asset, state = _get_face(session, face_id)
    session.execute(update(FaceProfileState).values(is_default=False, updated_at=utc_now()))
    if state is None:
        state = FaceProfileState(face_profile_id=face.id, is_default=True)
        session.add(state)
    else:
        state.is_default = True
        state.updated_at = utc_now()
    session.commit()
    return api_success(_serialize_face(face, asset, state))


@faces_router.delete("/{face_id}")
def delete_face(face_id: str, session: SessionDep) -> dict[str, Any]:
    face, asset, state = _get_face(session, face_id)
    face.deleted_at = utc_now()
    face.status = FaceStatus.DELETED
    asset.deleted_at = face.deleted_at
    asset.status = AssetStatus.DELETED
    was_default = bool(state and state.is_default)
    if state:
        state.is_default = False
    session.flush()
    if was_default:
        next_face = session.scalar(
            select(FaceProfile)
            .where(FaceProfile.owner_id == "local-owner", FaceProfile.deleted_at.is_(None))
            .order_by(FaceProfile.created_at.desc())
        )
        if next_face:
            next_state = session.get(FaceProfileState, next_face.id)
            if next_state is None:
                next_state = FaceProfileState(face_profile_id=next_face.id)
                session.add(next_state)
            next_state.is_default = True
    session.commit()
    return api_success({"deleted": [face.id]})
