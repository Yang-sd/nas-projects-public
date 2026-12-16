from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .domain import Job, Model


class HubRepository:
    VERSION = 1

    def __init__(self, path: Path):
        self.path = path.expanduser().resolve()

    def load(self) -> tuple[list[Model], list[Job]]:
        if not self.path.exists():
            return [], []
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        if payload.get("version") != self.VERSION:
            raise ValueError("hub repository schema is invalid")
        models = [
            Model.from_record(item)
            for item in payload.get("models", [])
            if isinstance(item, dict)
        ]
        jobs = [
            Job.from_record(item)
            for item in payload.get("jobs", [])
            if isinstance(item, dict)
        ]
        return models, jobs

    def save(self, models: list[Model], jobs: list[Job]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": self.VERSION,
            "models": [model.as_record() for model in models],
            "jobs": [job.as_record() for job in jobs],
        }
        descriptor, temporary_value = tempfile.mkstemp(
            prefix=self.path.name + ".", suffix=".tmp", dir=self.path.parent
        )
        temporary = Path(temporary_value)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            temporary.chmod(0o600)
            if self.path.exists():
                backup = self.path.with_suffix(self.path.suffix + ".bak")
                backup.write_bytes(self.path.read_bytes())
                backup.chmod(0o600)
            os.replace(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)
