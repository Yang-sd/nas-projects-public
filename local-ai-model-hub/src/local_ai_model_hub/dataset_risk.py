"""PII, rights, duplicate and corruption risk scanning for dataset samples."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .dataset_import import DatasetImportError, validate_sample
from .datasets import DatasetSample


@dataclass(frozen=True)
class RiskIssue:
    code: str
    severity: str
    blocked: bool
    count: int = 1


@dataclass(frozen=True)
class RiskReport:
    sample_id: str
    issues: tuple[RiskIssue, ...]

    @property
    def blocked(self) -> bool:
        return any(issue.blocked for issue in self.issues)

    def as_record(self) -> dict[str, object]:
        return {
            "sampleId": self.sample_id,
            "blocked": self.blocked,
            "issues": [
                {"code": item.code, "severity": item.severity, "blocked": item.blocked, "count": item.count}
                for item in self.issues
            ],
        }


_EMAIL = re.compile(r"\b[^\s@]+@[^\s@]+\.[^\s@]+\b")
_PHONE = re.compile(r"(?<!\d)(?:\+?\d[\d ()-]{7,}\d)(?!\d)")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")


class DatasetRiskScanner:
    def scan(
        self,
        sample: DatasetSample,
        data: bytes,
        *,
        modality: str,
        mime_type: str,
        seen_hashes: set[str] | None = None,
    ) -> RiskReport:
        issues: list[RiskIssue] = []
        try:
            validate_sample(modality, data, mime_type)
        except DatasetImportError as error:
            issues.append(RiskIssue(str(error), "high", True))
        if sample.review_status != "approved" or "training" not in sample.permitted_uses:
            issues.append(RiskIssue("training_rights_unapproved", "high", True))
        if seen_hashes is not None:
            if sample.sha256 in seen_hashes:
                issues.append(RiskIssue("duplicate_hash", "medium", False))
            seen_hashes.add(sample.sha256)
        if modality == "text":
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                text = ""
            for pattern, code in ((_EMAIL, "pii_email"), (_PHONE, "pii_phone"), (_CARD, "pii_card")):
                count = len(pattern.findall(text))
                if count:
                    issues.append(RiskIssue(code, "high", True, count))
            if len(text.strip()) < 2:
                issues.append(RiskIssue("text_anomalously_short", "medium", False))
        if not data:
            issues.append(RiskIssue("sample_empty", "high", True))
        return RiskReport(sample.sample_id, tuple(issues))
