"""Before/after client migration comparison with paired evidence gates."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MigrationSample:
    case_id: str
    quality_score: float | None
    latency_ms: float | None
    stable: bool | None
    provenance: str


class MigrationComparison:
    def __init__(self, before: tuple[MigrationSample, ...], after: tuple[MigrationSample, ...]) -> None:
        self.before = {item.case_id: item for item in before}
        self.after = {item.case_id: item for item in after}

    def evaluate(self) -> dict[str, object]:
        paired = sorted(set(self.before) & set(self.after))
        missing = sorted(set(self.before) ^ set(self.after))
        if not paired or missing:
            return {"status": "blocked", "reason": "paired_evidence_missing", "pairedCases": paired, "missingCases": missing}
        if any(not self.before[key].provenance or not self.after[key].provenance for key in paired):
            return {"status": "blocked", "reason": "provenance_missing", "pairedCases": paired}
        quality_deltas = [self.after[key].quality_score - self.before[key].quality_score for key in paired if self.after[key].quality_score is not None and self.before[key].quality_score is not None]
        latency_deltas = [self.after[key].latency_ms - self.before[key].latency_ms for key in paired if self.after[key].latency_ms is not None and self.before[key].latency_ms is not None]
        stable = all(self.after[key].stable is True for key in paired if self.after[key].stable is not None)
        return {"status": "ready", "pairedCases": paired, "qualityDeltaMean": round(sum(quality_deltas) / len(quality_deltas), 6) if quality_deltas else None, "latencyDeltaMeanMs": round(sum(latency_deltas) / len(latency_deltas), 3) if latency_deltas else None, "afterStable": stable}
