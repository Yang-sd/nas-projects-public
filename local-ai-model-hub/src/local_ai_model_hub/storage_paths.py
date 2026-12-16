"""Safe, typed relative keys for model and artifact storage."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath


class StoragePathError(ValueError):
    pass


_SHA256 = re.compile(r"[0-9a-f]{64}")
_COMPONENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_OBJECT_TYPES = {"upload", "temporary", "result", "thumbnail", "training", "model"}


@dataclass(frozen=True)
class StorageRoots:
    """Filesystem roots are deployment configuration, never public keys."""

    nvme_hot: str = "/srv/hub-hot"
    nas_cold: str = "/var/services/homes/appuser/project/local-ai-model-hub/data/cold"


def _component(value: str | None, field: str) -> str:
    if not isinstance(value, str) or not _COMPONENT.fullmatch(value):
        raise StoragePathError(f"{field}_invalid")
    return value


def _sha256(value: str | None) -> str:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise StoragePathError("sha256_invalid")
    return value


def _filename(value: str | None) -> str:
    if not isinstance(value, str) or not value or "/" in value or "\\" in value:
        raise StoragePathError("filename_invalid")
    if value in {".", ".."} or not _COMPONENT.fullmatch(value):
        raise StoragePathError("filename_invalid")
    return value


def _key(*parts: str) -> str:
    key = PurePosixPath(*parts).as_posix()
    if key.startswith("/") or ".." in PurePosixPath(key).parts:
        raise StoragePathError("storage_key_unsafe")
    return key


def object_key(
    object_type: str,
    *,
    owner_app: str | None = None,
    sha256: str | None = None,
    artifact_id: str | None = None,
    job_id: str | None = None,
    random_id: str | None = None,
    dataset_version_id: str | None = None,
    model_version_id: str | None = None,
    filename: str | None = None,
) -> str:
    """Build a relative, deterministic key for one storage object.

    The caller still authorizes access and chooses hot/cold roots. This function
    intentionally never returns a filesystem root or URL.
    """

    object_type = _component(object_type, "object_type")
    if object_type not in _OBJECT_TYPES:
        raise StoragePathError("object_type_invalid")

    if object_type == "temporary":
        return _key("tmp", _component(job_id, "job_id"), _component(random_id, "random_id"))

    digest = _sha256(sha256)
    if object_type == "model":
        return _key(
            "models",
            _component(model_version_id, "model_version_id"),
            digest,
            _filename(filename or "weights.bin"),
        )
    if object_type == "training":
        return _key(
            "datasets",
            _component(owner_app, "owner_app"),
            _component(dataset_version_id, "dataset_version_id"),
            digest,
            "training",
            _filename(filename or _component(artifact_id, "artifact_id")),
        )

    folder = {"upload": "uploads", "result": "results", "thumbnail": "thumbnails"}[object_type]
    return _key(
        "artifacts",
        _component(owner_app, "owner_app"),
        digest[:2],
        digest,
        folder,
        _filename(artifact_id),
    )


def validate_relative_key(key: str) -> str:
    """Validate an already-built key before joining it to a configured root."""

    if not isinstance(key, str) or not key or "\\" in key:
        raise StoragePathError("storage_key_invalid")
    path = PurePosixPath(key)
    if path.is_absolute() or ".." in path.parts or any(not part for part in path.parts):
        raise StoragePathError("storage_key_unsafe")
    return path.as_posix()
