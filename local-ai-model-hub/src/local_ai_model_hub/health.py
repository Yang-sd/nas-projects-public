"""Health, readiness, liveness and dependency degradation states."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DependencyStatus:
    name: str
    required: bool
    reachable: bool
    detail: str = ""


class HealthEvaluator:
    def liveness(self) -> dict[str, object]:
        return {"status": "alive"}

    def evaluate(self, dependencies: tuple[DependencyStatus, ...]) -> dict[str, object]:
        failures = [item.name for item in dependencies if item.required and not item.reachable]
        degraded = [item.name for item in dependencies if not item.required and not item.reachable]
        status = "not_ready" if failures else "degraded" if degraded else "ready"
        return {
            "status": status,
            "ready": status == "ready",
            "requiredFailures": failures,
            "optionalDegraded": degraded,
            "dependencies": [{"name": item.name, "required": item.required, "reachable": item.reachable, "detail": item.detail} for item in dependencies],
        }
