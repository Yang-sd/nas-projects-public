from collections.abc import Generator
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.app.config import get_settings


class Base(DeclarativeBase):
    pass


settings = get_settings()
connect_args = {"check_same_thread": False} if settings.database_kind == "sqlite" else {}
engine = create_engine(settings.database_url, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def ensure_database_parent() -> None:
    if settings.database_url.startswith("sqlite:///"):
        database_path = Path(settings.database_url.removeprefix("sqlite:///"))
        database_path.expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)


def init_database() -> None:
    from backend.app.models import (
        AppSettings,
        CreationState,
        FaceProfileState,
        TaskArtifact,
        ToolRun,
        User,
        WorkspacePreferences,
    )

    _ = (CreationState, FaceProfileState, TaskArtifact, ToolRun, WorkspacePreferences)

    ensure_database_parent()
    Base.metadata.create_all(bind=engine)
    with SessionLocal.begin() as session:
        owner = session.get(User, "local-owner")
        if owner is None:
            session.add(User(id="local-owner", display_name="Local workspace"))
        app_settings = session.get(AppSettings, "local-owner")
        if app_settings is None:
            session.add(
                AppSettings(
                    owner_id="local-owner",
                    storage_root=str(settings.resolved_storage_root),
                )
            )
        preferences = session.get(WorkspacePreferences, "local-owner")
        if preferences is None:
            session.add(WorkspacePreferences(owner_id="local-owner"))


def get_session() -> Generator[Session, None, None]:
    with SessionLocal() as session:
        yield session


def database_pool_snapshot() -> dict[str, int | str | None]:
    pool = engine.pool

    def metric(name: str) -> int | None:
        value = getattr(pool, name, None)
        if not callable(value):
            return None
        try:
            return int(value())
        except (NotImplementedError, TypeError):
            return None

    return {
        "class": type(pool).__name__,
        "status": pool.status(),
        "size": metric("size"),
        "checkedIn": metric("checkedin"),
        "checkedOut": metric("checkedout"),
        "overflow": metric("overflow"),
    }
