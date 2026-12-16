"""Fail-closed format validators for text, image and music dataset samples."""

from __future__ import annotations

import io
import json
import wave
from dataclasses import dataclass


class DatasetImportError(ValueError):
    pass


@dataclass(frozen=True)
class ImportResult:
    modality: str
    mime_type: str
    byte_length: int
    text_length: int | None = None
    audio_channels: int | None = None
    audio_sample_rate: int | None = None


_MIME = {
    "text": {"text/plain", "application/json"},
    "image": {"image/png", "image/jpeg", "image/webp"},
    "music": {"audio/wav", "audio/x-wav", "audio/flac", "audio/mpeg"},
}


def validate_sample(modality: str, data: bytes, mime_type: str, *, max_bytes: int = 64 * 1024 * 1024) -> ImportResult:
    if modality not in _MIME:
        raise DatasetImportError("modality_invalid")
    if not isinstance(data, bytes) or not data:
        raise DatasetImportError("sample_empty")
    if len(data) > max_bytes:
        raise DatasetImportError("sample_too_large")
    if mime_type not in _MIME[modality]:
        raise DatasetImportError("mime_type_not_allowed")
    if modality == "text":
        return _validate_text(data, mime_type)
    if modality == "image":
        return _validate_image(data, mime_type)
    return _validate_music(data, mime_type)


def _validate_text(data: bytes, mime_type: str) -> ImportResult:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise DatasetImportError("text_not_utf8") from error
    if "\x00" in text:
        raise DatasetImportError("text_nul_byte")
    if mime_type == "application/json":
        try:
            json.loads(text)
        except json.JSONDecodeError as error:
            raise DatasetImportError("json_invalid") from error
    return ImportResult("text", mime_type, len(data), text_length=len(text))


def _validate_image(data: bytes, mime_type: str) -> ImportResult:
    signatures = {
        "image/png": data.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/jpeg": data.startswith(b"\xff\xd8\xff"),
        "image/webp": len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP",
    }
    if not signatures[mime_type]:
        raise DatasetImportError("image_signature_invalid")
    return ImportResult("image", mime_type, len(data))


def _validate_music(data: bytes, mime_type: str) -> ImportResult:
    if mime_type in {"audio/wav", "audio/x-wav"}:
        try:
            with wave.open(io.BytesIO(data), "rb") as handle:
                channels, rate = handle.getnchannels(), handle.getframerate()
                if channels < 1 or rate < 1:
                    raise DatasetImportError("wav_metadata_invalid")
                return ImportResult("music", mime_type, len(data), audio_channels=channels, audio_sample_rate=rate)
        except (wave.Error, EOFError) as error:
            raise DatasetImportError("wav_invalid") from error
    valid = data.startswith(b"fLaC") if mime_type == "audio/flac" else data.startswith(b"ID3") or (len(data) >= 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0)
    if not valid:
        raise DatasetImportError("audio_signature_invalid")
    return ImportResult("music", mime_type, len(data))
