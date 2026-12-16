"""LoRA registry, base compatibility and activation gates."""

from __future__ import annotations

import re
from dataclasses import dataclass


class LoraError(ValueError):
    pass


_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,255}")
_HASH = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class EvaluationReport:
    report_id: str
    lora_id: str
    cases: int
    metrics: dict[str, float | None]
    human_review_status: str = "pending"

    def validate(self) -> "EvaluationReport":
        if not _ID.fullmatch(self.report_id) or not _ID.fullmatch(self.lora_id):
            raise LoraError("evaluation_identity_invalid")
        if self.cases < 0 or any(value is not None and (not isinstance(value, (int, float)) or value < 0) for value in self.metrics.values()):
            raise LoraError("evaluation_metrics_invalid")
        if self.human_review_status not in {"pending", "approved", "rejected"}:
            raise LoraError("human_review_status_invalid")
        return self


@dataclass(frozen=True)
class LoraRecord:
    lora_id: str
    version: str
    base_model_version_id: str
    capabilities: tuple[str, ...]
    weights_sha256: str
    dataset_version_id: str
    license_review_status: str = "pending"
    evaluation_report_id: str | None = None
    lifecycle: str = "standby"

    def validate(self) -> "LoraRecord":
        for value, field_name in ((self.lora_id, "lora_id"), (self.version, "version"), (self.base_model_version_id, "base_model_version_id"), (self.dataset_version_id, "dataset_version_id")):
            if not _ID.fullmatch(value):
                raise LoraError(f"{field_name}_invalid")
        if not self.capabilities or any(not _ID.fullmatch(value) for value in self.capabilities):
            raise LoraError("capabilities_invalid")
        if not _HASH.fullmatch(self.weights_sha256):
            raise LoraError("weights_sha256_invalid")
        if self.license_review_status not in {"pending", "approved", "rejected"}:
            raise LoraError("license_review_status_invalid")
        if self.lifecycle not in {"standby", "active", "quarantined", "rolled_back"}:
            raise LoraError("lifecycle_invalid")
        return self


class LoraRegistry:
    def __init__(self) -> None:
        self._records: dict[str, LoraRecord] = {}
        self._reports: dict[str, EvaluationReport] = {}

    def register(self, record: LoraRecord) -> LoraRecord:
        record.validate()
        if record.lora_id in self._records:
            raise LoraError("lora_version_immutable")
        self._records[record.lora_id] = record
        return record

    def add_evaluation(self, report: EvaluationReport) -> EvaluationReport:
        report.validate()
        if report.report_id in self._reports:
            raise LoraError("evaluation_immutable")
        if report.lora_id not in self._records:
            raise LoraError("lora_not_found")
        self._reports[report.report_id] = report
        return report

    def review_license(self, lora_id: str, status: str) -> LoraRecord:
        record = self._records.get(lora_id)
        if not record:
            raise LoraError("lora_not_found")
        if status not in {"pending", "approved", "rejected"}:
            raise LoraError("license_review_status_invalid")
        updated = LoraRecord(**{**record.__dict__, "license_review_status": status})
        self._records[lora_id] = updated
        return updated

    def attach_evaluation(self, lora_id: str, report_id: str) -> LoraRecord:
        record = self._records.get(lora_id)
        if not record:
            raise LoraError("lora_not_found")
        if report_id not in self._reports or self._reports[report_id].lora_id != lora_id:
            raise LoraError("evaluation_not_found")
        updated = LoraRecord(**{**record.__dict__, "evaluation_report_id": report_id})
        self._records[lora_id] = updated
        return updated

    def review_evaluation(self, report_id: str, status: str) -> EvaluationReport:
        report = self._reports.get(report_id)
        if not report:
            raise LoraError("evaluation_not_found")
        if status not in {"pending", "approved", "rejected"}:
            raise LoraError("human_review_status_invalid")
        updated = EvaluationReport(**{**report.__dict__, "human_review_status": status})
        self._reports[report_id] = updated
        return updated

    def compatibility(self, lora_id: str, model_version_id: str, capability: str) -> dict[str, object]:
        record = self._records.get(lora_id)
        if not record:
            return {"compatible": False, "reasons": ["lora_not_found"]}
        reasons = []
        if record.base_model_version_id != model_version_id:
            reasons.append("base_model_version_mismatch")
        if capability not in record.capabilities:
            reasons.append("capability_mismatch")
        if record.license_review_status != "approved":
            reasons.append("license_not_approved")
        return {"compatible": not reasons, "reasons": reasons}

    def activate(self, lora_id: str) -> LoraRecord:
        record = self._records.get(lora_id)
        if not record:
            raise LoraError("lora_not_found")
        if record.license_review_status != "approved":
            raise LoraError("license_not_approved")
        if not record.evaluation_report_id or record.evaluation_report_id not in self._reports:
            raise LoraError("evaluation_required")
        if self._reports[record.evaluation_report_id].human_review_status != "approved":
            raise LoraError("evaluation_not_approved")
        updated = LoraRecord(**{**record.__dict__, "lifecycle": "active"})
        self._records[lora_id] = updated
        return updated
