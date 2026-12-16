import argparse
import hashlib
import logging
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import delete, select, update

from backend.app.config import get_settings
from backend.app.database import SessionLocal, init_database
from backend.app.models import (
    Asset,
    AssetPurpose,
    AssetStatus,
    Creation,
    FaceProfile,
    SwapTask,
    TaskArtifact,
    TaskStageTrace,
    TaskStatus,
)
from backend.app.storage import ensure_storage_layout
from worker.app.engine_runtime import clear_engine_sessions, resolve_image_engine
from worker.app.media_engine import run_gif_engine, run_video_engine
from worker.app.telemetry import resource_snapshot
from worker.app.tracing import TaskTracer, TraceRecord

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("face-swap-worker")
settings = get_settings()


def utc_now() -> datetime:
    return datetime.now(UTC)


def recover_interrupted_tasks() -> dict[str, int]:
    recovered = 0
    failed = 0
    recovered_at = utc_now()
    with SessionLocal.begin() as session:
        tasks = session.scalars(
            select(SwapTask).where(SwapTask.status == TaskStatus.PROCESSING)
        ).all()
        for task in tasks:
            interrupted_at = task.started_at or recovered_at
            if interrupted_at.tzinfo is None:
                interrupted_at = interrupted_at.replace(tzinfo=UTC)
            session.add(
                TaskStageTrace(
                    task_id=task.id,
                    attempt=task.attempt,
                    stage="worker_interrupted",
                    started_at=interrupted_at,
                    finished_at=recovered_at,
                    duration_ms=round(
                        max(
                            0.0,
                            (recovered_at - interrupted_at).total_seconds() * 1000,
                        ),
                        3,
                    ),
                    details={"errorCode": "worker_interrupted"},
                )
            )
            if task.attempt < settings.worker_max_attempts:
                task.status = TaskStatus.QUEUED
                task.stage = "queued"
                task.progress = 0
                task.attempt += 1
                task.error_code = None
                task.error_message = None
                task.started_at = None
                task.finished_at = None
                recovered += 1
            else:
                task.status = TaskStatus.FAILED
                task.stage = "failed"
                task.error_code = "worker_interrupted"
                task.error_message = "Worker 重启后任务已达到最大尝试次数"
                task.finished_at = recovered_at
                failed += 1
    return {"recovered": recovered, "failed": failed}


def _resource_error(snapshot: dict[str, object]) -> str | None:
    minimum_memory = settings.worker_min_free_memory_mb * 1024 * 1024
    minimum_disk = settings.worker_min_free_disk_mb * 1024 * 1024
    if int(snapshot.get("systemMemoryAvailableBytes") or 0) < minimum_memory:
        return "resource_unavailable"
    if int(snapshot.get("diskFreeBytes") or 0) < minimum_disk:
        return "resource_unavailable"
    return None


def _error_code(exc: Exception) -> str:
    if isinstance(exc, MemoryError):
        return "out_of_memory"
    value = str(exc)
    if value.startswith("quality_retry_requested:"):
        return "quality_retry_requested"
    if value.startswith("quality_rejected:"):
        return "quality_rejected"
    known = {
        "engine_not_configured",
        "face_alignment_failed",
        "face_region_invalid",
        "face_selection_empty",
        "face_selection_invalid",
        "face_selection_out_of_range",
        "face_selection_too_large",
        "face_tracking_confirmation_required",
        "face_tracking_lost",
        "model_missing",
        "multiple_faces_confirmation_required",
        "out_of_memory",
        "provider_unavailable",
        "quality_rejected",
        "quality_retry_requested",
        "resource_unavailable",
        "source_face_not_found",
        "target_face_not_found",
        "task_input_missing",
        "video_has_no_frames",
        "video_metadata_unavailable",
        "video_too_long",
        "worker_interrupted",
    }
    if value in known or value.startswith("task_"):
        return value
    return "processing_failed"


def effective_task_priority(task: SwapTask, now: datetime | None = None) -> int:
    reference = now or utc_now()
    created_at = task.created_at
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=UTC)
    waited_seconds = max(0.0, (reference - created_at).total_seconds())
    aging_seconds = max(1.0, settings.worker_priority_aging_seconds)
    return int(task.settings_snapshot.get("priority", 0)) + int(waited_seconds // aging_seconds)


def claim_next_task() -> str | None:
    with SessionLocal.begin() as session:
        queued_tasks = session.scalars(
            select(SwapTask)
            .where(SwapTask.status == TaskStatus.QUEUED)
            .order_by(SwapTask.created_at, SwapTask.id)
            .limit(100)
        ).all()
        if not queued_tasks:
            return None
        task_id = max(
            queued_tasks,
            key=lambda task: (
                effective_task_priority(task),
                -task.created_at.timestamp(),
            ),
        ).id
        result = session.execute(
            update(SwapTask)
            .where(SwapTask.id == task_id, SwapTask.status == TaskStatus.QUEUED)
            .values(
                status=TaskStatus.PROCESSING,
                stage="preparing",
                progress=5,
                started_at=utc_now(),
            )
        )
        return task_id if result.rowcount == 1 else None


def update_progress(task_id: str, stage: str, progress: int) -> None:
    with SessionLocal.begin() as session:
        task = session.get(SwapTask, task_id)
        if task is None or task.status == TaskStatus.CANCELLED:
            raise RuntimeError("task_cancelled")
        task.stage = stage
        task.progress = progress


def _cached_asset(task_id: str, artifact: TaskArtifact) -> Asset | None:
    with SessionLocal() as session:
        previous = session.execute(
            select(TaskArtifact, SwapTask, Asset)
            .join(SwapTask, SwapTask.id == TaskArtifact.task_id)
            .join(Asset, Asset.id == TaskArtifact.result_asset_id)
            .where(
                TaskArtifact.cache_key == artifact.cache_key,
                TaskArtifact.task_id != task_id,
                TaskArtifact.result_asset_id.is_not(None),
                SwapTask.status == TaskStatus.COMPLETED,
                Asset.deleted_at.is_(None),
            )
            .order_by(SwapTask.finished_at.desc())
            .limit(1)
        ).one_or_none()
        return previous[2] if previous else None


def _result_extension(output_format: str) -> tuple[str, str, str]:
    return {
        "png": (".png", "image/png", "image"),
        "jpeg": (".jpg", "image/jpeg", "image"),
        "webp": (".webp", "image/webp", "image"),
        "mp4": (".mp4", "video/mp4", "video"),
        "gif": (".gif", "image/gif", "gif"),
    }[output_format]


def _persist_traces(task_id: str, attempt: int, records: tuple[TraceRecord, ...]) -> None:
    with SessionLocal.begin() as session:
        session.execute(
            delete(TaskStageTrace).where(
                TaskStageTrace.task_id == task_id,
                TaskStageTrace.attempt == attempt,
            )
        )
        session.add_all(
            [
                TaskStageTrace(
                    task_id=task_id,
                    attempt=attempt,
                    stage=record.stage,
                    started_at=record.started_at,
                    finished_at=record.finished_at,
                    duration_ms=record.duration_ms,
                    details=record.details,
                )
                for record in records
            ]
        )


def process_task(task_id: str) -> None:
    output_path: Path | None = None
    tracer = TaskTracer("loading_task", resource_snapshot)
    queue_record: TraceRecord | None = None
    attempt = 1
    try:
        with SessionLocal() as session:
            task = session.get(SwapTask, task_id)
            artifact = session.get(TaskArtifact, task_id)
            if task is None or artifact is None:
                raise RuntimeError("task_metadata_missing")
            source = session.get(Asset, task.source_asset_id)
            face = session.get(FaceProfile, task.face_profile_id)
            face_asset = session.get(Asset, face.source_asset_id) if face else None
            if source is None or face is None or face_asset is None:
                raise RuntimeError("task_input_missing")
            source_path = settings.resolved_storage_root / source.storage_key
            face_path = settings.resolved_storage_root / face_asset.storage_key
            source_id = source.id
            face_id = face.id
            source_name = Path(source.original_name).stem
            crop = dict(face.crop)
            task_settings = dict(task.settings_snapshot)
            task_settings["_identityDetectionCacheIdentity"] = f"asset-sha256:{face_asset.sha256}"
            task_settings["_robustAlignmentEnabled"] = settings.robust_alignment_enabled
            task_settings["_stableFaceMatchingEnabled"] = settings.stable_face_matching_enabled
            task_settings["_temporalTrackingEnabled"] = settings.temporal_tracking_enabled
            task_settings["_adaptiveRoiEnabled"] = settings.adaptive_roi_enabled
            task_settings["_occlusionMaskEnabled"] = settings.occlusion_mask_enabled
            task_settings["_adaptiveColorEnabled"] = settings.adaptive_color_enabled
            task_settings["_conditionalRestorationEnabled"] = (
                settings.conditional_restoration_enabled
            )
            task_settings["_restorationModelId"] = (
                settings.restoration_model_id
                if settings.restoration_license_acknowledged
                else ""
            )
            task_settings["_restorationDiagnostics"] = []
            task_settings["_temporalDiagnostics"] = []
            task_settings["_qualityDecisions"] = []
            task_settings["_qualityRetryCount"] = max(0, task.attempt - 1)
            if source.media_type == "image":
                task_settings["_targetDetectionCacheIdentity"] = f"asset-sha256:{source.sha256}"
            attempt = task.attempt
            selected_engine_version = task.engine_version
            provenance = task_settings.get("provenance", {})
            common_details = {
                "engineVersion": selected_engine_version,
                "pipelineVersion": provenance.get("pipelineVersion", "legacy"),
                "provider": provenance.get("provider", "unknown"),
                "sourceWidth": source.width,
                "sourceHeight": source.height,
                "requestedFaceCount": 1,
            }
            tracer.set_common_details(common_details)
            queue_finished = task.started_at or utc_now()
            queue_record = TraceRecord(
                stage="queue",
                started_at=task.created_at,
                finished_at=queue_finished,
                duration_ms=round(
                    max(0.0, (queue_finished - task.created_at).total_seconds() * 1000),
                    3,
                ),
                details={**common_details, "resourcesAtFinish": resource_snapshot()},
            )
            tracer.transition(
                "cache_lookup",
                {
                    "engineVersion": selected_engine_version,
                    "mediaType": source.media_type,
                    "sourceWidth": source.width,
                    "sourceHeight": source.height,
                },
            )
            cached = _cached_asset(task_id, artifact)

        extension, mime_type, result_media_type = _result_extension(
            str(task_settings.get("outputFormat", "png"))
        )
        result_asset_id = str(uuid4())
        result_key = f"creations/{result_asset_id}{extension}"
        output_path = settings.resolved_storage_root / result_key
        if cached:
            tracer.transition("cache_copy")
            update_progress(task_id, "cache", 72)
            cached_path = settings.resolved_storage_root / cached.storage_key
            output_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(cached_path, output_path)
            width, height = cached.width, cached.height
            cache_hit = True
        else:
            tracer.transition("engine_prepare")
            unavailable = _resource_error(resource_snapshot())
            if unavailable:
                raise RuntimeError(unavailable)
            image_engine = resolve_image_engine(selected_engine_version, settings)

            def progress_callback(stage: str, progress: int) -> None:
                tracer.transition(stage)
                update_progress(task_id, stage, progress)

            if source.media_type == "video":
                width, height = run_video_engine(
                    source_path,
                    face_path,
                    output_path,
                    crop,
                    task_settings,
                    progress_callback,
                    settings.max_video_seconds,
                    image_engine,
                )
            elif source.media_type == "gif":
                width, height = run_gif_engine(
                    source_path,
                    face_path,
                    output_path,
                    crop,
                    task_settings,
                    progress_callback,
                    image_engine,
                )
            else:
                width, height = image_engine(
                    source_path,
                    face_path,
                    output_path,
                    crop,
                    task_settings,
                    progress_callback,
                )
            quality_decisions = task_settings.get("_qualityDecisions")
            if isinstance(quality_decisions, list) and quality_decisions:
                tracer.transition("quality_audit", {"decisions": quality_decisions})
                retryable = next(
                    (
                        item
                        for item in quality_decisions
                        if item.get("decision") == "retry_conservative"
                    ),
                    None,
                )
                rejected = next(
                    (item for item in quality_decisions if item.get("decision") == "reject"),
                    None,
                )
                if retryable is not None:
                    raise RuntimeError(
                        f"quality_retry_requested:{retryable.get('reason', 'quality_signal_low')}"
                    )
                if rejected is not None:
                    raise RuntimeError(
                        f"quality_rejected:{rejected.get('reason', 'quality_signal_rejected')}"
                    )
            cache_hit = False
            tracking_diagnostics = task_settings.get("_faceTrackingDiagnostics")
            if isinstance(tracking_diagnostics, list) and tracking_diagnostics:
                costs = sorted(
                    float(item["matchingCostMs"])
                    for item in tracking_diagnostics
                    if "matchingCostMs" in item
                )
                tracer.transition(
                    "tracking_summary",
                    {
                        "frames": len(tracking_diagnostics),
                        "matchingCostP50Ms": costs[len(costs) // 2] if costs else 0,
                        "matchingCostP95Ms": (
                            costs[min(len(costs) - 1, round((len(costs) - 1) * 0.95))]
                            if costs
                            else 0
                        ),
                        "confirmationCount": sum(
                            item.get("decision") != "pass" for item in tracking_diagnostics
                        ),
                    },
                )
            restoration_diagnostics = task_settings.get("_restorationDiagnostics")
            if isinstance(restoration_diagnostics, list) and restoration_diagnostics:
                tracer.transition(
                    "restoration_summary",
                    {
                        "faces": len(restoration_diagnostics),
                        "applied": sum(
                            item.get("status") == "applied"
                            for item in restoration_diagnostics
                        ),
                        "fallbacks": sum(
                            item.get("status") == "fallback"
                            for item in restoration_diagnostics
                        ),
                        "reasons": sorted(
                            {str(item.get("reason")) for item in restoration_diagnostics}
                        ),
                        "restorationP95Ms": sorted(
                            float(item.get("elapsed_ms", 0))
                            for item in restoration_diagnostics
                        )[
                            min(
                                len(restoration_diagnostics) - 1,
                                round((len(restoration_diagnostics) - 1) * 0.95),
                            )
                        ],
                    },
                )
            temporal_diagnostics = task_settings.get("_temporalDiagnostics")
            if isinstance(temporal_diagnostics, list) and temporal_diagnostics:
                tracer.transition(
                    "temporal_summary",
                    {
                        "frames": len(temporal_diagnostics),
                        "detectorFrames": sum(
                            item.get("mode") == "detector" for item in temporal_diagnostics
                        ),
                        "opticalFlowFrames": sum(
                            item.get("mode") == "optical_flow" for item in temporal_diagnostics
                        ),
                        "shotChanges": sum(
                            bool(item.get("shot_changed")) for item in temporal_diagnostics
                        ),
                        "flowP95Ms": sorted(
                            float(item.get("elapsed_ms", 0))
                            for item in temporal_diagnostics
                        )[min(
                            len(temporal_diagnostics) - 1,
                            round((len(temporal_diagnostics) - 1) * 0.95),
                        )],
                        "confidenceMin": min(
                            float(item.get("flow_confidence", 0))
                            for item in temporal_diagnostics
                        ),
                    },
                )

        tracer.transition("reading_output")
        content = output_path.read_bytes()
        tracer.transition("persisting")
        with SessionLocal.begin() as session:
            task = session.get(SwapTask, task_id)
            artifact = session.get(TaskArtifact, task_id)
            if task is None or artifact is None or task.status == TaskStatus.CANCELLED:
                raise RuntimeError("task_cancelled")
            result_asset = Asset(
                id=result_asset_id,
                owner_id="local-owner",
                purpose=AssetPurpose.CREATION_OUTPUT,
                media_type=result_media_type,
                original_name=f"{source_name}-face-swap{extension}",
                mime_type=mime_type,
                size_bytes=len(content),
                width=width,
                height=height,
                sha256=hashlib.sha256(content).hexdigest(),
                storage_key=result_key,
                thumbnail_key=result_key,
                status=AssetStatus.READY,
            )
            creation = Creation(
                id=str(uuid4()),
                owner_id="local-owner",
                task_id=task.id,
                source_asset_id=source_id,
                face_profile_id=face_id,
                result_asset_id=result_asset.id,
                name=f"{source_name} · Face Swap",
            )
            session.add_all([result_asset, creation])
            artifact.result_asset_id = result_asset.id
            artifact.cache_hit = cache_hit
            task.status = TaskStatus.COMPLETED
            task.stage = "completed"
            task.progress = 100
            task.finished_at = utc_now()
        records = tracer.finish({"cacheHit": cache_hit, "outputBytes": len(content)})
        if queue_record:
            records = (queue_record, *records)
        _persist_traces(task_id, attempt, records)
        logger.info("Completed task %s%s", task_id, " from cache" if cache_hit else "")
    except Exception as exc:
        error_code = _error_code(exc)
        if error_code in {"out_of_memory", "provider_unavailable"}:
            clear_engine_sessions()
        if output_path and output_path.exists():
            output_path.unlink(missing_ok=True)
        with SessionLocal.begin() as session:
            task = session.get(SwapTask, task_id)
            should_retry_quality = bool(
                task
                and error_code == "quality_retry_requested"
                and task.attempt < settings.worker_max_attempts
            )
            if task and task.status != TaskStatus.CANCELLED:
                task.error_code = None if should_retry_quality else error_code
                task.error_message = None if should_retry_quality else {
                    "task_input_missing": "任务输入已失效",
                    "engine_not_configured": "当前换脸引擎尚未安装",
                    "model_missing": "当前模式所需模型尚未安装或校验失败",
                    "source_face_not_found": "没有在脸部素材中识别到人脸",
                    "target_face_not_found": "没有在目标素材中识别到人脸",
                    "face_alignment_failed": "人脸关键点无法可靠对齐",
                    "landmark_geometry_invalid": "检测到异常人脸关键点，请换图或确认目标人脸",
                    "face_region_invalid": "人脸融合区域无效",
                    "face_selection_empty": "至少需要选择一张目标人脸",
                    "face_selection_invalid": "目标人脸选择无效",
                    "face_selection_out_of_range": "选择的目标人脸已不在检测结果中",
                    "face_selection_too_large": "单张图片最多处理 8 张人脸",
                    "multiple_faces_confirmation_required": (
                        "检测到多张人脸，请明确选择最大脸或全部人脸"
                    ),
                    "face_tracking_confirmation_required": "人脸跟踪不确定，请重新确认目标人脸",
                    "face_tracking_lost": "已选择的人脸离开画面，请重新确认或缩短素材",
                    "provider_unavailable": "当前推理 Provider 不可用",
                    "out_of_memory": "处理任务时内存不足",
                    "resource_unavailable": "当前可用内存或磁盘空间不足",
                    "video_too_long": "视频超过允许时长",
                    "video_metadata_unavailable": "无法读取视频元数据",
                    "quality_rejected": "质量门禁未通过，请确认目标人脸后重试",
                    "quality_retry_requested": "质量信号偏低，正在保守重试",
                }.get(error_code, "图片处理失败，请重试")
                if should_retry_quality:
                    task.status = TaskStatus.QUEUED
                    task.stage = "queued"
                    task.progress = 0
                    task.attempt += 1
                    task.started_at = None
                    task.finished_at = None
                else:
                    task.status = TaskStatus.FAILED
                    task.stage = "failed"
                    task.finished_at = utc_now()
        tracer.transition(
            "quality_retry" if error_code == "quality_retry_requested" else "failed",
            {"errorCode": error_code},
        )
        records = tracer.finish()
        if queue_record:
            records = (queue_record, *records)
        _persist_traces(task_id, attempt, records)
        logger.exception("Failed task %s", task_id)


def run_once() -> int:
    task_id = claim_next_task()
    if task_id is None:
        logger.debug("Worker ready; queued tasks: 0")
        return 0
    process_task(task_id)
    return 1


def main() -> None:
    parser = argparse.ArgumentParser(description="AI Face Swap Studio worker")
    parser.add_argument("--once", action="store_true", help="Process one queued task and exit")
    args = parser.parse_args()
    ensure_storage_layout()
    init_database()
    recovery = recover_interrupted_tasks()
    if recovery["recovered"] or recovery["failed"]:
        logger.warning(
            "Recovered interrupted tasks: queued=%s failed=%s",
            recovery["recovered"],
            recovery["failed"],
        )
    if args.once:
        run_once()
        return

    logger.info(
        "Worker started; engine: %s; GPU device: %s", settings.face_swap_engine, settings.gpu_device
    )
    while True:
        processed = run_once()
        if not processed:
            time.sleep(settings.worker_poll_seconds)


if __name__ == "__main__":
    main()
