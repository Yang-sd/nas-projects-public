"""Alert routing, silences and incident review records."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Silence:
    silence_id: str
    code: str
    starts_at: str
    ends_at: str
    reason: str


@dataclass
class Incident:
    incident_id: str
    severity: str
    title: str
    started_at: str
    status: str = "open"
    timeline: list[str] = field(default_factory=list)
    root_cause: str | None = None
    corrective_actions: tuple[str, ...] = ()


class IncidentBook:
    def __init__(self) -> None:
        self.silences: dict[str, Silence] = {}
        self.incidents: dict[str, Incident] = {}

    def silence(self, record: Silence) -> None:
        if not record.silence_id.strip() or not record.code.strip() or not record.reason.strip() or record.ends_at <= record.starts_at:
            raise ValueError("silence_invalid")
        self.silences[record.silence_id] = record

    def open(self, incident_id: str, severity: str, title: str, started_at: str) -> Incident:
        if incident_id in self.incidents or severity not in {"low", "medium", "high", "critical"} or not title.strip():
            raise ValueError("incident_invalid")
        incident = Incident(incident_id, severity, title, started_at)
        self.incidents[incident_id] = incident
        return incident

    def append(self, incident_id: str, event: str) -> Incident:
        incident = self.incidents[incident_id]
        if incident.status != "open" or not event.strip():
            raise ValueError("incident_closed_or_event_invalid")
        incident.timeline.append(event[:500])
        return incident

    def close(self, incident_id: str, root_cause: str, actions: tuple[str, ...]) -> Incident:
        incident = self.incidents[incident_id]
        if incident.status != "open" or not root_cause.strip() or not actions:
            raise ValueError("incident_review_incomplete")
        incident.status = "closed"
        incident.root_cause = root_cause
        incident.corrective_actions = actions
        return incident
