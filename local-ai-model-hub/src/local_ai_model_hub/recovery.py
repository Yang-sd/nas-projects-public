"""Release backup/restore evidence checklist without plaintext secrets."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RecoveryItem:
    kind: str
    backup_status: str
    restore_status: str
    digest: str | None
    evidence: str | None
    secret_reference: str | None = None


class RecoveryChecklist:
    REQUIRED = {"database", "config", "model", "lora", "nas", "secret"}

    def __init__(self, items: tuple[RecoveryItem, ...]) -> None:
        self.items = items

    def evaluate(self) -> dict[str, object]:
        reasons: list[str] = []
        if self.REQUIRED - {item.kind for item in self.items}:
            reasons.append("recovery_items_missing")
        for item in self.items:
            if item.backup_status != "verified" or item.restore_status != "verified":
                reasons.append(f"{item.kind}_not_verified")
            if item.kind != "secret" and not item.digest:
                reasons.append(f"{item.kind}_digest_missing")
            if item.kind == "secret" and not item.secret_reference:
                reasons.append("secret_reference_missing")
        return {"status": "blocked" if reasons else "ready", "reasons": reasons}
