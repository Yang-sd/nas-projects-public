"""Capacity and scaling decision report from observed/planned evidence."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CapacityEvidence:
    profile: str
    observed: bool
    memory_gib: float | None
    throughput: float | None
    known_limit: str


class CapacityReport:
    def __init__(self, evidence: tuple[CapacityEvidence, ...]) -> None:
        self.evidence = evidence

    def as_record(self) -> dict[str, object]:
        return {
            "profiles": [item.__dict__ for item in self.evidence],
            "observedProfiles": [item.profile for item in self.evidence if item.observed],
            "plannedProfiles": [item.profile for item in self.evidence if not item.observed],
            "knownLimits": {item.profile: item.known_limit for item in self.evidence},
        }

    def decision(self) -> dict[str, object]:
        observed = [item for item in self.evidence if item.observed]
        if not observed:
            return {"status": "insufficient_evidence", "recommendation": "collect measured single/concurrent workload data"}
        return {"status": "evidence_backed", "recommendation": "scale only after observed headroom and SLO review", "observedCount": len(observed)}
