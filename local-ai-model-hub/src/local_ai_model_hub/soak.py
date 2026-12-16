"""Bounded soak-test result model; long-duration execution remains operator-run."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SoakObservation:
    iteration: int
    model_id: str
    memory_used_bytes: int
    completed: bool
    duration_ms: float


@dataclass(frozen=True)
class SoakResult:
    requested_duration_hours: float
    observed_duration_hours: float
    observations: tuple[SoakObservation, ...]
    memory_growth_bytes: int
    status: str
    reason: str | None = None


class SoakAnalyzer:
    def analyze(self, observations: tuple[SoakObservation, ...], *, requested_duration_hours: float, observed_duration_hours: float, max_growth_bytes: int = 64 * 1024 * 1024) -> SoakResult:
        if requested_duration_hours <= 0 or observed_duration_hours < 0 or max_growth_bytes < 0:
            raise ValueError("soak_window_invalid")
        if any(item.memory_used_bytes < 0 or item.duration_ms < 0 or item.iteration < 0 for item in observations):
            raise ValueError("soak_observation_invalid")
        growth = observations[-1].memory_used_bytes - observations[0].memory_used_bytes if observations else 0
        completed = all(item.completed for item in observations)
        if observed_duration_hours < requested_duration_hours:
            return SoakResult(requested_duration_hours, observed_duration_hours, observations, growth, "incomplete", "duration_not_observed")
        if growth > max_growth_bytes:
            return SoakResult(requested_duration_hours, observed_duration_hours, observations, growth, "failed", "memory_growth_exceeded")
        if not completed:
            return SoakResult(requested_duration_hours, observed_duration_hours, observations, growth, "failed", "iteration_failed")
        return SoakResult(requested_duration_hours, observed_duration_hours, observations, growth, "passed")
