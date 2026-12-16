from __future__ import annotations

from dataclasses import dataclass


class MusicTaskError(ValueError):
    pass


@dataclass(frozen=True)
class AudioReference:
    artifact_id: str
    duration_seconds: int
    channels: int = 2


@dataclass(frozen=True)
class MusicTask:
    task_type: str
    lyrics: str = ""
    reference: AudioReference | None = None


TASK_TYPES = {"instrumental", "full_song", "continue", "variant"}


def validate_music_task(task: MusicTask) -> MusicTask:
    if task.task_type not in TASK_TYPES:
        raise MusicTaskError("music_task_type_invalid")
    if task.task_type == "full_song" and not task.lyrics.strip():
        raise MusicTaskError("full_song_lyrics_required")
    if task.task_type in {"continue", "variant"} and task.reference is None:
        raise MusicTaskError("reference_audio_required")
    if task.reference and (task.reference.duration_seconds < 1 or task.reference.duration_seconds > 600 or task.reference.channels not in {1, 2}):
        raise MusicTaskError("reference_audio_limits_invalid")
    return task
