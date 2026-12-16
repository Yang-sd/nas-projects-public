"""Deterministic dependency fault-injection plans and outcomes."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FaultCase:
    dependency: str
    mode: str
    expected_recovery: str


@dataclass(frozen=True)
class FaultOutcome:
    case: FaultCase
    observed: bool
    status: str
    detail: str


class FaultMatrix:
    CASES = (
        FaultCase("worker", "crash", "lease_reclaim"),
        FaultCase("redis", "disconnect", "queue_retry"),
        FaultCase("postgres", "disconnect", "readiness_block"),
        FaultCase("nas", "disconnect", "hot_only_or_block"),
        FaultCase("disk", "low_space", "admission_block"),
    )

    def outcome(self, dependency: str, mode: str, *, observed: bool, detail: str = "") -> FaultOutcome:
        case = next((item for item in self.CASES if item.dependency == dependency and item.mode == mode), None)
        if not case:
            raise ValueError("fault_case_unknown")
        return FaultOutcome(case, observed, "passed" if observed else "not_observed", detail[:200])
