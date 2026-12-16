"""Hash-verified backup and restore drills for Artifact bytes."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .consistency import ArtifactStorageRecord
from .storage_paths import StoragePathError, validate_relative_key


class BackupError(RuntimeError):
    pass


@dataclass(frozen=True)
class BackupEntry:
    artifact_id: str
    storage_key: str
    sha256: str
    byte_length: int


@dataclass(frozen=True)
class BackupManifest:
    entries: tuple[BackupEntry, ...]
    encrypted: bool = False

    def as_record(self) -> dict[str, object]:
        return {
            "encrypted": self.encrypted,
            "entries": [
                {"artifactId": item.artifact_id, "storageKey": item.storage_key, "sha256": item.sha256, "byteLength": item.byte_length}
                for item in self.entries
            ],
        }


def _digest(path: Path) -> tuple[int, str]:
    size = 0
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def _safe(root: Path, key: str) -> Path:
    try:
        relative = Path(validate_relative_key(key))
        resolved_root = root.resolve()
        path = (resolved_root / relative).resolve()
        path.relative_to(resolved_root)
        return path
    except (StoragePathError, OSError, ValueError) as error:
        raise BackupError("storage_key_unsafe") from error


class BackupManager:
    def __init__(self, *, free_bytes: Callable[[Path], int] | None = None) -> None:
        self.free_bytes = free_bytes or (lambda path: shutil.disk_usage(path).free)

    def backup(self, records: list[ArtifactStorageRecord], source_root: str | Path, backup_root: str | Path) -> BackupManifest:
        source_base, backup_base = Path(source_root).resolve(), Path(backup_root).resolve()
        if not source_base.is_dir():
            raise BackupError("backup_source_unavailable")
        entries: list[BackupEntry] = []
        total = 0
        for record in records:
            path = _safe(source_base, record.storage_key)
            if not path.is_file():
                raise BackupError("backup_source_missing")
            size, digest = _digest(path)
            if size != record.byte_length or digest != record.sha256:
                raise BackupError("backup_source_hash_mismatch")
            entries.append(BackupEntry(record.artifact_id, validate_relative_key(record.storage_key), digest, size))
            total += size
        if self.free_bytes(backup_base.parent) < total:
            raise BackupError("backup_disk_insufficient")
        for entry in entries:
            source = _safe(source_base, entry.storage_key)
            target = _safe(backup_base, entry.storage_key)
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                if not target.is_file() or _digest(target) != (entry.byte_length, entry.sha256):
                    raise BackupError("backup_destination_conflict")
                continue
            temporary = target.with_name(target.name + ".backup")
            with source.open("rb") as source_handle, temporary.open("wb") as target_handle:
                shutil.copyfileobj(source_handle, target_handle, length=1024 * 1024)
                target_handle.flush()
                os.fsync(target_handle.fileno())
            if _digest(temporary) != (entry.byte_length, entry.sha256):
                temporary.unlink(missing_ok=True)
                raise BackupError("backup_hash_mismatch")
            os.replace(temporary, target)
        return BackupManifest(tuple(entries))

    def restore(self, manifest: BackupManifest, backup_root: str | Path, restore_root: str | Path) -> tuple[str, ...]:
        backup_base, restore_base = Path(backup_root).resolve(), Path(restore_root).resolve()
        if not backup_base.is_dir():
            raise BackupError("backup_source_unavailable")
        total = sum(item.byte_length for item in manifest.entries)
        if self.free_bytes(restore_base.parent) < total:
            raise BackupError("restore_disk_insufficient")
        restored: list[str] = []
        for entry in manifest.entries:
            source = _safe(backup_base, entry.storage_key)
            if not source.is_file():
                raise BackupError("backup_file_missing")
            if _digest(source) != (entry.byte_length, entry.sha256):
                raise BackupError("backup_file_corrupt")
            target = _safe(restore_base, entry.storage_key)
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name + ".restore")
            with source.open("rb") as source_handle, temporary.open("wb") as target_handle:
                shutil.copyfileobj(source_handle, target_handle, length=1024 * 1024)
                target_handle.flush()
                os.fsync(target_handle.fileno())
            if _digest(temporary) != (entry.byte_length, entry.sha256):
                temporary.unlink(missing_ok=True)
                raise BackupError("restore_hash_mismatch")
            os.replace(temporary, target)
            restored.append(entry.storage_key)
        return tuple(restored)

    @staticmethod
    def manifest_json(manifest: BackupManifest) -> str:
        return json.dumps(manifest.as_record(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
