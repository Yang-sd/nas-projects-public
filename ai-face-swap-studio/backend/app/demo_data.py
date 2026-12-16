import struct
import zlib
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.config import get_settings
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
    TaskStatus,
    utc_now,
)

DEMO_TITLES = (
    "Studio portrait · warm light",
    "Editorial profile · teal backdrop",
    "City evening portrait",
    "Monochrome close-up",
    "Product campaign frame",
    "Travel portrait · coast",
    "Motion study · soft focus",
    "Gallery portrait · coral wall",
    "Weekend snapshot",
    "Campaign loop · mint",
    "Portrait test · window light",
    "Final selection · dusk",
)

DEMO_PALETTES = (
    ((238, 183, 147), (52, 92, 93)),
    ((84, 167, 155), (233, 191, 157)),
    ((68, 82, 105), (230, 125, 93)),
    ((203, 207, 206), (55, 64, 66)),
    ((225, 112, 79), (56, 115, 108)),
    ((72, 134, 154), (236, 202, 154)),
)


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + kind
        + payload
        + struct.pack(">I", zlib.crc32(kind + payload))
    )


def _demo_png(
    width: int,
    height: int,
    palette: tuple[tuple[int, int, int], tuple[int, int, int]],
) -> bytes:
    first, second = palette
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            blend = (x + y * 0.55) / (width + height * 0.55)
            color = tuple(
                round(first[channel] * (1 - blend) + second[channel] * blend)
                for channel in range(3)
            )
            center_x = width * 0.52
            center_y = height * 0.39
            head = ((x - center_x) / (width * 0.18)) ** 2 + (
                (y - center_y) / (height * 0.22)
            ) ** 2 < 1
            shoulders = ((x - center_x) / (width * 0.38)) ** 2 + (
                (y - height * 0.86) / (height * 0.30)
            ) ** 2 < 1
            if head:
                color = tuple(min(255, channel + 42) for channel in color)
            elif shoulders:
                color = tuple(max(0, channel - 34) for channel in color)
            rows.extend(color)
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(bytes(rows), 9))
        + _png_chunk(b"IEND", b"")
    )


def seed_demo_creations(session: Session) -> None:
    settings = get_settings()
    if settings.app_env != "development" or not settings.seed_demo_data:
        return
    now = utc_now()
    source_path = settings.resolved_storage_root / "uploads/source/demo-source.png"
    face_path = settings.resolved_storage_root / "uploads/faces/demo-face.png"
    source_path.parent.mkdir(parents=True, exist_ok=True)
    face_path.parent.mkdir(parents=True, exist_ok=True)
    if not source_path.exists():
        source_path.write_bytes(_demo_png(640, 720, DEMO_PALETTES[0]))
    if not face_path.exists():
        face_path.write_bytes(_demo_png(640, 720, DEMO_PALETTES[1]))
    existing_source = session.get(Asset, "demo-source-asset")
    existing_face = session.get(Asset, "demo-face-asset")
    existing_profile = session.get(FaceProfile, "demo-face-profile")
    if existing_source:
        existing_source.thumbnail_key = "uploads/source/demo-source.png"
        existing_source.width = 640
        existing_source.height = 720
        existing_source.size_bytes = source_path.stat().st_size
    if existing_face:
        existing_face.thumbnail_key = "uploads/faces/demo-face.png"
        existing_face.width = 640
        existing_face.height = 720
        existing_face.size_bytes = face_path.stat().st_size
    if existing_profile:
        existing_profile.preview_key = "uploads/faces/demo-face.png"
        profile_state = session.get(FaceProfileState, existing_profile.id)
        if profile_state is None:
            session.add(FaceProfileState(face_profile_id=existing_profile.id, is_default=True))
    extra_sources = (
        ("demo-source-02", "campaign-portrait.png", DEMO_PALETTES[2]),
        ("demo-source-03", "coastal-portrait.png", DEMO_PALETTES[4]),
    )
    for index, (asset_id, original_name, palette) in enumerate(extra_sources, start=2):
        extra_path = settings.resolved_storage_root / f"uploads/source/{asset_id}.png"
        if not extra_path.exists():
            extra_path.write_bytes(_demo_png(640, 720, palette))
        extra_asset = session.get(Asset, asset_id)
        if extra_asset is None:
            session.add(
                Asset(
                    id=asset_id,
                    owner_id="local-owner",
                    purpose=AssetPurpose.SOURCE,
                    media_type="image",
                    original_name=original_name,
                    mime_type="image/png",
                    size_bytes=extra_path.stat().st_size,
                    width=640,
                    height=720,
                    sha256=f"{index + 20:064x}",
                    storage_key=f"uploads/source/{asset_id}.png",
                    thumbnail_key=f"uploads/source/{asset_id}.png",
                    status=AssetStatus.READY,
                    created_at=now - timedelta(days=index),
                    updated_at=now - timedelta(days=index),
                )
            )
    if int(session.scalar(select(func.count()).select_from(Creation)) or 0) > 0:
        session.commit()
        return

    source_asset = Asset(
        id="demo-source-asset",
        owner_id="local-owner",
        purpose=AssetPurpose.SOURCE,
        media_type="image",
        original_name="portrait-source.png",
        mime_type="image/png",
        size_bytes=source_path.stat().st_size,
        width=640,
        height=720,
        sha256="1" * 64,
        storage_key="uploads/source/demo-source.png",
        thumbnail_key="uploads/source/demo-source.png",
        status=AssetStatus.READY,
    )
    face_asset = Asset(
        id="demo-face-asset",
        owner_id="local-owner",
        purpose=AssetPurpose.FACE_SOURCE,
        media_type="image",
        original_name="face-reference.png",
        mime_type="image/png",
        size_bytes=face_path.stat().st_size,
        width=640,
        height=720,
        sha256="2" * 64,
        storage_key="uploads/faces/demo-face.png",
        thumbnail_key="uploads/faces/demo-face.png",
        status=AssetStatus.READY,
    )
    face_profile = FaceProfile(
        id="demo-face-profile",
        owner_id="local-owner",
        source_asset_id=face_asset.id,
        name="Studio face",
        crop={"x": 0.18, "y": 0.12, "width": 0.64, "height": 0.64},
        preview_key="uploads/faces/demo-face.png",
        status=FaceStatus.READY,
    )
    session.add_all([source_asset, face_asset, face_profile])
    session.add(FaceProfileState(face_profile_id=face_profile.id, is_default=True))

    creation_dir = settings.resolved_storage_root / "creations"
    creation_dir.mkdir(parents=True, exist_ok=True)
    media_types = ("image", "image", "video", "image", "gif", "image")
    for index, title in enumerate(DEMO_TITLES, start=1):
        file_name = f"demo-creation-{index:02d}.png"
        file_path = creation_dir / file_name
        if not file_path.exists():
            palette = DEMO_PALETTES[(index - 1) % len(DEMO_PALETTES)]
            file_path.write_bytes(_demo_png(640, 720, palette))
        created_at = now - timedelta(hours=(index - 1) * 13)
        media_type = media_types[(index - 1) % len(media_types)]
        task = SwapTask(
            id=f"demo-task-{index:02d}",
            owner_id="local-owner",
            source_asset_id=source_asset.id,
            face_profile_id=face_profile.id,
            status=TaskStatus.COMPLETED,
            stage="completed",
            progress=100,
            engine_version="demo-1.0",
            settings_snapshot={"quality": 92, "mode": "balanced"},
            created_at=created_at - timedelta(minutes=3),
            started_at=created_at - timedelta(minutes=2),
            finished_at=created_at,
        )
        result_asset = Asset(
            id=f"demo-result-{index:02d}",
            owner_id="local-owner",
            purpose=AssetPurpose.CREATION_OUTPUT,
            media_type=media_type,
            original_name=file_name,
            mime_type="image/png",
            size_bytes=file_path.stat().st_size,
            width=640,
            height=720,
            sha256=f"{index:064x}",
            storage_key=f"creations/{file_name}",
            thumbnail_key=f"creations/{file_name}",
            status=AssetStatus.READY,
            created_at=created_at,
            updated_at=created_at,
        )
        creation = Creation(
            id=f"demo-creation-{index:02d}",
            owner_id="local-owner",
            task_id=task.id,
            source_asset_id=source_asset.id,
            face_profile_id=face_profile.id,
            result_asset_id=result_asset.id,
            name=title,
            created_at=created_at,
            updated_at=created_at,
        )
        state = CreationState(
            creation_id=creation.id,
            is_favorite=index in {1, 4, 7},
            updated_at=created_at,
        )
        session.add_all([task, result_asset, creation, state])

    session.commit()
