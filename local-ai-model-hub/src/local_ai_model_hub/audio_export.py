from __future__ import annotations

from dataclasses import dataclass


class AudioExportError(ValueError):
    pass


@dataclass(frozen=True)
class AudioExportRequest:
    format: str
    sample_rate: int = 44100
    loudness_lufs: float = -14.0
    metadata: dict[str, str] | None = None


def validate_audio_export(request: AudioExportRequest) -> AudioExportRequest:
    if request.format.lower() not in {"wav", "flac", "mp3"}:
        raise AudioExportError("audio_format_invalid")
    if request.sample_rate not in {16000, 22050, 24000, 44100, 48000}:
        raise AudioExportError("sample_rate_invalid")
    if not -60 <= request.loudness_lufs <= 0:
        raise AudioExportError("loudness_invalid")
    if request.metadata is not None and any(len(key) > 128 or len(value) > 1024 for key, value in request.metadata.items()):
        raise AudioExportError("metadata_invalid")
    return request
