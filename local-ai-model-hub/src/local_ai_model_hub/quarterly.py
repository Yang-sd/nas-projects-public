"""Quarterly model/governance/roadmap snapshot with evidence freshness."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class QuarterlyItem:
    category: str
    subject: str
    status: str
    updated_at: str
    evidence: str | None


class QuarterlySnapshot:
    CATEGORIES = {"model", "license", "hardware", "security", "roadmap"}

    def __init__(self, quarter: str, items: tuple[QuarterlyItem, ...]) -> None:
        self.quarter = quarter
        self.items = items

    def evaluate(self) -> dict[str, object]:
        missing = [item.subject for item in self.items if item.category not in self.CATEGORIES or not item.updated_at]
        unknown = [item.subject for item in self.items if item.status == "unknown" or not item.evidence]
        return {"status": "needs_evidence" if missing or unknown else "current", "missing": missing, "unknown": unknown, "quarter": self.quarter}
