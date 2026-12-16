"""Performance dashboard records that distinguish measured and unknown values."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PerformanceSample:
    model_version_id: str
    capability: str
    cold_start_ms: float | None = None
    warm_start_ms: float | None = None
    tokens: int | None = None
    generation_ms: float | None = None
    audio_seconds: float | None = None

    def validate(self) -> "PerformanceSample":
        if not self.model_version_id.strip() or self.capability not in {"text", "image", "music", "embedding"}:
            raise ValueError("performance_identity_invalid")
        for value, name in ((self.cold_start_ms, "cold_start"), (self.warm_start_ms, "warm_start"), (self.generation_ms, "generation"), (self.audio_seconds, "audio_seconds")):
            if value is not None and value < 0:
                raise ValueError(f"{name}_invalid")
        if self.tokens is not None and self.tokens < 0:
            raise ValueError("tokens_invalid")
        return self

    def projection(self) -> dict[str, float | int | None]:
        self.validate()
        token_rate = None
        if self.tokens is not None and self.generation_ms and self.generation_ms > 0:
            token_rate = round(self.tokens / (self.generation_ms / 1000), 3)
        realtime_factor = None
        if self.capability == "music" and self.audio_seconds is not None and self.generation_ms and self.generation_ms > 0:
            realtime_factor = round(self.audio_seconds / (self.generation_ms / 1000), 3)
        return {"coldStartMs": self.cold_start_ms, "warmStartMs": self.warm_start_ms, "tokensPerSecond": token_rate, "realtimeFactor": realtime_factor}
