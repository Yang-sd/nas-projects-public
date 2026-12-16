from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import get_settings
from backend.app.database import get_session
from backend.app.models import Asset, SwapTask, TaskStatus
from backend.app.responses import api_success

settings = get_settings()
router = APIRouter(prefix=f"{settings.api_prefix}/performance", tags=["performance"])

PerformancePreset = Literal["fast", "balanced", "quality"]
OutputFormat = Literal["png", "jpeg", "webp"]
SessionDep = Annotated[Session, Depends(get_session)]

PRESETS: dict[PerformancePreset, dict[str, Any]] = {
    "fast": {
        "processMaxSide": 1024,
        "maximumFaces": 4,
        "blendMode": "seamless",
        "colorTransfer": "lab_stats",
        "colorTransferStrength": 100,
        "restoration": "unavailable",
        "provider": "opencv-cpu",
    },
    "balanced": {
        "processMaxSide": 2048,
        "maximumFaces": 8,
        "blendMode": "seamless",
        "colorTransfer": "lab_stats",
        "colorTransferStrength": 100,
        "restoration": "unavailable",
        "provider": "opencv-cpu",
    },
    "quality": {
        "processMaxSide": 4096,
        "maximumFaces": 8,
        "blendMode": "seamless",
        "colorTransfer": "lab_stats",
        "colorTransferStrength": 100,
        "restoration": "unavailable",
        "provider": "opencv-cpu",
    },
}


@lru_cache(maxsize=1)
def _eta_model() -> dict[str, Any]:
    path = Path(__file__).resolve().parents[2] / "benchmarks" / "image-eta-model.json"
    return json.loads(path.read_text(encoding="utf-8"))


def estimate_image_performance(
    width: int,
    height: int,
    faces: int,
    output_format: OutputFormat,
    preset: PerformancePreset,
) -> dict[str, Any]:
    preset_config = PRESETS[preset]
    source_max_side = max(width, height)
    if source_max_side > 8192 or width * height > 32_000_000:
        return {
            "status": "reject",
            "errorCode": "image_budget_exceeded",
            "recovery": "缩小图片尺寸后重试",
        }
    if faces > int(preset_config["maximumFaces"]):
        return {
            "status": "reject",
            "errorCode": "face_budget_exceeded",
            "recovery": f"{preset} 预设最多支持 {preset_config['maximumFaces']} 张脸",
        }

    model = _eta_model()
    processed_max_side = min(source_max_side, int(preset_config["processMaxSide"]))
    measured_sides = sorted({int(item["maxSide"]) for item in model["buckets"]})
    measured_faces = sorted({int(item["faces"]) for item in model["buckets"]})
    side_bucket = next((value for value in measured_sides if value >= processed_max_side), None)
    face_bucket = next((value for value in measured_faces if value >= faces), None)
    if side_bucket is None or face_bucket is None:
        return {
            "status": "reject",
            "errorCode": "performance_range_unmeasured",
            "recovery": "降低分辨率或人脸数后重试",
        }
    bucket = next(
        item
        for item in model["buckets"]
        if int(item["maxSide"]) == side_bucket
        and int(item["faces"]) == face_bucket
        and item["format"] == output_format
    )
    p95_ms = float(bucket["p95Ms"])
    peak_rss_bytes = int(bucket["peakRssBytes"])
    status = "warning" if p95_ms > 8000 or peak_rss_bytes > 3_758_096_384 else "pass"
    return {
        "status": status,
        "errorCode": None,
        "recovery": None,
        "engineVersion": model["engineVersion"],
        "preset": preset,
        "processMaxSide": preset_config["processMaxSide"],
        "presetContract": preset_config,
        "processedMaxSide": processed_max_side,
        "measuredBucket": {
            "maxSide": side_bucket,
            "faces": face_bucket,
            "format": output_format,
        },
        "p50Ms": float(bucket["p50Ms"]),
        "p95Ms": p95_ms,
        "peakRssBytes": peak_rss_bytes,
        "stageP95Ms": bucket["stageP95Ms"],
        "modelStrategy": model["strategy"],
    }


@router.get("/estimate")
def performance_estimate(
    session: SessionDep,
    width: Annotated[int, Query(ge=1, le=20_000)],
    height: Annotated[int, Query(ge=1, le=20_000)],
    faces: Annotated[int, Query(ge=1, le=100)] = 1,
    output_format: OutputFormat = "png",
    preset: PerformancePreset = "balanced",
) -> dict[str, Any]:
    estimate = estimate_image_performance(width, height, faces, output_format, preset)
    if estimate["status"] == "reject":
        return api_success(estimate)

    queue_p50_ms = 0.0
    queue_p95_ms = 0.0
    active = session.execute(
        select(SwapTask, Asset)
        .join(Asset, Asset.id == SwapTask.source_asset_id)
        .where(SwapTask.status.in_([TaskStatus.QUEUED, TaskStatus.PROCESSING]))
    ).all()
    for task, source in active:
        task_settings = task.settings_snapshot
        selected = task_settings.get("targetFaceIndices")
        task_faces = 8 if selected == "all" else len(selected) if isinstance(selected, list) else 1
        task_format = str(task_settings.get("outputFormat", "png"))
        if task_format not in {"png", "jpeg", "webp"}:
            continue
        task_preset = str(task_settings.get("performancePreset", "balanced"))
        if task_preset not in PRESETS:
            task_preset = "balanced"
        queued = estimate_image_performance(
            source.width,
            source.height,
            task_faces,
            task_format,
            task_preset,
        )
        if queued["status"] == "reject":
            continue
        remaining = 1.0 if task.status == TaskStatus.QUEUED else max(0.0, 1 - task.progress / 100)
        queue_p50_ms += float(queued["p50Ms"]) * remaining
        queue_p95_ms += float(queued["p95Ms"]) * remaining

    estimate.update(
        {
            "queueDepth": len(active),
            "concurrencyLimit": 1,
            "queueDelayP50Ms": round(queue_p50_ms, 3),
            "queueDelayP95Ms": round(queue_p95_ms, 3),
            "totalP50Ms": round(queue_p50_ms + float(estimate["p50Ms"]), 3),
            "totalP95Ms": round(queue_p95_ms + float(estimate["p95Ms"]), 3),
        }
    )
    return api_success(estimate)
