"""Threat-model, dependency and secret-rotation review gates."""

from __future__ import annotations

from dataclasses import dataclass


class SecurityReviewError(ValueError):
    pass


@dataclass(frozen=True)
class Threat:
    threat_id: str
    asset: str
    attacker: str
    control: str
    residual_risk: str


@dataclass(frozen=True)
class DependencyFinding:
    package: str
    severity: str
    fixed_version: str | None = None


@dataclass(frozen=True)
class SecretRotation:
    secret_name: str
    version: int
    status: str
    rotated_at: str | None = None


class SecurityReview:
    def __init__(self) -> None:
        self.threats: dict[str, Threat] = {}
        self.findings: list[DependencyFinding] = []
        self.secrets: dict[str, SecretRotation] = {}
        self.external_review_status = "pending"

    def add_threat(self, threat: Threat) -> None:
        if threat.threat_id in self.threats:
            raise SecurityReviewError("threat_immutable")
        if not all(value.strip() for value in (threat.threat_id, threat.asset, threat.attacker, threat.control, threat.residual_risk)):
            raise SecurityReviewError("threat_invalid")
        self.threats[threat.threat_id] = threat

    def add_dependency_finding(self, finding: DependencyFinding) -> None:
        if not finding.package or finding.severity not in {"none", "low", "medium", "high", "critical"}:
            raise SecurityReviewError("dependency_finding_invalid")
        self.findings.append(finding)

    def register_secret(self, secret_name: str) -> SecretRotation:
        if not secret_name.strip() or secret_name in self.secrets:
            raise SecurityReviewError("secret_invalid")
        rotation = SecretRotation(secret_name, 1, "rotation_required")
        self.secrets[secret_name] = rotation
        return rotation

    def rotate_secret(self, secret_name: str, rotated_at: str) -> SecretRotation:
        current = self.secrets.get(secret_name)
        if not current:
            raise SecurityReviewError("secret_not_found")
        updated = SecretRotation(secret_name, current.version + 1, "rotated", rotated_at)
        self.secrets[secret_name] = updated
        return updated

    def set_external_review(self, status: str) -> None:
        if status not in {"pending", "approved", "rejected"}:
            raise SecurityReviewError("external_review_invalid")
        self.external_review_status = status

    def gate(self) -> dict[str, object]:
        reasons: list[str] = []
        if any(item.severity in {"high", "critical"} and not item.fixed_version for item in self.findings):
            reasons.append("unfixed_high_dependency")
        if any(item.status != "rotated" for item in self.secrets.values()):
            reasons.append("secret_rotation_pending")
        if self.external_review_status != "approved":
            reasons.append("external_review_pending")
        return {"status": "blocked" if reasons else "ready", "reasons": reasons}
