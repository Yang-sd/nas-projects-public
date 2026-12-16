from __future__ import annotations

import base64
import copy
import math
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any, Callable, Iterable, TypeVar

from .domain import ValidationError, utc_now


T = TypeVar("T")
SENSITIVE_FIELD_PARTS = ("authorization", "cookie", "password", "secret", "token")
WEB_VITAL_THRESHOLDS = {"LCP": 2500.0, "INP": 200.0, "CLS": 0.1}


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: (
                "[REDACTED]"
                if any(part in key.lower() for part in SENSITIVE_FIELD_PARTS)
                else redact(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact(item) for item in value]
    return copy.deepcopy(value)


def _encode_cursor(offset: int) -> str:
    raw = f"ideas-v2:{offset}".encode("ascii")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    if not isinstance(cursor, str) or len(cursor) > 100:
        raise ValidationError("invalid pagination cursor")
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        decoded = base64.urlsafe_b64decode(padded).decode("ascii")
        prefix, value = decoded.split(":", 1)
        offset = int(value)
    except (ValueError, UnicodeDecodeError) as error:
        raise ValidationError("invalid pagination cursor") from error
    if prefix != "ideas-v2" or offset < 0:
        raise ValidationError("invalid pagination cursor")
    return offset


def paginate(
    items: Iterable[T],
    *,
    limit: int = 50,
    cursor: str | None = None,
    serializer: Callable[[T], Any] | None = None,
) -> dict[str, Any]:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValidationError("pagination limit must be between 1 and 100")
    records = list(items)
    offset = _decode_cursor(cursor)
    if offset > len(records):
        raise ValidationError("pagination cursor is outside the result set")
    selected = records[offset:offset + limit]
    render = serializer or (lambda item: item)
    next_offset = offset + len(selected)
    return {
        "items": [render(item) for item in selected],
        "page": {
            "limit": limit,
            "returned": len(selected),
            "total": len(records),
            "nextCursor": _encode_cursor(next_offset) if next_offset < len(records) else None,
        },
    }


class SlidingWindowRateLimiter:
    def __init__(self, *, limit: int, window_seconds: int) -> None:
        if limit < 1 or window_seconds < 1:
            raise ValueError("rate limit and window must be positive")
        self.limit = limit
        self.window_seconds = window_seconds
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, *, now: float | None = None) -> tuple[bool, int]:
        current = time.monotonic() if now is None else now
        cutoff = current - self.window_seconds
        with self._lock:
            events = self._events[key]
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= self.limit:
                retry_after = max(1, math.ceil(events[0] + self.window_seconds - current))
                return False, retry_after
            events.append(current)
        return True, 0

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


@dataclass(frozen=True)
class RequestMetric:
    method: str
    path: str
    status: int
    duration_ms: float
    request_id: str
    workspace_id: str | None
    recorded_at: str


class OperationsMonitor:
    def __init__(
        self,
        *,
        maximum_request_samples: int = 2000,
        maximum_vital_samples: int = 500,
        ai_cost_alert_usd: float = 10.0,
    ) -> None:
        self._requests: deque[RequestMetric] = deque(maxlen=maximum_request_samples)
        self._web_vitals: dict[str, deque[float]] = {
            name: deque(maxlen=maximum_vital_samples) for name in WEB_VITAL_THRESHOLDS
        }
        self._ai_costs: dict[str, float] = defaultdict(float)
        self.ai_cost_alert_usd = ai_cost_alert_usd
        self._lock = threading.RLock()

    def record_request(
        self,
        method: str,
        path: str,
        status: int,
        duration_ms: float,
        *,
        request_id: str,
        workspace_id: str | None,
    ) -> None:
        with self._lock:
            self._requests.append(
                RequestMetric(
                    method=method,
                    path=path,
                    status=status,
                    duration_ms=max(0.0, float(duration_ms)),
                    request_id=request_id,
                    workspace_id=workspace_id,
                    recorded_at=utc_now(),
                )
            )

    def record_web_vitals(self, metrics: dict[str, Any]) -> dict[str, float]:
        if not isinstance(metrics, dict) or not metrics:
            raise ValidationError("web vitals metrics are required")
        normalized = {}
        for name, value in metrics.items():
            if name not in WEB_VITAL_THRESHOLDS:
                raise ValidationError("unsupported web vital")
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                raise ValidationError("web vital values must be non-negative numbers")
            normalized[name] = float(value)
        with self._lock:
            for name, value in normalized.items():
                self._web_vitals[name].append(value)
        return normalized

    def record_ai_cost(self, workspace_id: str, estimated_cost_usd: float) -> float:
        if not workspace_id or estimated_cost_usd < 0:
            raise ValidationError("workspace and non-negative AI cost are required")
        with self._lock:
            self._ai_costs[workspace_id] += float(estimated_cost_usd)
            return self._ai_costs[workspace_id]

    def snapshot(self, *, queue: dict[str, int] | None = None) -> dict[str, Any]:
        with self._lock:
            requests = list(self._requests)
            vitals = {name: list(values) for name, values in self._web_vitals.items()}
            costs = dict(self._ai_costs)
        read_durations = [
            item.duration_ms for item in requests
            if item.method in {"GET", "HEAD"} and item.path.startswith("/api/")
        ]
        write_durations = [
            item.duration_ms for item in requests
            if item.method in {"POST", "PUT", "PATCH", "DELETE"}
            and item.path.startswith("/api/")
        ]
        vital_summary = {
            name: {
                "samples": len(values),
                "p75": self._percentile(values, 75),
                "budget": WEB_VITAL_THRESHOLDS[name],
            }
            for name, values in vitals.items()
        }
        alerts = []
        for name, summary in vital_summary.items():
            if summary["p75"] is not None and summary["p75"] > summary["budget"]:
                alerts.append({"type": "web_vital_budget", "metric": name})
        for workspace_id, cost in sorted(costs.items()):
            if cost >= self.ai_cost_alert_usd:
                alerts.append({"type": "ai_cost_budget", "workspaceId": workspace_id})
        queue_state = dict(queue or {})
        if queue_state.get("queued", 0) >= 20:
            alerts.append({"type": "queue_backlog", "queued": queue_state["queued"]})
        return {
            "generatedAt": utc_now(),
            "requests": {
                "samples": len(requests),
                "readP95Ms": self._percentile(read_durations, 95),
                "writeP95Ms": self._percentile(write_durations, 95),
                "budgets": {"readP95Ms": 500, "writeP95Ms": 800},
                "errors": sum(item.status >= 500 for item in requests),
            },
            "webVitals": vital_summary,
            "queue": queue_state,
            "aiCost": {
                "alertThresholdUsd": self.ai_cost_alert_usd,
                "workspaceTotalsUsd": costs,
            },
            "alerts": alerts,
        }

    def clear(self) -> None:
        with self._lock:
            self._requests.clear()
            for values in self._web_vitals.values():
                values.clear()
            self._ai_costs.clear()

    @staticmethod
    def _percentile(values: list[float], percentile: int) -> float | None:
        if not values:
            return None
        ordered = sorted(values)
        index = max(0, math.ceil(percentile / 100 * len(ordered)) - 1)
        return round(ordered[index], 2)
