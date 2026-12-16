"""ACE-Step LoRA audio segmentation and labeling plan."""

from __future__ import annotations

from dataclasses import dataclass


class AudioTrainingError(ValueError):
    pass


@dataclass(frozen=True)
class AudioSegment:
    index: int
    start_seconds: float
    end_seconds: float
    label: str


@dataclass(frozen=True)
class AudioTrainingRequest:
    dataset_version_id: str
    base_model_version_id: str
    duration_seconds: float
    sample_rate: int
    channels: int
    segment_seconds: int
    label: str
    device: str

    def validate(self) -> "AudioTrainingRequest":
        if not self.dataset_version_id.strip() or not self.base_model_version_id.strip():
            raise AudioTrainingError("training_identity_required")
        if not 1 <= self.duration_seconds <= 600:
            raise AudioTrainingError("duration_invalid")
        if self.sample_rate not in {16_000, 44_100, 48_000} or self.channels not in {1, 2}:
            raise AudioTrainingError("audio_format_invalid")
        if self.segment_seconds not in {5, 10, 15, 30} or not self.label.strip():
            raise AudioTrainingError("segment_or_label_invalid")
        if self.device not in {"cpu", "cuda", "metal"}:
            raise AudioTrainingError("training_device_invalid")
        return self


@dataclass(frozen=True)
class AudioTrainingPlan:
    request: AudioTrainingRequest
    segments: tuple[AudioSegment, ...]
    status: str
    gates: tuple[str, ...]


def segment_plan(request: AudioTrainingRequest) -> tuple[AudioSegment, ...]:
    request.validate()
    segments: list[AudioSegment] = []
    start = 0.0
    index = 0
    while start < request.duration_seconds:
        end = min(float(request.duration_seconds), start + request.segment_seconds)
        if end - start >= 1:
            segments.append(AudioSegment(index, start, end, request.label.strip()))
        index += 1
        start = end
    return tuple(segments)


class AudioTrainingPlanner:
    def plan(self, request: AudioTrainingRequest, *, dataset_training_approved: bool) -> AudioTrainingPlan:
        segments = segment_plan(request)
        gates = ("dataset_training_not_approved",) if not dataset_training_approved else ()
        return AudioTrainingPlan(request, segments, "blocked" if gates else "planned", gates)
