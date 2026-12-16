"""Hash-verified, bounded storage migration between hot and cold roots."""

from __future__ import annotations

import hashlib
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .storage_paths import StoragePathError, validate_relative_key


class MigrationError(RuntimeError):
    pass


class MigrationState:
    HOT = "hot"
    COPYING_TO_COLD = "copying_to_cold"
    COLD = "cold"
    RESTORING_TO_HOT = "restoring_to_hot"
    FAILED = "failed"


@dataclass(frozen=True)
class MigrationRecord:
    key: str
    state: str
    attempts: int
    byte_length: int
    sha256: str
    error: str | None = None


def _digest(path: Path) -> tuple[int, str]:
    size = 0
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def _inside(root: Path, key: str) -> Path:
    try:
        relative = Path(validate_relative_key(key))
        resolved_root = root.resolve()
        resolved = (resolved_root / relative).resolve()
        resolved.relative_to(resolved_root)
    except (StoragePathError, OSError, ValueError) as error:
        raise MigrationError("storage_key_unsafe") from error
    return resolved


class StorageMigrator:
    """Move one object between roots without exposing filesystem paths."""

    def __init__(
        self,
        *,
        max_attempts: int = 3,
        backoff_seconds: float = 0.0,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        if not 1 <= max_attempts <= 5:
            raise ValueError("max_attempts_invalid")
        if backoff_seconds < 0:
            raise ValueError("backoff_seconds_invalid")
        self.max_attempts = max_attempts
        self.backoff_seconds = backoff_seconds
        self.sleeper = sleeper

    def migrate(
        self,
        key: str,
        *,
        source_root: str | Path,
        target_root: str | Path,
        expected_sha256: str,
        to_cold: bool,
        remove_source: bool = True,
    ) -> MigrationRecord:
        """Copy, verify and atomically promote one object.

        A destination with a different digest is never overwritten. On success,
        source deletion is performed only after destination verification.
        """

        key = validate_relative_key(key)
        if len(expected_sha256) != 64 or any(char not in "0123456789abcdef" for char in expected_sha256):
            raise MigrationError("sha256_invalid")
        source = _inside(Path(source_root), key)
        target = _inside(Path(target_root), key)
        state = MigrationState.COPYING_TO_COLD if to_cold else MigrationState.RESTORING_TO_HOT
        attempts = 0
        last_error: str | None = None

        while attempts < self.max_attempts:
            attempts += 1
            try:
                if not source.is_file():
                    raise MigrationError("source_missing")
                source_size, source_hash = _digest(source)
                if source_hash != expected_sha256:
                    raise MigrationError("source_hash_mismatch")
                if target.exists():
                    target_size, target_hash = _digest(target) if target.is_file() else (0, "")
                    if (target_size, target_hash) != (source_size, source_hash):
                        raise MigrationError("destination_conflict")
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    temporary = target.with_name(target.name + ".copying")
                    temporary.unlink(missing_ok=True)
                    with source.open("rb") as source_handle, temporary.open("wb") as target_handle:
                        shutil.copyfileobj(source_handle, target_handle, length=1024 * 1024)
                        target_handle.flush()
                        os.fsync(target_handle.fileno())
                    copied_size, copied_hash = _digest(temporary)
                    if (copied_size, copied_hash) != (source_size, source_hash):
                        temporary.unlink(missing_ok=True)
                        raise MigrationError("destination_hash_mismatch")
                    os.replace(temporary, target)
                if remove_source and source != target:
                    source.unlink()
                return MigrationRecord(key, MigrationState.COLD if to_cold else MigrationState.HOT, attempts, source_size, source_hash)
            except (OSError, MigrationError) as error:
                last_error = str(error)
                if attempts < self.max_attempts:
                    self.sleeper(self.backoff_seconds * (2 ** (attempts - 1)))

        return MigrationRecord(key, MigrationState.FAILED, attempts, 0, expected_sha256, last_error)
