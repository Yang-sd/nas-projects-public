"""Minimal audit events and bounded abuse/high-risk alerts."""

from __future__ import annotations

from dataclasses import dataclass

from .observability import redact_fields


@dataclass(frozen=True)
class AuditEvent:
    event_id: str
    at: str
    actor: str
    application_id: str
    action: str
    resource_type: str
    resource_id: str | None
    decision: str
    trace_id: str
    details: dict[str, object]

    def as_record(self) -> dict[str, object]:
        return {
            "eventId": self.event_id,
            "at": self.at,
            "actor": self.actor,
            "applicationId": self.application_id,
            "action": self.action,
            "resourceType": self.resource_type,
            "resourceId": self.resource_id,
            "decision": self.decision,
            "traceId": self.trace_id,
            "details": redact_fields(self.details),
        }


@dataclass(frozen=True)
class Alert:
    alert_id: str
    code: str
    severity: str
    subject: str
    at: str
    count: int
    muted: bool = False


class AuditAlertLog:
    def __init__(self, *, window_seconds: int = 300, download_fail_threshold: int = 5, key_fail_threshold: int = 5, mute_seconds: int = 300) -> None:
        self.window_seconds = window_seconds
        self.download_fail_threshold = download_fail_threshold
        self.key_fail_threshold = key_fail_threshold
        self.mute_seconds = mute_seconds
        self.events: list[AuditEvent] = []
        self.alerts: list[Alert] = []
        self._counters: dict[tuple[str, str], list[float]] = {}
        self._last_alert: dict[tuple[str, str], float] = {}

    def append(self, event: AuditEvent) -> AuditEvent:
        self.events.append(AuditEvent(**{**event.__dict__, "details": redact_fields(event.details)}))
        return self.events[-1]

    def observe(self, code: str, subject: str, *, at: float, at_text: str, event_id: str) -> Alert | None:
        threshold = self.download_fail_threshold if code == "download_failure" else self.key_fail_threshold if code == "api_key_failure" else 1
        key = (code, subject)
        timestamps = [item for item in self._counters.setdefault(key, []) if at - item <= self.window_seconds]
        timestamps.append(at)
        self._counters[key] = timestamps
        if len(timestamps) < threshold:
            return None
        last = self._last_alert.get(key, -float("inf"))
        muted = at - last < self.mute_seconds
        alert = Alert(event_id, code, "high" if code in {"api_key_failure", "high_risk_block"} else "medium", subject, at_text, len(timestamps), muted)
        if not muted:
            self.alerts.append(alert)
            self._last_alert[key] = at
        return alert
