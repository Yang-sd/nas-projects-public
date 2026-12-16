from __future__ import annotations

import wave
from dataclasses import dataclass
from pathlib import Path


class AudioSafetyError(ValueError):
    pass


@dataclass(frozen=True)
class AudioInfo:
    format: str
    duration_seconds: float
    channels: int
    sample_rate: int
    frames: int


def inspect_wav(path: Path, *, max_duration_seconds: int = 600, max_file_bytes: int = 500_000_000) -> AudioInfo:
    source = path.expanduser()
    if not source.is_file():
        raise AudioSafetyError("audio_file_missing")
    if source.stat().st_size > max_file_bytes:
        raise AudioSafetyError("audio_file_too_large")
    try:
        with wave.open(str(source), "rb") as stream:
            channels = stream.getnchannels()
            sample_rate = stream.getframerate()
            frames = stream.getnframes()
            duration = frames / sample_rate if sample_rate else 0
    except (wave.Error, EOFError) as error:
        raise AudioSafetyError("audio_decode_failed") from error
    if channels not in {1, 2}:
        raise AudioSafetyError("audio_channels_invalid")
    if duration <= 0 or duration > max_duration_seconds:
        raise AudioSafetyError("audio_duration_invalid")
    return AudioInfo("wav", duration, channels, sample_rate, frames)
