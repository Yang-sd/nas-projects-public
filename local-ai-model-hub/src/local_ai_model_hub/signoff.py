"""Defect severity and release sign-off gate."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Defect:
    defect_id: str
    severity: str
    status: str
    owner: str


class ReleaseSignoff:
    SEVERITIES = {"blocker", "high", "medium", "low"}

    def __init__(self, defects: tuple[Defect, ...] = ()) -> None:
        self.defects = defects
        self.signatures: dict[str, str] = {}

    def sign(self, role: str, actor: str) -> None:
        if not role.strip() or not actor.strip():
            raise ValueError("signoff_invalid")
        self.signatures[role] = actor

    def gate(self) -> dict[str, object]:
        open_blocking = [item.defect_id for item in self.defects if item.severity in {"blocker", "high"} and item.status not in {"fixed", "accepted_risk"}]
        required_roles = {"engineering", "security", "operator"}
        missing_roles = sorted(required_roles - set(self.signatures))
        return {"status": "blocked" if open_blocking or missing_roles else "ready", "openBlocking": open_blocking, "missingSignatures": missing_roles}
