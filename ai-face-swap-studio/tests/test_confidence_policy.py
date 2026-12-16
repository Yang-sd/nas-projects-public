import pytest

from worker.app.confidence_policy import QualitySignals, decide_quality


def signals(**overrides: object) -> QualitySignals:
    values: dict[str, object] = {
        "detection_score": 0.95,
        "geometry_valid": True,
        "identity_similarity": 0.94,
        "mask_coverage": 0.22,
        "mask_valid": True,
        "output_valid": True,
        "temporal_confidence": 0.9,
    }
    values.update(overrides)
    return QualitySignals(**values)


def test_high_quality_passes_only_with_identity_signal() -> None:
    decision = decide_quality(signals(), engine="high-quality-v1")
    assert (decision.decision, decision.reason, decision.engine) == (
        "pass",
        "quality_signals_passed",
        "high-quality-v1",
    )


def test_missing_identity_verifier_rejects_without_explicit_preview() -> None:
    decision = decide_quality(
        signals(identity_similarity=None), engine="high-quality-v1"
    )
    assert (decision.decision, decision.engine) == ("reject", "high-quality-v1")

    explicit = decide_quality(
        signals(identity_similarity=None),
        engine="high-quality-v1",
        explicit_preview_fallback=True,
    )
    assert (explicit.decision, explicit.engine) == ("fallback_preview", "preview-v3")


def test_low_identity_retries_once_then_rejects() -> None:
    first = decide_quality(
        signals(identity_similarity=0.82), engine="high-quality-v1", retry_count=0
    )
    second = decide_quality(
        signals(identity_similarity=0.82), engine="high-quality-v1", retry_count=1
    )
    assert (first.decision, first.retryable) == ("retry_conservative", True)
    assert (second.decision, second.retryable) == ("reject", False)


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("geometry_valid", False, "landmark_geometry_invalid"),
        ("mask_valid", False, "mask_quality_low"),
        ("output_valid", False, "output_invalid"),
        ("temporal_confidence", 0.4, "temporal_confidence_low"),
    ],
)
def test_invalid_quality_signal_has_bounded_action(field: str, value: object, reason: str) -> None:
    decision = decide_quality(signals(**{field: value}), engine="landmark-preview-v1")
    assert decision.reason == reason
    assert decision.decision in {"reject", "retry_conservative"}


def test_invalid_ranges_are_rejected() -> None:
    assert decide_quality(signals(detection_score=2), engine="preview-v3").reason == (
        "detection_score_invalid"
    )
    with pytest.raises(ValueError, match="retry_count_invalid"):
        decide_quality(signals(), engine="preview-v3", retry_count=-1)

