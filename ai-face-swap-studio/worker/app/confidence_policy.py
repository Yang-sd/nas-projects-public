"""Conservative quality decision policy for image/video face-swap tasks."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

DecisionKind = Literal["pass", "warn_confirm", "retry_conservative", "fallback_preview", "reject"]


@dataclass(frozen=True)
class QualitySignals:
    detection_score: float
    geometry_valid: bool
    identity_similarity: float | None
    mask_coverage: float
    mask_valid: bool
    output_valid: bool
    temporal_confidence: float | None = None


@dataclass(frozen=True)
class QualityDecision:
    decision: DecisionKind
    reason: str
    retryable: bool
    engine: str
    signals: dict[str, object]

    def as_record(self) -> dict[str, object]:
        return asdict(self)


def decide_quality(
    signals: QualitySignals,
    *,
    engine: str,
    retry_count: int = 0,
    explicit_preview_fallback: bool = False,
) -> QualityDecision:
    """Choose a bounded action; preview fallback is never implicit."""

    if retry_count < 0:
        raise ValueError("retry_count_invalid")
    if not 0 <= signals.detection_score <= 1:
        return _decision("reject", "detection_score_invalid", False, engine, signals)
    if not signals.geometry_valid:
        return _decision("reject", "landmark_geometry_invalid", False, engine, signals)
    if not signals.output_valid:
        return _decision("reject", "output_invalid", False, engine, signals)
    if not signals.mask_valid or not 0.02 <= signals.mask_coverage <= 0.65:
        return _retry_or_reject(signals, engine, retry_count, "mask_quality_low")
    if signals.detection_score < 0.82:
        return _retry_or_reject(signals, engine, retry_count, "detection_confidence_low")
    if signals.temporal_confidence is not None and signals.temporal_confidence < 0.65:
        return _retry_or_reject(signals, engine, retry_count, "temporal_confidence_low")
    if engine == "high-quality-v1":
        similarity = signals.identity_similarity
        if similarity is None:
            return _decision(
                "fallback_preview" if explicit_preview_fallback else "reject",
                "identity_verifier_unavailable",
                False,
                "preview-v3" if explicit_preview_fallback else engine,
                signals,
            )
        if not 0 <= similarity <= 1:
            return _decision("reject", "identity_similarity_invalid", False, engine, signals)
        if similarity < 0.75:
            return _decision("reject", "identity_drift", False, engine, signals)
        if similarity < 0.88:
            return _retry_or_reject(signals, engine, retry_count, "identity_similarity_low")
    return _decision("pass", "quality_signals_passed", False, engine, signals)


def _retry_or_reject(
    signals: QualitySignals,
    engine: str,
    retry_count: int,
    reason: str,
) -> QualityDecision:
    return _decision(
        "retry_conservative" if retry_count == 0 else "reject",
        reason,
        retry_count == 0,
        engine,
        signals,
    )


def _decision(
    decision: DecisionKind,
    reason: str,
    retryable: bool,
    engine: str,
    signals: QualitySignals,
) -> QualityDecision:
    return QualityDecision(
        decision=decision,
        reason=reason,
        retryable=retryable,
        engine=engine,
        signals=asdict(signals),
    )

