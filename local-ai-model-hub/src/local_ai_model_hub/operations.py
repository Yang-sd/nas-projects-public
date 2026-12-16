"""Post-release operational monitoring summary."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class OperationsWindow:
    quality_scores: tuple[float, ...]
    resource_samples: int
    failed_jobs: int
    total_jobs: int
    queue_samples: tuple[float, ...]
    fairness_ratios: tuple[float, ...]
    deletion_completed: int
    deletion_requested: int


class OperationsMonitor:
    def summarize(self, window: OperationsWindow) -> dict[str, object]:
        if any(value < 0 for value in (window.resource_samples, window.failed_jobs, window.total_jobs, window.deletion_completed, window.deletion_requested)) or window.failed_jobs > window.total_jobs or window.deletion_completed > window.deletion_requested:
            raise ValueError("operations_window_invalid")
        risks: list[str] = []
        quality = sum(window.quality_scores) / len(window.quality_scores) if window.quality_scores else None
        failure_rate = window.failed_jobs / window.total_jobs if window.total_jobs else None
        queue_p95 = self._p95(window.queue_samples)
        fairness = min(window.fairness_ratios) if window.fairness_ratios else None
        deletion_rate = window.deletion_completed / window.deletion_requested if window.deletion_requested else None
        if quality is None: risks.append("quality_unknown")
        if failure_rate is None: risks.append("failure_rate_unknown")
        if queue_p95 is None: risks.append("queue_unknown")
        if fairness is None: risks.append("fairness_unknown")
        if deletion_rate is None: risks.append("deletion_unknown")
        return {"status": "unknown" if risks else "measured", "qualityMean": quality, "resourceSamples": window.resource_samples, "failureRate": failure_rate, "queueP95": queue_p95, "fairnessMin": fairness, "deletionCompletionRate": deletion_rate, "risks": risks}

    @staticmethod
    def _p95(values: tuple[float, ...]) -> float | None:
        if not values: return None
        return sorted(values)[min(len(values) - 1, int(len(values) * .95))]
