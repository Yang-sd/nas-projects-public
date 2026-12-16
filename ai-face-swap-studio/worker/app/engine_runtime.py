from collections.abc import Callable
from functools import lru_cache, partial
from pathlib import Path
from typing import Any

from backend.app.config import Settings, get_settings
from backend.app.model_registry import ModelRegistry
from worker.app.engine import ProgressCallback, run_preview_engine
from worker.app.face_detection import YuNetFaceDetector
from worker.app.landmark_engine import run_landmark_preview_engine

ImageEngine = Callable[
    [Path, Path, Path, dict[str, Any], dict[str, Any], ProgressCallback],
    tuple[int, int],
]


@lru_cache(maxsize=4)
def _detector(
    model_path: str,
    detector_version: str = "unknown",
    dynamic_enabled: bool = True,
) -> YuNetFaceDetector:
    return YuNetFaceDetector(
        Path(model_path),
        detector_version=detector_version,
        dynamic=dynamic_enabled,
    )


def clear_engine_sessions() -> None:
    _detector.cache_clear()


def engine_session_cache() -> dict[str, int]:
    info = _detector.cache_info()
    return {
        "hits": info.hits,
        "misses": info.misses,
        "maxSize": info.maxsize or 0,
        "currentSize": info.currsize,
    }


def resolve_image_engine(
    engine_version: str,
    settings: Settings | None = None,
) -> ImageEngine:
    if engine_version == "preview-v3":
        return run_preview_engine
    if engine_version == "landmark-preview-v1":
        active_settings = settings or get_settings()
        registry = ModelRegistry(active_settings)
        status = registry.verify(active_settings.face_detector_model_id)
        if not status.verified:
            raise RuntimeError("model_missing")
        return partial(
            run_landmark_preview_engine,
            detector=_detector(
                status.path,
                status.actual_sha256 or "unknown",
                active_settings.dynamic_detector_enabled,
            ),
        )
    if engine_version == "high-quality-v1":
        raise RuntimeError("engine_not_configured")
    raise RuntimeError("engine_not_configured")
