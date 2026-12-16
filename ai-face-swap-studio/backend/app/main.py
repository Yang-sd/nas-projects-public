from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.staticfiles import StaticFiles

from backend.app.admin import router as admin_router
from backend.app.config import get_settings
from backend.app.creations import router as creations_router
from backend.app.creations import shared_router
from backend.app.database import SessionLocal, get_session, init_database
from backend.app.demo_data import seed_demo_creations
from backend.app.engine_catalog import default_engine_mode
from backend.app.library import assets_router, faces_router
from backend.app.model_registry import engine_capabilities
from backend.app.models import Asset, Creation, FaceProfile, SwapTask, TaskStatus
from backend.app.performance import router as performance_router
from backend.app.responses import api_error, api_success
from backend.app.storage import ensure_storage_layout, storage_snapshot
from backend.app.tasks import router as tasks_router
from backend.app.tools import router as tools_router

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_storage_layout()
    init_database()
    with SessionLocal() as session:
        seed_demo_creations(session)
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    docs_url="/docs" if settings.app_env != "production" else None,
    redoc_url=None,
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(creations_router)
app.include_router(shared_router)
app.include_router(assets_router)
app.include_router(faces_router)
app.include_router(tasks_router)
app.include_router(tools_router)
app.include_router(admin_router)
app.include_router(performance_router)
app.mount("/media", StaticFiles(directory=ensure_storage_layout()), name="media")


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    structured = exc.detail if isinstance(exc.detail, dict) else None
    message = (
        exc.detail
        if isinstance(exc.detail, str)
        else str(structured.get("message", "Request failed"))
        if structured
        else "Request failed"
    )
    return JSONResponse(
        status_code=exc.status_code,
        content=api_error(
            str(structured.get("code", "http_error")) if structured else "http_error",
            message,
            None if isinstance(exc.detail, str) else structured,
        ),
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content=api_error("validation_error", "Request validation failed", exc.errors()),
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    details: Any = str(exc) if settings.app_env == "development" else None
    return JSONResponse(
        status_code=500,
        content=api_error("internal_error", "Internal server error", details),
    )


@app.get("/healthz")
def health(session: Session = Depends(get_session)) -> dict[str, Any]:
    session.execute(text("SELECT 1"))
    return api_success(
        {
            "service": settings.app_name,
            "status": "healthy",
            "environment": settings.app_env,
            "database": settings.database_kind,
        }
    )


@app.get(f"{settings.api_prefix}/system/status")
def system_status(session: Session = Depends(get_session)) -> dict[str, Any]:
    session.execute(text("SELECT 1"))
    return api_success(
        {
            "environment": settings.app_env,
            "database": settings.database_kind,
            "gpuDevice": settings.gpu_device,
            "maxUploadMb": settings.max_upload_mb,
            "activeEngine": default_engine_mode(settings),
            "releaseScope": "private_local" if settings.private_local_mode else "public",
            "privateLocalMode": settings.private_local_mode,
            "engines": engine_capabilities(settings),
            "storage": storage_snapshot(),
        }
    )


@app.get(f"{settings.api_prefix}/dashboard")
def dashboard(session: Session = Depends(get_session)) -> dict[str, Any]:
    def count(model: type[Any]) -> int:
        return int(session.scalar(select(func.count()).select_from(model)) or 0)

    return api_success(
        {
            "faces": count(FaceProfile),
            "uploads": count(Asset),
            "creations": count(Creation),
            "activeTasks": int(
                session.scalar(
                    select(func.count())
                    .select_from(SwapTask)
                    .where(SwapTask.status.in_([TaskStatus.QUEUED, TaskStatus.PROCESSING]))
                )
                or 0
            ),
        }
    )
