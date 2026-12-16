from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import Any
import hashlib


@dataclass(frozen=True)
class RoutingTelemetry:
    event_id: str
    capability: str
    mode: str
    selected_model_id: str | None
    success: bool
    latency_ms: float | None
    user_choice: str | None
    at: str

    def as_record(self) -> dict[str, Any]:
        record = asdict(self)
        record["selectedModelId"] = record.pop("selected_model_id")
        record["latencyMs"] = record.pop("latency_ms")
        record["userChoice"] = record.pop("user_choice")
        return record


def anonymous_event_id(job_id: str) -> str:
    return hashlib.sha256(job_id.encode()).hexdigest()[:24]


def make_telemetry(job_id: str, capability: str, mode: str, selected_model_id: str | None, success: bool, latency_ms: float | None = None, user_choice: str | None = None) -> RoutingTelemetry:
    return RoutingTelemetry(anonymous_event_id(job_id), capability, mode, selected_model_id, success, latency_ms, user_choice, datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
