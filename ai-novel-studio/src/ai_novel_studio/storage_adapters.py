"""Portable storage adapters used by the novel project service.

The adapters deliberately expose bytes and relative keys only.  Callers never
receive a storage root, bucket credentials, or a public URL from this module.
"""

from __future__ import annotations

import hashlib
import os
import posixpath
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

UTC = timezone.utc


class StorageError(ValueError):
    """A storage operation was invalid or could not be completed."""


def validate_key(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StorageError("storage_key_required")
    key = value.strip().replace("\\", "/")
    if key.startswith("/") or "\x00" in key:
        raise StorageError("storage_key_absolute_or_invalid")
    normalized = posixpath.normpath(key)
    if normalized in {"", ".", ".."} or normalized.startswith("../"):
        raise StorageError("storage_key_traversal")
    return normalized


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class StorageObject:
    key: str
    size: int
    sha256: str
    modified_at: str | None = None
    content_type: str | None = None


class StorageAdapter(Protocol):
    kind: str

    def put(self, key: str, data: bytes, *, content_type: str | None = None) -> StorageObject: ...

    def get(self, key: str) -> bytes: ...

    def delete(self, key: str) -> None: ...

    def exists(self, key: str) -> bool: ...

    def list(self, prefix: str = "") -> list[StorageObject]: ...


class LocalDirectoryStorage:
    """Atomic filesystem storage for local disks and mounted NAS volumes."""

    kind = "local"

    def __init__(self, root: Path, *, kind: str = "local"):
        self.root = root.expanduser().resolve()
        self.kind = kind

    def _path(self, key: str) -> Path:
        normalized = validate_key(key)
        path = (self.root / Path(*normalized.split("/"))).resolve()
        try:
            path.relative_to(self.root)
        except ValueError as exc:
            raise StorageError("storage_key_escapes_root") from exc
        return path

    def put(self, key: str, data: bytes, *, content_type: str | None = None) -> StorageObject:
        if not isinstance(data, bytes):
            raise StorageError("storage_data_must_be_bytes")
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_value = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        temporary = Path(temporary_value)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
        return StorageObject(
            key=validate_key(key),
            size=len(data),
            sha256=_sha256(data),
            modified_at=datetime.now(UTC).isoformat(),
            content_type=content_type,
        )

    def get(self, key: str) -> bytes:
        path = self._path(key)
        try:
            return path.read_bytes()
        except FileNotFoundError as exc:
            raise StorageError("storage_object_not_found") from exc

    def delete(self, key: str) -> None:
        path = self._path(key)
        try:
            path.unlink()
        except FileNotFoundError:
            return

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def list(self, prefix: str = "") -> list[StorageObject]:
        normalized_prefix = validate_key(prefix) if prefix else ""
        if not self.root.exists():
            return []
        items: list[StorageObject] = []
        for path in sorted(item for item in self.root.rglob("*") if item.is_file()):
            key = path.relative_to(self.root).as_posix()
            if normalized_prefix and not (key == normalized_prefix or key.startswith(normalized_prefix + "/")):
                continue
            payload = path.read_bytes()
            stat = path.stat()
            items.append(
                StorageObject(
                    key=key,
                    size=stat.st_size,
                    sha256=_sha256(payload),
                    modified_at=datetime.fromtimestamp(stat.st_mtime, UTC).isoformat(),
                )
            )
        return items


class NasDirectoryStorage(LocalDirectoryStorage):
    """The same safe filesystem adapter with an explicit NAS identity."""

    def __init__(self, root: Path):
        super().__init__(root, kind="nas")


class S3CompatibleStorage:
    """S3-compatible adapter with an injectable client for offline tests.

    The optional boto3 dependency is loaded only when no client is supplied;
    a missing dependency therefore fails closed instead of silently falling
    back to local storage.
    """

    kind = "s3"

    def __init__(self, bucket: str, *, prefix: str = "", client: Any | None = None, **client_kwargs: Any):
        if not bucket or not bucket.strip():
            raise StorageError("s3_bucket_required")
        self.bucket = bucket.strip()
        self.prefix = validate_key(prefix) if prefix else ""
        if client is None:
            try:
                import boto3  # type: ignore[import-not-found]
            except ImportError as exc:
                raise StorageError("s3_client_dependency_missing") from exc
            client = boto3.client("s3", **client_kwargs)
        self.client = client

    def _object_key(self, key: str) -> str:
        normalized = validate_key(key)
        return f"{self.prefix}/{normalized}" if self.prefix else normalized

    def put(self, key: str, data: bytes, *, content_type: str | None = None) -> StorageObject:
        if not isinstance(data, bytes):
            raise StorageError("storage_data_must_be_bytes")
        params: dict[str, Any] = {"Bucket": self.bucket, "Key": self._object_key(key), "Body": data}
        if content_type:
            params["ContentType"] = content_type
        self.client.put_object(**params)
        return StorageObject(validate_key(key), len(data), _sha256(data), content_type=content_type)

    def get(self, key: str) -> bytes:
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=self._object_key(key))
            body = response["Body"]
            return body.read() if hasattr(body, "read") else bytes(body)
        except Exception as exc:  # provider-specific errors are intentionally normalized
            raise StorageError("storage_object_not_found") from exc

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=self._object_key(key))

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=self._object_key(key))
            return True
        except Exception:
            return False

    def list(self, prefix: str = "") -> list[StorageObject]:
        normalized = validate_key(prefix) if prefix else ""
        response = self.client.list_objects_v2(
            Bucket=self.bucket,
            Prefix=self._object_key(normalized) if normalized else (self.prefix + "/" if self.prefix else ""),
        )
        items: list[StorageObject] = []
        base = (self.prefix + "/") if self.prefix else ""
        for item in response.get("Contents", []):
            object_key = str(item.get("Key", ""))
            if base and object_key.startswith(base):
                object_key = object_key[len(base) :]
            if object_key:
                items.append(
                    StorageObject(
                        key=validate_key(object_key),
                        size=int(item.get("Size", 0)),
                        sha256="",
                        modified_at=item.get("LastModified").isoformat() if item.get("LastModified") else None,
                    )
                )
        return sorted(items, key=lambda item: item.key)
