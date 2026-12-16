"""Low-cardinality request, queue and phase metrics."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass


@dataclass(frozen=True)
class MetricSnapshot:
    requests_total: int
    completed_total: int
    failed_total: int
    cancelled_total: int
    phase_counts: dict[str, int]
    queue_depth: int

    def as_record(self) -> dict[str, object]:
        return {
            "requestsTotal": self.requests_total,
            "completedTotal": self.completed_total,
            "failedTotal": self.failed_total,
            "cancelledTotal": self.cancelled_total,
            "phaseCounts": dict(self.phase_counts),
            "queueDepth": self.queue_depth,
        }


class MetricsCollector:
    _PHASES = {"queued", "loading", "running", "saving", "completed", "failed", "cancelled"}

    def __init__(self) -> None:
        self.requests_total = 0
        self.completed_total = 0
        self.failed_total = 0
        self.cancelled_total = 0
        self.queue_depth = 0
        self.phase_counts: Counter[str] = Counter()

    def request_started(self, phase: str = "queued") -> None:
        self.requests_total += 1
        self.phase(phase, 1)

    def queue_set(self, depth: int) -> None:
        if depth < 0:
            raise ValueError("queue_depth_invalid")
        self.queue_depth = depth

    def phase(self, phase: str, delta: int = 1) -> None:
        if phase not in self._PHASES or delta == 0:
            if phase not in self._PHASES:
                raise ValueError("phase_invalid")
            return
        self.phase_counts[phase] = max(0, self.phase_counts[phase] + delta)
        if phase == "completed" and delta > 0:
            self.completed_total += delta
        elif phase == "failed" and delta > 0:
            self.failed_total += delta
        elif phase == "cancelled" and delta > 0:
            self.cancelled_total += delta

    def snapshot(self) -> MetricSnapshot:
        return MetricSnapshot(self.requests_total, self.completed_total, self.failed_total, self.cancelled_total, dict(self.phase_counts), self.queue_depth)
