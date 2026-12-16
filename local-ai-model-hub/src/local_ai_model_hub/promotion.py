"""Post-training evaluation, human approval, canary and rollback gates."""

from __future__ import annotations

from dataclasses import dataclass


class PromotionError(ValueError):
    pass


@dataclass(frozen=True)
class EvaluationSummary:
    report_id: str
    cases_expected: int
    cases_completed: int
    metrics: dict[str, float | None]

    def complete(self) -> bool:
        return self.cases_expected > 0 and self.cases_completed >= self.cases_expected and bool(self.metrics) and all(value is not None for value in self.metrics.values())


@dataclass
class Candidate:
    candidate_id: str
    base_model_version_id: str
    status: str = "draft"
    report: EvaluationSummary | None = None
    human_approved: bool = False
    rollout_percent: int = 0


class PromotionManager:
    def __init__(self) -> None:
        self.candidates: dict[str, Candidate] = {}

    def register(self, candidate_id: str, base_model_version_id: str) -> Candidate:
        if not candidate_id.strip() or not base_model_version_id.strip() or candidate_id in self.candidates:
            raise PromotionError("candidate_identity_invalid")
        candidate = Candidate(candidate_id, base_model_version_id)
        self.candidates[candidate_id] = candidate
        return candidate

    def submit_evaluation(self, candidate_id: str, report: EvaluationSummary) -> Candidate:
        candidate = self._get(candidate_id)
        if report.report_id.strip() == "" or report.cases_expected <= 0 or report.cases_completed < 0:
            raise PromotionError("evaluation_invalid")
        candidate.report = report
        candidate.status = "evaluating"
        return candidate

    def approve_human(self, candidate_id: str) -> Candidate:
        candidate = self._get(candidate_id)
        if not candidate.report or not candidate.report.complete():
            raise PromotionError("evaluation_incomplete")
        candidate.human_approved = True
        candidate.status = "approved"
        return candidate

    def canary(self, candidate_id: str, *, rollout_percent: int, health_ok: bool) -> Candidate:
        candidate = self._get(candidate_id)
        if candidate.status != "approved" or not candidate.human_approved:
            raise PromotionError("human_approval_required")
        if not 1 <= rollout_percent <= 20:
            raise PromotionError("canary_rollout_invalid")
        if not health_ok:
            raise PromotionError("canary_health_failed")
        candidate.rollout_percent = rollout_percent
        candidate.status = "canary"
        return candidate

    def promote(self, candidate_id: str, *, health_ok: bool) -> Candidate:
        candidate = self._get(candidate_id)
        if candidate.status != "canary" or not health_ok:
            raise PromotionError("canary_required")
        candidate.rollout_percent = 100
        candidate.status = "active"
        return candidate

    def rollback(self, candidate_id: str) -> Candidate:
        candidate = self._get(candidate_id)
        if candidate.status not in {"canary", "active"}:
            raise PromotionError("candidate_not_live")
        candidate.status = "rolled_back"
        candidate.rollout_percent = 0
        return candidate

    def _get(self, candidate_id: str) -> Candidate:
        try:
            return self.candidates[candidate_id]
        except KeyError as error:
            raise PromotionError("candidate_not_found") from error
