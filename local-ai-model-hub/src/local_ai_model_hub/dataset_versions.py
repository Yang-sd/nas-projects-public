"""Immutable dataset snapshots, deterministic splits and deletion maps."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from .datasets import DatasetError, DatasetSample


class DatasetVersionError(ValueError):
    pass


@dataclass(frozen=True)
class FrozenDatasetVersion:
    dataset_version_id: str
    split_seed: int
    sample_ids: tuple[str, ...]
    train_ids: tuple[str, ...]
    validation_ids: tuple[str, ...]
    revision_hash: str

    def as_record(self, deletion_map: dict[str, dict[str, str]] | None = None) -> dict[str, object]:
        return {
            "datasetVersionId": self.dataset_version_id,
            "splitSeed": self.split_seed,
            "sampleIds": list(self.sample_ids),
            "trainIds": list(self.train_ids),
            "validationIds": list(self.validation_ids),
            "revisionHash": self.revision_hash,
            "deletionMap": dict(deletion_map or {}),
        }


class DatasetVersionStore:
    def __init__(self) -> None:
        self._versions: dict[str, FrozenDatasetVersion] = {}
        self._samples: dict[str, tuple[DatasetSample, ...]] = {}
        self._deletions: dict[str, dict[str, dict[str, str]]] = {}

    def freeze(self, dataset_version_id: str, samples: list[DatasetSample], *, split_seed: int = 0, validation_fraction: float = 0.2) -> FrozenDatasetVersion:
        if not dataset_version_id.strip() or dataset_version_id in self._versions:
            raise DatasetVersionError("dataset_version_immutable")
        if isinstance(split_seed, bool) or not isinstance(split_seed, int) or split_seed < 0:
            raise DatasetVersionError("split_seed_invalid")
        if not 0 < validation_fraction < 1:
            raise DatasetVersionError("validation_fraction_invalid")
        if not samples:
            raise DatasetVersionError("samples_required")
        ids = [sample.sample_id for sample in samples]
        if len(set(ids)) != len(ids):
            raise DatasetVersionError("sample_ids_duplicate")
        try:
            for sample in samples:
                sample.validate()
        except DatasetError as error:
            raise DatasetVersionError("sample_invalid") from error
        ordered = sorted(samples, key=lambda item: hashlib.sha256(f"{split_seed}:{item.sample_id}".encode()).hexdigest())
        validation_count = max(1, round(len(ordered) * validation_fraction)) if len(ordered) > 1 else 0
        validation = tuple(item.sample_id for item in ordered[:validation_count])
        train = tuple(item.sample_id for item in ordered[validation_count:])
        sample_ids = tuple(item.sample_id for item in ordered)
        revision_hash = hashlib.sha256("|".join(sample_ids).encode()).hexdigest()
        frozen = FrozenDatasetVersion(dataset_version_id, split_seed, sample_ids, train, validation, revision_hash)
        self._versions[dataset_version_id] = frozen
        self._samples[dataset_version_id] = tuple(samples)
        self._deletions[dataset_version_id] = {}
        return frozen

    def mark_deleted(self, dataset_version_id: str, sample_id: str, *, reason: str, replacement_sample_id: str | None = None) -> dict[str, str]:
        if dataset_version_id not in self._versions:
            raise DatasetVersionError("dataset_version_not_found")
        if sample_id not in self._versions[dataset_version_id].sample_ids:
            raise DatasetVersionError("sample_not_found")
        if not reason.strip():
            raise DatasetVersionError("deletion_reason_required")
        record = {"reason": reason, "status": "deleted"}
        if replacement_sample_id:
            record["replacementSampleId"] = replacement_sample_id
        self._deletions[dataset_version_id][sample_id] = record
        return dict(record)

    def get(self, dataset_version_id: str) -> FrozenDatasetVersion:
        try:
            return self._versions[dataset_version_id]
        except KeyError as error:
            raise DatasetVersionError("dataset_version_not_found") from error

    def record(self, dataset_version_id: str) -> dict[str, object]:
        version = self.get(dataset_version_id)
        return version.as_record(self._deletions[dataset_version_id])
