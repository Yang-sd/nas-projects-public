"""Dataset registry with sample-level provenance and license boundaries."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone


class DatasetError(ValueError):
    pass


_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,255}")
_HASH = re.compile(r"[0-9a-f]{64}")
_USES = {"inference", "evaluation", "training", "redistribution", "commercial"}


@dataclass(frozen=True)
class DatasetSample:
    sample_id: str
    dataset_version_id: str
    source: str
    creator: str
    rights_holder: str
    license: str
    permitted_uses: tuple[str, ...]
    commercial_allowed: bool
    derivative_allowed: bool
    acquired_at: str
    sha256: str
    byte_length: int
    review_status: str = "pending"

    def validate(self) -> "DatasetSample":
        for value, field_name in (
            (self.sample_id, "sample_id"),
            (self.dataset_version_id, "dataset_version_id"),
            (self.creator, "creator"),
            (self.rights_holder, "rights_holder"),
            (self.license, "license"),
        ):
            if not isinstance(value, str) or not _ID.fullmatch(value):
                raise DatasetError(f"{field_name}_invalid")
        if not isinstance(self.source, str) or "://" not in self.source:
            raise DatasetError("source_invalid")
        if not self.permitted_uses or any(use not in _USES for use in self.permitted_uses):
            raise DatasetError("permitted_uses_invalid")
        if not isinstance(self.commercial_allowed, bool) or not isinstance(self.derivative_allowed, bool):
            raise DatasetError("rights_flags_invalid")
        if not _HASH.fullmatch(self.sha256) or self.byte_length < 0:
            raise DatasetError("sample_integrity_invalid")
        try:
            timestamp = datetime.fromisoformat(self.acquired_at.replace("Z", "+00:00"))
        except (TypeError, ValueError) as error:
            raise DatasetError("acquired_at_invalid") from error
        if timestamp.tzinfo is None or timestamp.utcoffset() != timezone.utc.utcoffset(timestamp):
            raise DatasetError("acquired_at_must_be_utc")
        if self.review_status not in {"pending", "approved", "rejected"}:
            raise DatasetError("review_status_invalid")
        return self

    def as_record(self) -> dict[str, object]:
        self.validate()
        return {
            "sampleId": self.sample_id,
            "datasetVersionId": self.dataset_version_id,
            "source": self.source,
            "creator": self.creator,
            "rightsHolder": self.rights_holder,
            "license": self.license,
            "permittedUses": list(self.permitted_uses),
            "commercialAllowed": self.commercial_allowed,
            "derivativeAllowed": self.derivative_allowed,
            "acquiredAt": self.acquired_at,
            "sha256": self.sha256,
            "byteLength": self.byte_length,
            "reviewStatus": self.review_status,
        }


@dataclass
class DatasetVersion:
    dataset_version_id: str
    owner_app: str
    capability: str
    samples: dict[str, DatasetSample] = field(default_factory=dict)


class DatasetRegistry:
    def __init__(self) -> None:
        self._versions: dict[str, DatasetVersion] = {}

    def create_version(self, dataset_version_id: str, owner_app: str, capability: str) -> DatasetVersion:
        if not _ID.fullmatch(dataset_version_id) or not _ID.fullmatch(owner_app) or not _ID.fullmatch(capability):
            raise DatasetError("dataset_identity_invalid")
        if dataset_version_id in self._versions:
            raise DatasetError("dataset_version_exists")
        version = DatasetVersion(dataset_version_id, owner_app, capability)
        self._versions[dataset_version_id] = version
        return version

    def add_sample(self, sample: DatasetSample, *, owner_app: str) -> DatasetSample:
        sample.validate()
        version = self._versions.get(sample.dataset_version_id)
        if not version:
            raise DatasetError("dataset_version_not_found")
        if version.owner_app != owner_app:
            raise DatasetError("dataset_owner_mismatch")
        if sample.sample_id in version.samples:
            raise DatasetError("sample_exists")
        version.samples[sample.sample_id] = sample
        return sample

    def get(self, dataset_version_id: str, requester_app: str) -> DatasetVersion:
        version = self._versions.get(dataset_version_id)
        if not version:
            raise DatasetError("dataset_version_not_found")
        if version.owner_app != requester_app:
            raise DatasetError("dataset_owner_mismatch")
        return version
