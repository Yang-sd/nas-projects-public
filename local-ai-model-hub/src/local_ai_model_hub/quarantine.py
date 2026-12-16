from __future__ import annotations

import hashlib
import shutil
from pathlib import Path


class QuarantineError(ValueError):
    pass


def verify_sha256(path: Path, expected: str) -> bool:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return digest == expected


def quarantine_file(path: Path, quarantine_root: Path, *, reason: str) -> Path:
    source = path.expanduser().resolve()
    root = quarantine_root.expanduser().resolve()
    if not source.is_file():
        raise QuarantineError("weight_file_missing")
    root.mkdir(parents=True, exist_ok=True)
    target = (root / source.name).resolve()
    if root not in target.parents:
        raise QuarantineError("quarantine_path_unsafe")
    if target.exists():
        target = root / f"{source.name}.{hashlib.sha256(str(source).encode()).hexdigest()[:8]}"
    shutil.move(str(source), str(target))
    (target.with_suffix(target.suffix + ".reason")).write_text(reason.strip() or "unspecified", encoding="utf-8")
    return target


def secure_cleanup(path: Path, allowed_root: Path) -> None:
    target = path.expanduser().resolve()
    root = allowed_root.expanduser().resolve()
    if target == root or root not in target.parents:
        raise QuarantineError("cleanup_path_unsafe")
    if target.is_dir():
        shutil.rmtree(target)
    elif target.exists():
        target.unlink()
