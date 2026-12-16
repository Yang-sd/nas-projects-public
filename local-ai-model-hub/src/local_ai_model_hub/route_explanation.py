from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RouteExplanation:
    selected_model_id: str | None
    mode: str
    candidates: tuple[str, ...]
    rejected: dict[str, tuple[str, ...]]
    reasons: tuple[str, ...]

    def as_record(self) -> dict:
        return {
            "selectedModelId": self.selected_model_id,
            "mode": self.mode,
            "candidates": list(self.candidates),
            "rejected": {key: list(value) for key, value in self.rejected.items()},
            "reasons": list(self.reasons),
        }
