#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from backend.app.config import get_settings
from backend.app.database import SessionLocal
from backend.app.models import (
    Asset,
    Creation,
    CreationState,
    FaceProfile,
    FaceProfileState,
    SwapTask,
    TaskArtifact,
    TaskStageTrace,
    ToolRun,
)

MEDIA_SUFFIXES = frozenset({".avi", ".gif", ".jpeg", ".jpg", ".mov", ".mp4", ".png", ".webp"})
WORKSPACE_TEST_ASSET_IDS = frozenset(
    {
        "6ca8c437-c0f9-4332-b649-4f4d57406142",
        "7366bf30-3f4d-46af-ad58-047beca099a9",
    }
)
WORKSPACE_TEST_ASSET_NAMES = frozenset(
    {
        "Obama_Public_Domain_Wikimedia.jpg",
        "Biden_Public_Domain_Wikimedia.jpg",
    }
)
WORKSPACE_TEST_FACE_NAMES = frozenset({"Joe Biden · Public Domain"})


@dataclass(frozen=True)
class CleanupPlan:
    benchmark_files: tuple[Path, ...]
    storage_files: tuple[Path, ...]
    workspace_assets: tuple[tuple[str, str], ...]
    asset_ids: tuple[str, ...]
    face_profile_ids: tuple[str, ...]
    task_ids: tuple[str, ...]
    creation_ids: tuple[str, ...]
    tool_run_ids: tuple[str, ...]
    protected_asset_ids: tuple[str, ...]

    @property
    def files(self) -> tuple[Path, ...]:
        return tuple(sorted(set(self.benchmark_files + self.storage_files)))


def resolve_inside(root: Path, path: Path) -> Path:
    resolved_root = root.expanduser().resolve()
    if path.is_symlink():
        raise ValueError(f"symlink_not_allowed:{path}")
    resolved_path = path.expanduser().resolve()
    try:
        resolved_path.relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError(f"path_outside_storage:{path}") from exc
    return resolved_path


def resolve_storage_key(storage_root: Path, storage_key: str) -> Path:
    relative_path = Path(storage_key)
    if relative_path.is_absolute():
        raise ValueError(f"absolute_storage_key:{storage_key}")
    return resolve_inside(storage_root, storage_root / relative_path)


def _benchmark_media(storage_root: Path) -> tuple[Path, ...]:
    benchmark_root = resolve_inside(storage_root, storage_root / "benchmarks")
    if not benchmark_root.exists():
        return ()
    files = [
        resolve_inside(storage_root, path)
        for path in benchmark_root.rglob("*")
        if path.is_file() and path.suffix.lower() in MEDIA_SUFFIXES
    ]
    return tuple(sorted(files))


def _workspace_graph(session: Session) -> dict[str, set[str]]:
    marked_assets = session.scalars(
        select(Asset).where(
            or_(
                Asset.id.in_(WORKSPACE_TEST_ASSET_IDS),
                Asset.original_name.in_(WORKSPACE_TEST_ASSET_NAMES),
            )
        )
    ).all()
    marked_faces = session.scalars(
        select(FaceProfile).where(FaceProfile.name.in_(WORKSPACE_TEST_FACE_NAMES))
    ).all()

    asset_ids = {asset.id for asset in marked_assets}
    face_profile_ids = {face.id for face in marked_faces}
    asset_ids.update(face.source_asset_id for face in marked_faces)
    task_ids: set[str] = set()
    creation_ids: set[str] = set()
    tool_run_ids: set[str] = set()

    while True:
        before = (
            len(asset_ids),
            len(face_profile_ids),
            len(task_ids),
            len(creation_ids),
            len(tool_run_ids),
        )

        if asset_ids:
            faces = session.scalars(
                select(FaceProfile).where(FaceProfile.source_asset_id.in_(asset_ids))
            ).all()
            face_profile_ids.update(face.id for face in faces)
            asset_ids.update(face.source_asset_id for face in faces)

        task_conditions = []
        if asset_ids:
            task_conditions.append(SwapTask.source_asset_id.in_(asset_ids))
        if face_profile_ids:
            task_conditions.append(SwapTask.face_profile_id.in_(face_profile_ids))
        if task_conditions:
            tasks = session.scalars(select(SwapTask).where(or_(*task_conditions))).all()
            task_ids.update(task.id for task in tasks)

        if task_ids:
            artifacts = session.scalars(
                select(TaskArtifact).where(TaskArtifact.task_id.in_(task_ids))
            ).all()
            asset_ids.update(
                artifact.result_asset_id
                for artifact in artifacts
                if artifact.result_asset_id is not None
            )

        if task_ids:
            creations = session.scalars(
                select(Creation).where(Creation.task_id.in_(task_ids))
            ).all()
            creation_ids.update(creation.id for creation in creations)
            asset_ids.update(creation.result_asset_id for creation in creations)

        if asset_ids:
            tool_runs = session.scalars(
                select(ToolRun).where(ToolRun.source_asset_id.in_(asset_ids))
            ).all()
            tool_run_ids.update(tool_run.id for tool_run in tool_runs)
            asset_ids.update(tool_run.result_asset_id for tool_run in tool_runs)

        after = (
            len(asset_ids),
            len(face_profile_ids),
            len(task_ids),
            len(creation_ids),
            len(tool_run_ids),
        )
        if after == before:
            break

    protected_asset_ids: set[str] = set()
    if asset_ids:
        non_target_task = select(SwapTask).where(SwapTask.source_asset_id.in_(asset_ids))
        if task_ids:
            non_target_task = non_target_task.where(SwapTask.id.not_in(task_ids))
        protected_asset_ids.update(
            task.source_asset_id for task in session.scalars(non_target_task).all()
        )

        non_target_face = select(FaceProfile).where(FaceProfile.source_asset_id.in_(asset_ids))
        if face_profile_ids:
            non_target_face = non_target_face.where(FaceProfile.id.not_in(face_profile_ids))
        protected_asset_ids.update(
            face.source_asset_id for face in session.scalars(non_target_face).all()
        )

        non_target_artifact = select(TaskArtifact).where(
            TaskArtifact.result_asset_id.in_(asset_ids)
        )
        if task_ids:
            non_target_artifact = non_target_artifact.where(TaskArtifact.task_id.not_in(task_ids))
        protected_asset_ids.update(
            artifact.result_asset_id
            for artifact in session.scalars(non_target_artifact).all()
            if artifact.result_asset_id is not None
        )

        non_target_creation = select(Creation).where(
            or_(
                Creation.source_asset_id.in_(asset_ids),
                Creation.result_asset_id.in_(asset_ids),
            )
        )
        if creation_ids:
            non_target_creation = non_target_creation.where(Creation.id.not_in(creation_ids))
        for creation in session.scalars(non_target_creation).all():
            if creation.source_asset_id in asset_ids:
                protected_asset_ids.add(creation.source_asset_id)
            if creation.result_asset_id in asset_ids:
                protected_asset_ids.add(creation.result_asset_id)

        non_target_tool = select(ToolRun).where(
            or_(ToolRun.source_asset_id.in_(asset_ids), ToolRun.result_asset_id.in_(asset_ids))
        )
        if tool_run_ids:
            non_target_tool = non_target_tool.where(ToolRun.id.not_in(tool_run_ids))
        for tool_run in session.scalars(non_target_tool).all():
            if tool_run.source_asset_id in asset_ids:
                protected_asset_ids.add(tool_run.source_asset_id)
            if tool_run.result_asset_id in asset_ids:
                protected_asset_ids.add(tool_run.result_asset_id)

    asset_ids.difference_update(protected_asset_ids)

    return {
        "asset_ids": asset_ids,
        "face_profile_ids": face_profile_ids,
        "task_ids": task_ids,
        "creation_ids": creation_ids,
        "tool_run_ids": tool_run_ids,
        "protected_asset_ids": protected_asset_ids,
    }


def build_cleanup_plan(session: Session, storage_root: Path) -> CleanupPlan:
    resolved_root = storage_root.expanduser().resolve()
    graph = _workspace_graph(session)
    asset_ids = graph["asset_ids"]
    face_profile_ids = graph["face_profile_ids"]
    assets = (
        session.scalars(select(Asset).where(Asset.id.in_(asset_ids))).all()
        if asset_ids
        else []
    )
    faces = (
        session.scalars(select(FaceProfile).where(FaceProfile.id.in_(face_profile_ids))).all()
        if face_profile_ids
        else []
    )
    protected_assets = (
        session.scalars(
            select(Asset).where(Asset.id.in_(graph["protected_asset_ids"]))
        ).all()
        if graph["protected_asset_ids"]
        else []
    )

    storage_files: set[Path] = set()
    protected_files: set[Path] = set()
    for asset in protected_assets:
        protected_files.add(resolve_storage_key(resolved_root, asset.storage_key))
        if asset.thumbnail_key:
            protected_files.add(resolve_storage_key(resolved_root, asset.thumbnail_key))
    for asset in assets:
        storage_files.add(resolve_storage_key(resolved_root, asset.storage_key))
        if asset.thumbnail_key:
            storage_files.add(resolve_storage_key(resolved_root, asset.thumbnail_key))
    for face in faces:
        if face.preview_key:
            preview_path = resolve_storage_key(resolved_root, face.preview_key)
            if preview_path not in protected_files:
                storage_files.add(preview_path)

    return CleanupPlan(
        benchmark_files=_benchmark_media(resolved_root),
        storage_files=tuple(sorted(storage_files)),
        workspace_assets=tuple(sorted((asset.id, asset.original_name) for asset in assets)),
        asset_ids=tuple(sorted(asset_ids)),
        face_profile_ids=tuple(sorted(face_profile_ids)),
        task_ids=tuple(sorted(graph["task_ids"])),
        creation_ids=tuple(sorted(graph["creation_ids"])),
        tool_run_ids=tuple(sorted(graph["tool_run_ids"])),
        protected_asset_ids=tuple(sorted(graph["protected_asset_ids"])),
    )


def summarize_plan(plan: CleanupPlan) -> dict[str, Any]:
    existing_files = [path for path in plan.files if path.is_file()]
    benchmark_extensions = Counter(path.suffix.lower() for path in plan.benchmark_files)
    return {
        "files": {
            "total": len(existing_files),
            "bytes": sum(path.stat().st_size for path in existing_files),
            "benchmarkMedia": len(plan.benchmark_files),
            "workspaceMedia": len(plan.storage_files),
            "benchmarkExtensions": dict(sorted(benchmark_extensions.items())),
        },
        "records": {
            "assets": len(plan.asset_ids),
            "faces": len(plan.face_profile_ids),
            "tasks": len(plan.task_ids),
            "creations": len(plan.creation_ids),
            "toolRuns": len(plan.tool_run_ids),
            "protectedAssets": len(plan.protected_asset_ids),
        },
        "workspaceAssets": [
            {"id": asset_id, "name": name} for asset_id, name in plan.workspace_assets
        ],
    }


def _delete_rows(session: Session, model: type[Any], column: Any, values: tuple[str, ...]) -> None:
    if values:
        session.execute(delete(model).where(column.in_(values)))


def _prune_empty_benchmark_directories(storage_root: Path) -> None:
    benchmark_root = resolve_inside(storage_root, storage_root / "benchmarks")
    if not benchmark_root.exists():
        return
    directories = sorted(
        (path for path in benchmark_root.rglob("*") if path.is_dir()),
        key=lambda path: len(path.parts),
        reverse=True,
    )
    for directory in directories:
        if not any(directory.iterdir()):
            directory.rmdir()


def execute_cleanup_plan(
    session: Session,
    storage_root: Path,
    plan: CleanupPlan,
) -> dict[str, Any]:
    try:
        _delete_rows(session, CreationState, CreationState.creation_id, plan.creation_ids)
        _delete_rows(session, Creation, Creation.id, plan.creation_ids)
        _delete_rows(session, TaskStageTrace, TaskStageTrace.task_id, plan.task_ids)
        _delete_rows(session, TaskArtifact, TaskArtifact.task_id, plan.task_ids)
        _delete_rows(session, SwapTask, SwapTask.id, plan.task_ids)
        _delete_rows(session, ToolRun, ToolRun.id, plan.tool_run_ids)
        _delete_rows(
            session,
            FaceProfileState,
            FaceProfileState.face_profile_id,
            plan.face_profile_ids,
        )
        _delete_rows(session, FaceProfile, FaceProfile.id, plan.face_profile_ids)
        _delete_rows(session, Asset, Asset.id, plan.asset_ids)
        session.commit()
    except Exception:
        session.rollback()
        raise

    removed_files = 0
    removed_bytes = 0
    missing_files = 0
    failures: list[str] = []
    for path in plan.files:
        if not path.exists():
            missing_files += 1
            continue
        try:
            size = path.stat().st_size
            path.unlink()
            removed_files += 1
            removed_bytes += size
        except OSError as exc:
            failures.append(f"{path}:{exc}")

    _prune_empty_benchmark_directories(storage_root.expanduser().resolve())
    if failures:
        raise RuntimeError("media_cleanup_failed:" + " | ".join(failures))
    return {
        "removedFiles": removed_files,
        "removedBytes": removed_bytes,
        "missingFiles": missing_files,
        "removedRecords": summarize_plan(plan)["records"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Remove validated benchmark media and known public test workspace records"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Preview only (default)")
    mode.add_argument("--confirm", action="store_true", help="Delete the planned records and files")
    args = parser.parse_args()

    settings = get_settings()
    with SessionLocal() as session:
        plan = build_cleanup_plan(session, settings.resolved_storage_root)
        preview = {
            "mode": "confirm" if args.confirm else "dry-run",
            **summarize_plan(plan),
        }
        print(json.dumps(preview, ensure_ascii=False, indent=2))
        if not args.confirm:
            return
        result = execute_cleanup_plan(session, settings.resolved_storage_root, plan)
        print(json.dumps({"completed": True, **result}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
