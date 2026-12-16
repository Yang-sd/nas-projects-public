"""Pre-storage upload security checks, including bounded archive inspection."""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass

from .dataset_import import DatasetImportError, validate_sample
from .storage_paths import StoragePathError, validate_relative_key


class UploadSecurityError(ValueError):
    pass


@dataclass(frozen=True)
class UploadPolicy:
    max_bytes: int = 64 * 1024 * 1024
    max_archive_entries: int = 1000
    max_uncompressed_bytes: int = 256 * 1024 * 1024
    max_compression_ratio: float = 100.0


@dataclass(frozen=True)
class UploadSecurityResult:
    storage_key: str
    byte_length: int
    archive_entries: int = 0


def validate_upload(data: bytes, *, storage_key: str, mime_type: str, policy: UploadPolicy = UploadPolicy()) -> UploadSecurityResult:
    try:
        key = validate_relative_key(storage_key)
    except StoragePathError as error:
        raise UploadSecurityError("storage_key_unsafe") from error
    if not isinstance(data, bytes) or not data:
        raise UploadSecurityError("upload_empty")
    if len(data) > policy.max_bytes:
        raise UploadSecurityError("upload_too_large")
    if data.startswith(b"MZ") or data.startswith(b"\x7fELF") or data.startswith(b"#!"):
        raise UploadSecurityError("executable_blocked")
    if mime_type == "application/zip":
        return _validate_zip(data, key, policy)
    modality = "image" if mime_type.startswith("image/") else "music" if mime_type.startswith("audio/") else "text"
    try:
        validate_sample(modality, data, mime_type, max_bytes=policy.max_bytes)
    except DatasetImportError as error:
        raise UploadSecurityError(str(error)) from error
    return UploadSecurityResult(key, len(data))


def _validate_zip(data: bytes, key: str, policy: UploadPolicy) -> UploadSecurityResult:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        entries = archive.infolist()
    except (zipfile.BadZipFile, OSError) as error:
        raise UploadSecurityError("zip_invalid") from error
    if len(entries) > policy.max_archive_entries:
        raise UploadSecurityError("zip_entry_limit")
    total = 0
    for entry in entries:
        if entry.filename.startswith("/") or ".." in entry.filename.replace("\\", "/").split("/"):
            raise UploadSecurityError("zip_path_traversal")
        if entry.flag_bits & 0x1:
            raise UploadSecurityError("zip_encrypted")
        total += entry.file_size
        if total > policy.max_uncompressed_bytes:
            raise UploadSecurityError("zip_uncompressed_limit")
        if entry.compress_size and entry.file_size / entry.compress_size > policy.max_compression_ratio:
            raise UploadSecurityError("zip_compression_ratio")
    return UploadSecurityResult(key, len(data), len(entries))
