from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ImagePolicyRequest:
    nsfw_score: float | None = None
    depicts_real_person: bool = False
    consent_evidence: bool = False
    private_source: bool = True
    watermark_requested: bool = True


def decide_image_policy(request: ImagePolicyRequest) -> dict[str, object]:
    reasons: list[str] = []
    if request.nsfw_score is None:
        reasons.append("nsfw_score_missing")
    elif request.nsfw_score >= 0.8:
        reasons.append("nsfw_blocked")
    if request.depicts_real_person and not request.consent_evidence:
        reasons.append("real_person_consent_missing")
    if request.private_source and not request.watermark_requested:
        reasons.append("private_source_watermark_required")
    return {"allowed": not reasons, "reasons": reasons, "watermark": request.watermark_requested or request.private_source}
