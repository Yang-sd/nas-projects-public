from __future__ import annotations

from typing import Any


class LicenseReviewError(ValueError):
    pass


REQUIRED_REVIEW_FIELDS = (
    "reviewId", "candidateId", "reviewer", "reviewedAt", "purpose",
    "codeLicense", "weightsLicense", "commercialUse", "evidenceAttachments", "decision",
)


def validate_review(review: dict[str, Any]) -> dict[str, Any]:
    missing = [field for field in REQUIRED_REVIEW_FIELDS if field not in review]
    if missing:
        raise LicenseReviewError("review_missing:" + ",".join(missing))
    if review["decision"] not in {"allowed", "blocked", "needs_more_evidence"}:
        raise LicenseReviewError("review_decision_invalid")
    if not isinstance(review["evidenceAttachments"], list):
        raise LicenseReviewError("evidence_attachments_must_be_list")
    if review["decision"] == "allowed":
        for field in ("reviewer", "reviewedAt", "purpose", "codeLicense", "weightsLicense", "commercialUse"):
            if not str(review[field]).strip() or str(review[field]).lower() == "unknown":
                raise LicenseReviewError("allowed_review_missing:" + field)
        if not review["evidenceAttachments"]:
            raise LicenseReviewError("allowed_review_requires_evidence")
    return review
