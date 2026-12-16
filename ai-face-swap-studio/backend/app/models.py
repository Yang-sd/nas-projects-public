from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy import Enum as SqlEnum
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


def utc_now() -> datetime:
    return datetime.now(UTC)


class AssetPurpose(StrEnum):
    SOURCE = "source"
    FACE_SOURCE = "face_source"
    CREATION_OUTPUT = "creation_output"


class AssetStatus(StrEnum):
    UPLOADING = "uploading"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"
    DELETED = "deleted"


class FaceStatus(StrEnum):
    PROCESSING = "processing"
    READY = "ready"
    NO_FACE = "no_face"
    MULTIPLE_FACES = "multiple_faces"
    FAILED = "failed"
    DELETED = "deleted"


class TaskStatus(StrEnum):
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class Asset(Base):
    __tablename__ = "assets"
    __table_args__ = (
        Index("ix_assets_owner_created", "owner_id", "created_at"),
        Index("ix_assets_owner_sha256", "owner_id", "sha256"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    purpose: Mapped[AssetPurpose] = mapped_column(
        SqlEnum(AssetPurpose, native_enum=False, length=32)
    )
    media_type: Mapped[str] = mapped_column(String(20), default="image")
    original_name: Mapped[str] = mapped_column(String(255))
    mime_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(500), unique=True)
    thumbnail_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[AssetStatus] = mapped_column(
        SqlEnum(AssetStatus, native_enum=False, length=32), default=AssetStatus.UPLOADING
    )
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FaceProfile(Base):
    __tablename__ = "face_profiles"
    __table_args__ = (
        Index("ix_face_profiles_owner_status_created", "owner_id", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    source_asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"), unique=True)
    name: Mapped[str] = mapped_column(String(80))
    crop: Mapped[dict[str, Any]] = mapped_column(JSON)
    preview_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    engine_ref: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[FaceStatus] = mapped_column(
        SqlEnum(FaceStatus, native_enum=False, length=32), default=FaceStatus.PROCESSING
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FaceProfileState(Base):
    __tablename__ = "face_profile_states"

    face_profile_id: Mapped[str] = mapped_column(
        ForeignKey("face_profiles.id", ondelete="CASCADE"), primary_key=True
    )
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class SwapTask(Base):
    __tablename__ = "swap_tasks"
    __table_args__ = (
        Index("ix_swap_tasks_owner_status_created", "owner_id", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    source_asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"))
    face_profile_id: Mapped[str] = mapped_column(ForeignKey("face_profiles.id"))
    status: Mapped[TaskStatus] = mapped_column(
        SqlEnum(TaskStatus, native_enum=False, length=32), default=TaskStatus.QUEUED
    )
    stage: Mapped[str | None] = mapped_column(String(32), nullable=True)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    engine_version: Mapped[str] = mapped_column(String(80), default="pending")
    settings_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TaskStageTrace(Base):
    __tablename__ = "task_stage_traces"
    __table_args__ = (Index("ix_task_stage_traces_task_attempt", "task_id", "attempt"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("swap_tasks.id", ondelete="CASCADE"))
    attempt: Mapped[int] = mapped_column(Integer)
    stage: Mapped[str] = mapped_column(String(48))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[float] = mapped_column()
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class TaskArtifact(Base):
    __tablename__ = "task_artifacts"
    __table_args__ = (Index("ix_task_artifacts_cache_key", "cache_key"),)

    task_id: Mapped[str] = mapped_column(
        ForeignKey("swap_tasks.id", ondelete="CASCADE"), primary_key=True
    )
    cache_key: Mapped[str] = mapped_column(String(64))
    result_asset_id: Mapped[str | None] = mapped_column(ForeignKey("assets.id"), nullable=True)
    cache_hit: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class ToolRun(Base):
    __tablename__ = "tool_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    tool: Mapped[str] = mapped_column(String(40))
    source_asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"))
    result_asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"), unique=True)
    settings_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Creation(Base):
    __tablename__ = "creations"
    __table_args__ = (Index("ix_creations_owner_created", "owner_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("swap_tasks.id"), unique=True)
    source_asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"))
    face_profile_id: Mapped[str] = mapped_column(ForeignKey("face_profiles.id"))
    result_asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CreationState(Base):
    __tablename__ = "creation_states"

    creation_id: Mapped[str] = mapped_column(
        ForeignKey("creations.id", ondelete="CASCADE"), primary_key=True
    )
    is_favorite: Mapped[bool] = mapped_column(Boolean, default=False)
    share_token: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    share_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    shared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class AppSettings(Base):
    __tablename__ = "app_settings"

    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    output_format: Mapped[str] = mapped_column(String(16), default="jpeg")
    output_quality: Mapped[int] = mapped_column(Integer, default=92)
    file_name_pattern: Mapped[str] = mapped_column(String(120), default="{source}-swap-{date}")
    storage_root: Mapped[str] = mapped_column(String(500))
    retain_failed_days: Mapped[int] = mapped_column(Integer, default=7)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class WorkspacePreferences(Base):
    __tablename__ = "workspace_preferences"

    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    theme: Mapped[str] = mapped_column(String(16), default="system")
    language: Mapped[str] = mapped_column(String(16), default="zh-CN")
    watermark_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    authorization_notice: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )
