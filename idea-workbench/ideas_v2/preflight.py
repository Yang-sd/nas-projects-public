from __future__ import annotations

import copy
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any

from .domain import IdeasV2Store, ValidationError, new_id, utc_now


class UIImpact(str, Enum):
    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class PreflightOutcome(str, Enum):
    PASS = "pass"
    WARNING = "warning"
    BLOCKED = "blocked"


CHECK_LABELS = {
    "requirements": "Requirements",
    "ui_impact": "UI Impact",
    "design_profile": "Design Profile",
    "design_intent": "Design Intent",
    "design_decision": "Design Decision",
    "existing_components": "Existing Components",
    "ux_states": "UX States",
    "responsive": "Responsive",
    "theme": "Theme",
    "accessibility": "Accessibility",
    "qa": "QA",
}

MINIMUM_CHECKS = {
    UIImpact.NONE: {"requirements", "ui_impact", "qa"},
    UIImpact.LOW: {
        "requirements", "ui_impact", "existing_components", "ux_states", "qa"
    },
    UIImpact.MEDIUM: {
        "requirements", "ui_impact", "design_profile", "existing_components",
        "ux_states", "responsive", "theme", "accessibility", "qa"
    },
    UIImpact.HIGH: set(CHECK_LABELS),
}


@dataclass(frozen=True)
class PreflightCheck:
    key: str
    label: str
    required: bool
    outcome: PreflightOutcome
    message: str
    evidence: Any


@dataclass(frozen=True)
class PreflightOverride:
    id: str
    run_id: str
    reason: str
    actor: str
    created_at: str


@dataclass(frozen=True)
class PreflightRun:
    id: str
    feature_id: str
    ui_impact: UIImpact
    outcome: PreflightOutcome
    checks: tuple[PreflightCheck, ...]
    actor: str
    created_at: str


class PreflightService:
    def __init__(self, store: IdeasV2Store) -> None:
        self.store = store
        self.feature_impacts: dict[str, UIImpact] = {}
        self.runs: dict[str, PreflightRun] = {}
        self.overrides: dict[str, PreflightOverride] = {}
        self.audit_events: list[dict[str, Any]] = []

    def set_ui_impact(self, feature_id: str, value: UIImpact, *, actor: str) -> UIImpact:
        feature = self.store.features.get(feature_id)
        if not feature or feature.is_deleted:
            raise ValidationError("feature not found")
        if not actor.strip():
            raise ValidationError("actor is required")
        self.feature_impacts[feature_id] = value
        self._audit("ui_impact_set", feature_id, actor, {"uiImpact": value.value})
        return value

    def evaluate(
        self, feature_id: str, evidence: dict[str, Any], *, actor: str
    ) -> PreflightRun:
        impact = self.feature_impacts.get(feature_id)
        if impact is None:
            raise ValidationError("feature UI Impact is not configured")
        if not isinstance(evidence, dict):
            raise ValidationError("preflight evidence must be an object")
        required = MINIMUM_CHECKS[impact]
        checks = []
        for key, label in CHECK_LABELS.items():
            if key == "ui_impact":
                value = impact.value
                outcome = PreflightOutcome.PASS
                message = "UI Impact is configured"
            else:
                value = copy.deepcopy(evidence.get(key))
                present = self._has_evidence(value)
                if present:
                    outcome = PreflightOutcome.PASS
                    message = "Evidence recorded"
                elif key in required:
                    outcome = PreflightOutcome.BLOCKED
                    message = "Required evidence is missing"
                else:
                    outcome = PreflightOutcome.WARNING
                    message = "Recommended evidence is missing"
            checks.append(
                PreflightCheck(key, label, key in required, outcome, message, value)
            )
        if any(item.outcome is PreflightOutcome.BLOCKED for item in checks):
            outcome = PreflightOutcome.BLOCKED
        elif any(item.outcome is PreflightOutcome.WARNING for item in checks):
            outcome = PreflightOutcome.WARNING
        else:
            outcome = PreflightOutcome.PASS
        run = PreflightRun(
            new_id(), feature_id, impact, outcome, tuple(checks), actor, utc_now()
        )
        self.runs[run.id] = run
        self._audit(
            "preflight_evaluated", feature_id, actor,
            {"runId": run.id, "outcome": outcome.value, "uiImpact": impact.value}
        )
        return run

    def override(
        self,
        run_id: str,
        *,
        reason: str,
        actor: str,
        permissions: set[str],
    ) -> PreflightOverride:
        run = self.runs.get(run_id)
        if not run:
            raise ValidationError("preflight run not found")
        if run.outcome is not PreflightOutcome.BLOCKED:
            raise ValidationError("only blocked preflight runs can be overridden")
        if "preflight.override" not in permissions:
            raise ValidationError("preflight override permission is required")
        if len(reason.strip()) < 10:
            raise ValidationError("preflight override reason must be at least 10 characters")
        if run_id in self.overrides:
            raise ValidationError("preflight run is already overridden")
        override = PreflightOverride(new_id(), run_id, reason.strip(), actor, utc_now())
        self.overrides[run_id] = override
        self._audit(
            "preflight_overridden", run.feature_id, actor,
            {"runId": run.id, "overrideId": override.id, "reason": override.reason}
        )
        return override

    def runs_for_feature(self, feature_id: str) -> list[dict[str, Any]]:
        feature = self.store.features.get(feature_id)
        if not feature or feature.is_deleted:
            raise ValidationError("feature not found")
        runs = sorted(
            (item for item in self.runs.values() if item.feature_id == feature_id),
            key=lambda item: (item.created_at, item.id),
            reverse=True,
        )
        return [self.run_record(item) for item in runs]

    def run_record(self, run: PreflightRun) -> dict[str, Any]:
        override = self.overrides.get(run.id)
        return {
            "id": run.id,
            "featureId": run.feature_id,
            "uiImpact": run.ui_impact.value,
            "outcome": run.outcome.value,
            "effectiveOutcome": (
                PreflightOutcome.PASS.value if override else run.outcome.value
            ),
            "checks": [
                {
                    **asdict(item),
                    "outcome": item.outcome.value,
                }
                for item in run.checks
            ],
            "override": asdict(override) if override else None,
            "actor": run.actor,
            "createdAt": run.created_at,
        }

    def payload(self, feature_id: str) -> dict[str, Any]:
        return {
            "featureId": feature_id,
            "uiImpact": (
                self.feature_impacts[feature_id].value
                if feature_id in self.feature_impacts else None
            ),
            "minimumChecks": {
                impact.value: sorted(values)
                for impact, values in MINIMUM_CHECKS.items()
            },
            "runs": self.runs_for_feature(feature_id),
        }

    @staticmethod
    def _has_evidence(value: Any) -> bool:
        if value is False or value is None:
            return False
        if isinstance(value, str):
            return bool(value.strip())
        if isinstance(value, (list, tuple, set, dict)):
            return bool(value)
        return bool(value)

    def _audit(
        self, action: str, feature_id: str, actor: str, details: dict[str, Any]
    ) -> None:
        self.audit_events.append({
            "id": new_id(),
            "action": action,
            "featureId": feature_id,
            "actor": actor,
            "at": utc_now(),
            "details": copy.deepcopy(details),
        })
