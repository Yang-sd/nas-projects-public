import hashlib
import io
import json
import re
import shutil
import zipfile
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote

import psutil
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import get_settings
from backend.app.database import get_session
from backend.app.models import (
    Asset,
    Creation,
    SwapTask,
    TaskStatus,
    WorkspacePreferences,
    utc_now,
)
from backend.app.responses import api_success

settings = get_settings()
router = APIRouter(prefix=settings.api_prefix, tags=["workspace"])
SessionDep = Annotated[Session, Depends(get_session)]


class PreferencesRequest(BaseModel):
    theme: Literal["light", "dark", "system"]
    language: Literal["zh-CN", "en"]
    watermark_enabled: bool


class PriorityRequest(BaseModel):
    priority: int


def _safe_sample_path(value: object) -> Path | None:
    if not isinstance(value, str) or not value:
        return None
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = Path.cwd() / candidate
    try:
        resolved = candidate.resolve()
        resolved.relative_to(settings.resolved_benchmark_root)
    except (OSError, ValueError):
        return None
    if resolved.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
        return None
    return resolved if resolved.is_file() else None


def _sample_token(path: Path) -> str:
    relative = path.relative_to(settings.resolved_benchmark_root)
    return hashlib.sha256(relative.as_posix().encode()).hexdigest()[:32]


def _sample_index() -> dict[str, Path]:
    index: dict[str, Path] = {}
    for report_path in settings.resolved_benchmark_root.rglob("*.json"):
        try:
            if report_path.stat().st_size > 8 * 1024 * 1024:
                continue
            payload = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        stack = [payload]
        while stack:
            value = stack.pop()
            if isinstance(value, dict):
                sample = _safe_sample_path(value.get("outputPath"))
                if sample:
                    index[_sample_token(sample)] = sample
                stack.extend(value.values())
            elif isinstance(value, list):
                stack.extend(value)
    return index


def _sample_url(payload: dict[str, Any]) -> str | None:
    stack: list[object] = [payload]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            sample = _safe_sample_path(value.get("outputPath"))
            if sample:
                return f"{settings.api_prefix}/benchmarks/samples/{quote(_sample_token(sample))}"
            stack.extend(value.values())
        elif isinstance(value, list):
            stack.extend(value)
    return None


def _failure_codes(payload: dict[str, Any]) -> dict[str, int]:
    values: Counter[str] = Counter()
    for iteration in payload.get("iterations", []):
        error = iteration.get("error") if isinstance(iteration, dict) else None
        if isinstance(error, dict) and error.get("code"):
            values[str(error["code"])] += 1
    return dict(sorted(values.items()))


def _provenance_fields(payload: dict[str, Any]) -> dict[str, Any]:
    provenance = payload.get("provenance") if isinstance(payload.get("provenance"), dict) else {}
    models = provenance.get("models") if isinstance(provenance.get("models"), list) else []
    return {
        "provider": str(provenance.get("provider", "unknown")),
        "device": str(provenance.get("device", "unknown")),
        "modelIds": [
            str(item.get("id"))
            for item in models
            if isinstance(item, dict) and item.get("id")
        ],
    }


@router.get("/benchmarks/samples/{token}")
def benchmark_sample(token: str) -> FileResponse:
    if not re.fullmatch(r"[0-9a-f]{32}", token):
        raise HTTPException(status_code=404, detail="Benchmark sample not found")
    sample = _sample_index().get(token)
    if sample is None:
        raise HTTPException(status_code=404, detail="Benchmark sample not found")
    return FileResponse(sample, filename=f"sample{sample.suffix.lower()}")


@router.get("/benchmarks")
def benchmark_reports() -> dict[str, Any]:
    reports: list[dict[str, Any]] = []
    benchmark_root = settings.resolved_benchmark_root
    for report_path in sorted(
        benchmark_root.glob("*.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    ):
        try:
            if report_path.stat().st_size > 4 * 1024 * 1024:
                continue
            payload = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if payload.get("reportType") == "device_performance_matrix":
            for index, row in enumerate(payload.get("rows", [])):
                run = row.get("run") if isinstance(row, dict) else None
                if not isinstance(run, dict) or not isinstance(run.get("summary"), dict):
                    continue
                summary = run["summary"]
                total = summary.get("totalMs") or {}
                peak_rss = summary.get("peakRssBytes") or {}
                reports.append(
                    {
                        "reportName": report_path.name,
                        "runId": f"matrix:{report_path.stem}:{index}",
                        "createdAt": run.get("createdAt") or payload.get("generatedAt"),
                        "engineVersion": row.get("engineVersion", "unknown"),
                        "pipelineVersion": run.get("pipelineVersion", "matrix"),
                        "datasetCaseId": (run.get("datasetCase") or {}).get("id"),
                        "runs": int(summary.get("runs", 0)),
                        "successCount": int(summary.get("successCount", 0)),
                        "failureCount": int(summary.get("failureCount", 0)),
                        "p50Ms": float(total.get("p50", 0)),
                        "p95Ms": float(total.get("p95", 0)),
                        "peakRssBytes": int(peak_rss.get("max", 0)),
                        "gateStatus": (row.get("gate") or {}).get("status", "not_evaluated"),
                        "failureCodes": _failure_codes(run),
                        "stageP95Ms": summary.get("stageP95Ms", {}),
                        "difficultyTags": (run.get("datasetCase") or {}).get("difficultyTags", []),
                        "inputMaxSide": row.get("requestedMaxSide"),
                        "sampleUrl": _sample_url(run),
                        **_provenance_fields(run),
                    }
                )
            continue
        if not payload.get("runId") or not isinstance(payload.get("summary"), dict):
            continue
        summary = payload["summary"]
        total = summary.get("totalMs") if isinstance(summary.get("totalMs"), dict) else {}
        peak_rss = (
            summary.get("peakRssBytes")
            if isinstance(summary.get("peakRssBytes"), dict)
            else {}
        )
        reports.append(
            {
                "reportName": report_path.name,
                "runId": payload["runId"],
                "createdAt": payload.get("createdAt")
                or datetime.fromtimestamp(report_path.stat().st_mtime, UTC).isoformat(),
                "engineVersion": payload.get("engineVersion", "unknown"),
                "pipelineVersion": payload.get("pipelineVersion", "legacy"),
                "datasetCaseId": (payload.get("datasetCase") or {}).get("id"),
                "runs": int(summary.get("runs", 0)),
                "successCount": int(summary.get("successCount", summary.get("runs", 0))),
                "failureCount": int(summary.get("failureCount", 0)),
                "p50Ms": float(total.get("p50", 0)),
                "p95Ms": float(total.get("p95", 0)),
                "peakRssBytes": int(peak_rss.get("max", 0)),
                "gateStatus": "failed" if int(summary.get("failureCount", 0)) else "not_evaluated",
                "failureCodes": _failure_codes(payload),
                "stageP95Ms": summary.get("stageP95Ms", {}),
                "difficultyTags": (payload.get("datasetCase") or {}).get("difficultyTags", []),
                "inputMaxSide": max(payload.get("inputs", {}).get("sourceSize", [0])),
                "sampleUrl": _sample_url(payload),
                **_provenance_fields(payload),
            }
        )
    for summary_path in benchmark_root.glob("suites/*/summary.json"):
        try:
            payload = json.loads(summary_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        suite_run_id = payload.get("suiteRunId")
        engine_rows = (payload.get("summary") or {}).get("engines")
        if not suite_run_id or not isinstance(engine_rows, dict):
            continue
        for engine_version, summary in engine_rows.items():
            if not isinstance(summary, dict):
                continue
            manifest_path = summary_path.parent / "experiment-manifest.json"
            manifest: dict[str, Any] = {}
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                pass
            provenance = (manifest.get("provenance") or {}).get(engine_version, {})
            report_candidates = sorted(
                (summary_path.parent / "reports" / engine_version).glob("*.json")
            )
            sample_payload: dict[str, Any] = {}
            if report_candidates:
                try:
                    sample_payload = json.loads(report_candidates[0].read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    pass
            reports.append(
                {
                    "reportName": f"suites/{suite_run_id}",
                    "runId": f"{suite_run_id}:{engine_version}",
                    "createdAt": payload.get("updatedAt")
                    or datetime.fromtimestamp(summary_path.stat().st_mtime, UTC).isoformat(),
                    "engineVersion": engine_version,
                    "pipelineVersion": "suite",
                    "datasetCaseId": None,
                    "runs": int(summary.get("cases", 0)),
                    "successCount": int(summary.get("successfulCases", 0)),
                    "failureCount": int(summary.get("failedCases", 0)),
                    "p50Ms": float(summary.get("caseP50Ms", 0)),
                    "p95Ms": float(summary.get("caseP95Ms", 0)),
                    "peakRssBytes": int(summary.get("peakRssBytes", 0)),
                    "gateStatus": (
                        "failed" if int(summary.get("failedCases", 0)) else "not_evaluated"
                    ),
                    "failureCodes": summary.get("failureCodes", {}),
                    "stageP95Ms": {},
                    "difficultyTags": (manifest.get("configuration") or {}).get("tags", []),
                    "inputMaxSide": (manifest.get("configuration") or {}).get("processMaxSide"),
                    "sampleUrl": _sample_url(sample_payload),
                    "provider": str(provenance.get("provider", "unknown")),
                    "device": str(provenance.get("device", "unknown")),
                    "modelIds": [
                        str(item.get("id"))
                        for item in provenance.get("models", [])
                        if isinstance(item, dict) and item.get("id")
                    ],
                }
            )
    reports.sort(key=lambda item: str(item["createdAt"]), reverse=True)
    return api_success({"items": reports[:100]})


@router.get("/resources")
def resource_status(session: SessionDep) -> dict[str, Any]:
    active = session.scalars(
        select(SwapTask).where(SwapTask.status.in_([TaskStatus.QUEUED, TaskStatus.PROCESSING]))
    ).all()
    memory = psutil.virtual_memory()
    disk = shutil.disk_usage(settings.resolved_storage_root)
    return api_success(
        {
            "cpuPercent": psutil.cpu_percent(interval=0.05),
            "memoryPercent": memory.percent,
            "memoryUsedBytes": memory.used,
            "diskPercent": round(disk.used / disk.total * 100, 1),
            "diskFreeBytes": disk.free,
            "queueDepth": len(active),
            "processing": sum(task.status == TaskStatus.PROCESSING for task in active),
            "concurrencyLimit": 1,
            "gpu": {
                "available": False,
                "device": settings.gpu_device,
                "message": "GPU provider not configured",
            },
        }
    )


@router.get("/queue")
def queue_status(session: SessionDep) -> dict[str, Any]:
    tasks = session.scalars(
        select(SwapTask)
        .where(SwapTask.status.in_([TaskStatus.QUEUED, TaskStatus.PROCESSING]))
        .order_by(SwapTask.created_at)
    ).all()
    return api_success(
        {
            "items": [
                {
                    "id": task.id,
                    "status": task.status.value,
                    "stage": task.stage,
                    "progress": task.progress,
                    "priority": int(task.settings_snapshot.get("priority", 0)),
                    "createdAt": task.created_at.isoformat(),
                }
                for task in tasks
            ],
            "limit": settings.max_queue_size,
        }
    )


@router.patch("/queue/{task_id}/priority")
def update_priority(task_id: str, payload: PriorityRequest, session: SessionDep) -> dict[str, Any]:
    task = session.get(SwapTask, task_id)
    if task is None or task.status != TaskStatus.QUEUED:
        raise HTTPException(status_code=409, detail="Only queued tasks can change priority")
    task.settings_snapshot = {
        **task.settings_snapshot,
        "priority": max(-10, min(10, payload.priority)),
    }
    session.commit()
    return api_success({"id": task.id, "priority": task.settings_snapshot["priority"]})


@router.get("/preferences")
def get_preferences(session: SessionDep) -> dict[str, Any]:
    value = session.get(WorkspacePreferences, "local-owner")
    return api_success(
        {
            "theme": value.theme,
            "language": value.language,
            "watermarkEnabled": value.watermark_enabled,
        }
    )


@router.put("/preferences")
def update_preferences(payload: PreferencesRequest, session: SessionDep) -> dict[str, Any]:
    value = session.get(WorkspacePreferences, "local-owner")
    value.theme = payload.theme
    value.language = payload.language
    value.watermark_enabled = payload.watermark_enabled
    session.commit()
    return get_preferences(session)


@router.post("/maintenance/cleanup")
def cleanup_files(session: SessionDep) -> dict[str, Any]:
    removed = 0
    temp_root = settings.resolved_storage_root / "temp"
    for path in temp_root.glob("**/*"):
        if path.is_file():
            path.unlink()
            removed += 1
    cutoff = utc_now() - timedelta(days=7)
    failed = session.scalars(
        select(SwapTask).where(
            SwapTask.status.in_([TaskStatus.FAILED, TaskStatus.CANCELLED]),
            SwapTask.finished_at < cutoff,
        )
    ).all()
    return api_success({"filesRemoved": removed, "expiredTaskCount": len(failed)})


@router.get("/data/export")
def export_workspace(session: SessionDep) -> Response:
    payload = {
        "exportedAt": utc_now().isoformat(),
        "assets": [
            {
                "id": item.id,
                "name": item.original_name,
                "storageKey": item.storage_key,
                "createdAt": item.created_at.isoformat(),
            }
            for item in session.scalars(select(Asset)).all()
        ],
        "creations": [
            {"id": item.id, "name": item.name, "createdAt": item.created_at.isoformat()}
            for item in session.scalars(select(Creation)).all()
        ],
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("workspace.json", json.dumps(payload, ensure_ascii=False, indent=2))
    return Response(
        output.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="face-studio-export.zip"'},
    )
