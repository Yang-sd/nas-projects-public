"""Release test matrix coverage bookkeeping."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TestCase:
    case_id: str
    layer: str
    area: str
    required: bool = True


@dataclass(frozen=True)
class TestOutcome:
    case_id: str
    status: str
    evidence: str | None = None


class TestMatrix:
    LAYERS = {"unit", "component", "api", "contract", "worker", "e2e", "security"}

    def __init__(self, cases: tuple[TestCase, ...]) -> None:
        if any(case.layer not in self.LAYERS for case in cases):
            raise ValueError("test_layer_invalid")
        self.cases = {case.case_id: case for case in cases}
        self.outcomes: dict[str, TestOutcome] = {}

    def record(self, outcome: TestOutcome) -> None:
        if outcome.case_id not in self.cases or outcome.status not in {"passed", "failed", "blocked", "not_run"}:
            raise ValueError("test_outcome_invalid")
        self.outcomes[outcome.case_id] = outcome

    def gate(self) -> dict[str, object]:
        missing = [case.case_id for case in self.cases.values() if case.required and case.case_id not in self.outcomes]
        failed = [item.case_id for item in self.outcomes.values() if item.status in {"failed", "blocked"}]
        return {"status": "blocked" if missing or failed else "ready", "missing": missing, "failed": failed, "coverage": len(self.outcomes) / len(self.cases) if self.cases else 0.0}
