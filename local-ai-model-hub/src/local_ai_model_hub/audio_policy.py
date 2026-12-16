from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AudioPolicyRequest:
    copyrighted_lyrics: bool = False
    lyrics_license_evidence: bool = False
    copyrighted_melody: bool = False
    melody_license_evidence: bool = False
    recording_contains_person: bool = False
    recording_consent_evidence: bool = False
    voice_clone: bool = False
    voice_consent_evidence: bool = False
    living_artist_imitation: bool = False


def decide_audio_policy(request: AudioPolicyRequest) -> dict[str, object]:
    reasons: list[str] = []
    if request.copyrighted_lyrics and not request.lyrics_license_evidence:
        reasons.append("lyrics_license_missing")
    if request.copyrighted_melody and not request.melody_license_evidence:
        reasons.append("melody_license_missing")
    if request.recording_contains_person and not request.recording_consent_evidence:
        reasons.append("recording_consent_missing")
    if request.voice_clone and not request.voice_consent_evidence:
        reasons.append("voice_consent_missing")
    if request.living_artist_imitation:
        reasons.append("living_artist_imitation_blocked")
    return {"allowed": not reasons, "reasons": reasons}
