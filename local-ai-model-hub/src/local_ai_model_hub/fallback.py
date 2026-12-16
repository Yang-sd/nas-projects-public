from __future__ import annotations

from dataclasses import dataclass

from .domain import Model
from .router_rules import RouteRequest, candidate_allowed


@dataclass(frozen=True)
class FallbackDecision:
    model: Model | None
    attempted: tuple[str, ...]
    rejected: dict[str, tuple[str, ...]]


def choose_with_fallback(models: list[Model], request: RouteRequest, ordered_ids: list[str]) -> FallbackDecision:
    by_id = {model.id: model for model in models}
    rejected: dict[str, tuple[str, ...]] = {}
    attempted = []
    for model_id in ordered_ids:
        attempted.append(model_id)
        model = by_id.get(model_id)
        if model is None:
            rejected[model_id] = ("model_not_found",)
            continue
        allowed, reasons = candidate_allowed(model, request)
        if allowed:
            return FallbackDecision(model, tuple(attempted), rejected)
        rejected[model_id] = reasons
    return FallbackDecision(None, tuple(attempted), rejected)
