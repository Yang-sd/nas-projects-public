from __future__ import annotations

from dataclasses import dataclass


class PermissionDenied(PermissionError):
    pass


@dataclass(frozen=True)
class PermissionContext:
    application_id: str
    capabilities: frozenset[str]
    model_ids: frozenset[str] = frozenset()
    actions: frozenset[str] = frozenset()


def require_capability(context: PermissionContext, capability: str) -> None:
    if capability not in context.capabilities:
        raise PermissionDenied("capability_not_allowed")


def require_model(context: PermissionContext, model_id: str) -> None:
    if context.model_ids and model_id not in context.model_ids:
        raise PermissionDenied("model_not_allowed")


def require_action(context: PermissionContext, action: str) -> None:
    if action not in context.actions:
        raise PermissionDenied("action_not_allowed")
