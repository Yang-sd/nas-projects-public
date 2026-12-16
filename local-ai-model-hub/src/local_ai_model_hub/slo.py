"""Service-level objective definitions and measured-window evaluation."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SLOTarget:
    availability_percent: float = 99.0
    success_percent: float = 95.0
    queue_p95_seconds: float = 60.0
    recovery_p95_seconds: float = 300.0


@dataclass(frozen=True)
class SLOWindow:
    total_requests: int
    successful_requests: int
    available_seconds: float
    window_seconds: float
    queue_samples_seconds: tuple[float, ...]
    recovery_samples_seconds: tuple[float, ...]


class SLOEvaluator:
    def evaluate(self, target: SLOTarget, window: SLOWindow) -> dict[str, object]:
        if window.total_requests < 0 or window.successful_requests < 0 or window.successful_requests > window.total_requests or window.window_seconds <= 0 or window.available_seconds < 0:
            raise ValueError("slo_window_invalid")
        availability = window.available_seconds / window.window_seconds * 100
        success = window.successful_requests / window.total_requests * 100 if window.total_requests else 100.0
        queue_p95 = self._p95(window.queue_samples_seconds)
        recovery_p95 = self._p95(window.recovery_samples_seconds)
        values = {"availabilityPercent": availability, "successPercent": success, "queueP95Seconds": queue_p95, "recoveryP95Seconds": recovery_p95}
        checks = {"availability": availability >= target.availability_percent, "success": success >= target.success_percent, "queue": queue_p95 is None or queue_p95 <= target.queue_p95_seconds, "recovery": recovery_p95 is None or recovery_p95 <= target.recovery_p95_seconds}
        return {"met": all(checks.values()), "values": values, "checks": checks}

    @staticmethod
    def _p95(values: tuple[float, ...]) -> float | None:
        if not values:
            return None
        if any(value < 0 for value in values):
            raise ValueError("slo_sample_invalid")
        ordered = sorted(values)
        index = min(len(ordered) - 1, max(0, int(round(0.95 * len(ordered) + 0.5)) - 1))
        return ordered[index]
