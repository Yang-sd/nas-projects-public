"""Cross-environment release evidence matrix."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EnvironmentCase:
    name: str
    gpu: str
    storage: str
    low_disk: bool = False


@dataclass(frozen=True)
class EnvironmentOutcome:
    name: str
    status: str
    evidence: str | None = None


class EnvironmentMatrix:
    CASES = (
        EnvironmentCase("m1", "metal", "nvme"),
        EnvironmentCase("nvidia", "cuda", "nvme"),
        EnvironmentCase("cpu", "none", "nvme"),
        EnvironmentCase("nas-disconnected", "none", "unavailable"),
        EnvironmentCase("low-disk", "none", "nvme", True),
    )

    def evaluate(self, outcomes: tuple[EnvironmentOutcome, ...]) -> dict[str, object]:
        expected = {case.name for case in self.CASES}
        actual = {item.name for item in outcomes}
        missing = sorted(expected - actual)
        failed = sorted(item.name for item in outcomes if item.status in {"failed", "blocked"})
        return {"status": "blocked" if missing or failed else "ready", "missing": missing, "failed": failed}
