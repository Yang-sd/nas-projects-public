"""Independent, opt-in training consent records."""

from __future__ import annotations

from dataclasses import dataclass


class ConsentError(ValueError):
    pass


@dataclass(frozen=True)
class TrainingConsent:
    consent_id: str
    application_id: str
    subject_id: str
    dataset_version_id: str
    purpose: str
    policy_version: str
    granted_at: str | None = None
    revoked_at: str | None = None

    @property
    def active(self) -> bool:
        return bool(self.granted_at and not self.revoked_at)


class ConsentRegistry:
    def __init__(self) -> None:
        self._records: dict[str, TrainingConsent] = {}

    def create(self, consent_id: str, application_id: str, subject_id: str, dataset_version_id: str, purpose: str, policy_version: str) -> TrainingConsent:
        if not all(isinstance(value, str) and value.strip() for value in (consent_id, application_id, subject_id, dataset_version_id, purpose, policy_version)):
            raise ConsentError("consent_identity_invalid")
        if purpose not in {"text", "image", "music", "embedding"}:
            raise ConsentError("consent_purpose_invalid")
        if consent_id in self._records:
            raise ConsentError("consent_immutable")
        record = TrainingConsent(consent_id, application_id, subject_id, dataset_version_id, purpose, policy_version)
        self._records[consent_id] = record
        return record

    def grant(self, consent_id: str, granted_at: str) -> TrainingConsent:
        record = self._get(consent_id)
        if record.granted_at or record.revoked_at:
            raise ConsentError("consent_state_invalid")
        updated = TrainingConsent(**{**record.__dict__, "granted_at": granted_at})
        self._records[consent_id] = updated
        return updated

    def revoke(self, consent_id: str, revoked_at: str) -> TrainingConsent:
        record = self._get(consent_id)
        if not record.granted_at or record.revoked_at:
            raise ConsentError("consent_not_active")
        updated = TrainingConsent(**{**record.__dict__, "revoked_at": revoked_at})
        self._records[consent_id] = updated
        return updated

    def eligible(self, *, application_id: str, dataset_version_id: str, purpose: str) -> bool:
        return any(record.application_id == application_id and record.dataset_version_id == dataset_version_id and record.purpose == purpose and record.active for record in self._records.values())

    def _get(self, consent_id: str) -> TrainingConsent:
        try:
            return self._records[consent_id]
        except KeyError as error:
            raise ConsentError("consent_not_found") from error
