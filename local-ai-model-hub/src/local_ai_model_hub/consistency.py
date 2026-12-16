"""Database/file consistency scanning and non-destructive orphan repair."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

from .storage_paths import StoragePathError, validate_relative_key


class ConsistencyError(ValueError):
    pass


@dataclass(frozen=True)
class ArtifactStorageRecord:
    artifact_id: str
    storage_key: str
    sha256: str
    byte_length: int
    state: str = "result"


@dataclass(frozen=True)
class ConsistencyIssue:
    code: str
    storage_key: str
    artifact_id: str | None = None


@dataclass(frozen=True)
class ConsistencyReport:
    checked: int
    healthy: int
    issues: tuple[ConsistencyIssue, ...]
    orphan_keys: tuple[str, ...]

    def as_record(self) -> dict[str, object]:
        return {
            "checked": self.checked,
            "healthy": self.healthy,
            "issueCount": len(self.issues),
            "issues": [
                {"code": issue.code, "storageKey": issue.storage_key, "artifactId": issue.artifact_id}
                for issue in self.issues
            ],
            "orphanKeys": list(self.orphan_keys),
        }


def _digest(path: Path) -> tuple[int, str]:
    size = 0
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


class ConsistencyScanner:
    def scan(self, records: list[ArtifactStorageRecord], root: str | Path) -> ConsistencyReport:
        root_path = Path(root).resolve()
        if not root_path.exists() or not root_path.is_dir():
            raise ConsistencyError("storage_root_missing")
        issues: list[ConsistencyIssue] = []
        expected: set[str] = set()
        healthy = 0
        for record in records:
            try:
                key = validate_relative_key(record.storage_key)
            except StoragePathError as error:
                issues.append(ConsistencyIssue("storage_key_unsafe", record.storage_key, record.artifact_id))
                continue
            expected.add(key)
            path = (root_path / key).resolve()
            try:
                path.relative_to(root_path)
            except ValueError:
                issues.append(ConsistencyIssue("storage_key_unsafe", key, record.artifact_id))
                continue
            if not path.is_file():
                issues.append(ConsistencyIssue("missing_file", key, record.artifact_id))
                continue
            try:
                size, digest = _digest(path)
            except OSError:
                issues.append(ConsistencyIssue("file_unreadable", key, record.artifact_id))
                continue
            if size != record.byte_length:
                issues.append(ConsistencyIssue("size_mismatch", key, record.artifact_id))
            elif digest != record.sha256:
                issues.append(ConsistencyIssue("hash_mismatch", key, record.artifact_id))
            else:
                healthy += 1

        actual: set[str] = set()
        for path in root_path.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(root_path).as_posix()
            if relative.endswith(".copying"):
                issues.append(ConsistencyIssue("incomplete_copy", relative))
            elif relative not in expected:
                actual.add(relative)
        orphan_keys = tuple(sorted(actual))
        issues.extend(ConsistencyIssue("orphan_file", key) for key in orphan_keys)
        return ConsistencyReport(len(records), healthy, tuple(issues), orphan_keys)

    def repair_orphans(self, report: ConsistencyReport, root: str | Path, quarantine_root: str | Path) -> tuple[str, ...]:
        source_root = Path(root).resolve()
        target_root = Path(quarantine_root).resolve()
        repaired: list[str] = []
        for key in report.orphan_keys:
            try:
                relative = Path(validate_relative_key(key))
                source = (source_root / relative).resolve()
                source.relative_to(source_root)
            except (StoragePathError, OSError, ValueError) as error:
                raise ConsistencyError("orphan_key_unsafe") from error
            if not source.is_file():
                continue
            target = (target_root / "orphan" / relative).resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            target_root.mkdir(parents=True, exist_ok=True)
            os.replace(source, target)
            repaired.append(key)
        return tuple(repaired)
