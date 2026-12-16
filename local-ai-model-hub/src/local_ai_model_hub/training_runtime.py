"""Cooperative training run lifecycle, checkpoints and cleanup."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path

from .storage_paths import StoragePathError, validate_relative_key


class TrainingRunError(RuntimeError):
    pass


@dataclass(frozen=True)
class Checkpoint:
    step: int
    storage_key: str
    byte_length: int
    sha256: str


@dataclass
class TrainingRun:
    run_id: str
    total_steps: int
    status: str = "queued"
    completed_steps: int = 0
    checkpoints: list[Checkpoint] = field(default_factory=list)
    metrics: list[dict[str, float | int]] = field(default_factory=list)
    logs: list[dict[str, str | int]] = field(default_factory=list)
    cancel_requested: bool = False


class TrainingRunManager:
    def __init__(self) -> None:
        self.runs: dict[str, TrainingRun] = {}

    def create(self, run_id: str, total_steps: int) -> TrainingRun:
        if not run_id.strip() or total_steps <= 0 or run_id in self.runs:
            raise TrainingRunError("training_run_invalid")
        run = TrainingRun(run_id, total_steps)
        self.runs[run_id] = run
        return run

    def start(self, run_id: str) -> TrainingRun:
        run = self._get(run_id)
        if run.status != "queued":
            raise TrainingRunError("training_run_not_queued")
        run.status = "running"
        run.logs.append({"event": "started", "step": 0})
        return run

    def request_cancel(self, run_id: str) -> TrainingRun:
        run = self._get(run_id)
        if run.status in {"completed", "failed", "cancelled"}:
            raise TrainingRunError("training_run_terminal")
        run.cancel_requested = True
        run.logs.append({"event": "cancel_requested", "step": run.completed_steps})
        return run

    def record_step(self, run_id: str, step: int, metric: dict[str, float] | None = None) -> TrainingRun:
        run = self._get(run_id)
        if run.status != "running":
            raise TrainingRunError("training_run_not_running")
        if run.cancel_requested:
            run.status = "cancelled"
            run.logs.append({"event": "cancelled", "step": run.completed_steps})
            return run
        if not 1 <= step <= run.total_steps or step < run.completed_steps:
            raise TrainingRunError("training_step_invalid")
        run.completed_steps = step
        if metric:
            run.metrics.append({"step": step, **metric})
        return run

    def save_checkpoint(self, run_id: str, step: int, storage_key: str, data: bytes, root: str | Path) -> Checkpoint:
        run = self._get(run_id)
        if run.status != "running" or step != run.completed_steps:
            raise TrainingRunError("checkpoint_step_invalid")
        try:
            key = validate_relative_key(storage_key)
            base = Path(root).resolve()
            target = (base / key).resolve()
            target.relative_to(base)
        except (StoragePathError, OSError, ValueError) as error:
            raise TrainingRunError("checkpoint_key_unsafe") from error
        if not isinstance(data, bytes) or not data:
            raise TrainingRunError("checkpoint_empty")
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name + ".checkpoint")
        temporary.write_bytes(data)
        with temporary.open("rb") as handle:
            os.fsync(handle.fileno())
        digest = hashlib.sha256(data).hexdigest()
        checkpoint = Checkpoint(step, key, len(data), digest)
        os.replace(temporary, target)
        run.checkpoints.append(checkpoint)
        run.logs.append({"event": "checkpoint_saved", "step": step})
        return checkpoint

    def finish(self, run_id: str) -> TrainingRun:
        run = self._get(run_id)
        if run.status != "running" or run.completed_steps != run.total_steps:
            raise TrainingRunError("training_run_incomplete")
        run.status = "completed"
        run.logs.append({"event": "completed", "step": run.completed_steps})
        return run

    def fail(self, run_id: str, reason: str, root: str | Path | None = None) -> TrainingRun:
        run = self._get(run_id)
        if run.status in {"completed", "cancelled"}:
            raise TrainingRunError("training_run_terminal")
        run.status = "failed"
        run.logs.append({"event": "failed", "reason": reason[:160], "step": run.completed_steps})
        if root is not None:
            base = Path(root).resolve()
            for checkpoint in run.checkpoints:
                try:
                    path = (base / checkpoint.storage_key).resolve()
                    path.relative_to(base)
                    path.unlink(missing_ok=True)
                except (OSError, ValueError):
                    continue
            run.checkpoints.clear()
        return run

    def _get(self, run_id: str) -> TrainingRun:
        try:
            return self.runs[run_id]
        except KeyError as error:
            raise TrainingRunError("training_run_not_found") from error
