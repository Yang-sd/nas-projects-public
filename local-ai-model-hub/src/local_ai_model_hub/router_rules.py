from __future__ import annotations

from dataclasses import dataclass

from .domain import Capability, DispatchMode, Model


@dataclass(frozen=True)
class RouteRequest:
    capability: Capability
    mode: DispatchMode
    required_device: str | None = None
    explicit_model_id: str | None = None


def candidate_allowed(model: Model, request: RouteRequest) -> tuple[bool, tuple[str, ...]]:
    reasons: list[str] = []
    if not model.enabled or model.rollout_percent <= 0:
        reasons.append("model_not_available")
    if not model.license_reviewed:
        reasons.append("license_not_reviewed")
    if request.capability not in model.capabilities:
        reasons.append("capability_mismatch")
    if request.mode is DispatchMode.PRIVACY and not model.local:
        reasons.append("privacy_requires_local")
    if request.required_device and model.device not in {"any", request.required_device}:
        reasons.append("device_mismatch")
    if request.explicit_model_id and model.id != request.explicit_model_id:
        reasons.append("explicit_model_mismatch")
    return not reasons, tuple(reasons)
