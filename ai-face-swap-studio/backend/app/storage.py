import shutil
from pathlib import Path
from typing import Any

from backend.app.config import get_settings

RUNTIME_DIRECTORIES = (
    "uploads/source",
    "uploads/faces",
    "creations",
    "thumbnails",
    "temp",
    "logs",
    "models",
    "benchmarks",
)


def ensure_storage_layout() -> Path:
    root = get_settings().resolved_storage_root
    for relative_path in RUNTIME_DIRECTORIES:
        (root / relative_path).mkdir(parents=True, exist_ok=True)
    return root


def storage_snapshot() -> dict[str, Any]:
    root = ensure_storage_layout()
    usage = shutil.disk_usage(root)
    return {
        "root": str(root),
        "totalBytes": usage.total,
        "usedBytes": usage.used,
        "freeBytes": usage.free,
        "directories": list(RUNTIME_DIRECTORIES),
    }
