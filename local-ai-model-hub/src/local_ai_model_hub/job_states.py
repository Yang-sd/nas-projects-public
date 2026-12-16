"""Exhaustive job-state transition coverage helper."""

from __future__ import annotations


class JobStateMatrix:
    STATES = ("empty", "queued", "loading", "running", "saving", "completed", "failed", "cancelled", "dead_letter", "degraded")
    TERMINAL = {"completed", "failed", "cancelled", "dead_letter"}
    TRANSITIONS = {
        "empty": {"queued"},
        "queued": {"loading", "cancelled", "dead_letter"},
        "loading": {"running", "failed", "cancelled", "queued", "dead_letter"},
        "running": {"saving", "failed", "cancelled", "queued", "dead_letter"},
        "saving": {"completed", "failed", "cancelled", "queued", "dead_letter"},
        "degraded": {"queued", "failed", "cancelled"},
    }

    def allowed(self, source: str, target: str) -> bool:
        return target in self.TRANSITIONS.get(source, set())

    def assert_transition(self, source: str, target: str) -> None:
        if source not in self.STATES or target not in self.STATES or not self.allowed(source, target):
            raise ValueError("job_transition_invalid")
