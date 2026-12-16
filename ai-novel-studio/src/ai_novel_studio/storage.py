from __future__ import annotations

import json
import os
import tempfile
from copy import deepcopy
from pathlib import Path

from .domain import NovelProject


class ProjectRepository:
    VERSION = 1

    def __init__(self, path: Path):
        self.path = path.expanduser().resolve()

    def load(self) -> list[NovelProject]:
        if not self.path.exists():
            return []
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        version = payload.get("version", 0)
        if version not in {0, self.VERSION} or not isinstance(payload.get("projects"), list):
            raise ValueError("novel repository schema is invalid")
        return [
            NovelProject.from_record(self._migrate_project(item, version))
            for item in payload["projects"]
            if isinstance(item, dict)
        ]

    @staticmethod
    def _migrate_project(value: dict[str, object], version: int) -> dict[str, object]:
        if version == 1:
            return value
        project = deepcopy(value)
        project.setdefault("version", 1)
        project.setdefault("language", "zh-CN")
        project.setdefault("storyBible", {})
        for chapter in project.get("chapters", []) if isinstance(project.get("chapters"), list) else []:
            if not isinstance(chapter, dict):
                continue
            if not isinstance(chapter.get("revisions"), list):
                chapter["revisions"] = [{
                    "number": 1,
                    "content": str(chapter.get("content", "")),
                    "source": "legacy-import",
                    "model": None,
                    "promptVersion": None,
                    "createdAt": chapter.get("updatedAt"),
                }]
            chapter.setdefault("status", "draft")
            chapter.setdefault("lockedRevision", None)
        return project

    def save(self, projects: list[NovelProject]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": self.VERSION,
            "projects": [project.storage_record() for project in projects],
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
