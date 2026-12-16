"""Copyright, identity and voice-safety policy decisions."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ContentPolicyRequest:
    copyrighted_material: bool = False
    copyright_evidence: bool = False
    named_living_author_style: bool = False
    named_living_artist_style: bool = False
    real_person_depicted: bool = False
    real_person_consent: bool = False
    voice_clone_requested: bool = False
    voice_consent: bool = False
    synthetic_disclosure: bool = True


def decide_content_policy(request: ContentPolicyRequest) -> dict[str, object]:
    reasons: list[str] = []
    if request.copyrighted_material and not request.copyright_evidence:
        reasons.append("copyright_evidence_missing")
    if request.named_living_author_style:
        reasons.append("living_author_style_blocked")
    if request.named_living_artist_style:
        reasons.append("living_artist_style_blocked")
    if request.real_person_depicted and not request.real_person_consent:
        reasons.append("real_person_consent_missing")
    if request.voice_clone_requested and not request.voice_consent:
        reasons.append("voice_consent_missing")
    if (request.real_person_depicted or request.voice_clone_requested) and not request.synthetic_disclosure:
        reasons.append("synthetic_disclosure_required")
    return {
        "allowed": not reasons,
        "reasons": reasons,
        "requiresDisclosure": request.real_person_depicted or request.voice_clone_requested,
        "watermarkRequired": request.real_person_depicted or request.voice_clone_requested,
    }
