from __future__ import annotations

from dataclasses import dataclass


class MusicParameterError(ValueError):
    pass


@dataclass(frozen=True)
class MusicGenerationParameters:
    lyrics: str = ""
    style: str = ""
    instruments: tuple[str, ...] = ()
    mood: str = ""
    tempo_bpm: int | None = None
    duration_seconds: int = 30
    language: str = "zh-CN"


def validate_music_parameters(parameters: MusicGenerationParameters) -> MusicGenerationParameters:
    if len(parameters.lyrics) > 20_000 or len(parameters.style) > 1_000 or len(parameters.mood) > 500:
        raise MusicParameterError("music_text_too_long")
    if len(parameters.instruments) > 32 or any(not item.strip() for item in parameters.instruments):
        raise MusicParameterError("instruments_invalid")
    if parameters.tempo_bpm is not None and not 20 <= parameters.tempo_bpm <= 300:
        raise MusicParameterError("tempo_invalid")
    if not 1 <= parameters.duration_seconds <= 600:
        raise MusicParameterError("duration_invalid")
    if not parameters.language or len(parameters.language) > 16:
        raise MusicParameterError("language_invalid")
    return parameters
