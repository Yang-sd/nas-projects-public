from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TextEvent:
    event_id: int
    event_type: str
    data: dict[str, Any]


class TextEventLog:
    def __init__(self):
        self._events: list[TextEvent] = []

    def append(self, event_type: str, data: dict[str, Any]) -> TextEvent:
        event = TextEvent(len(self._events) + 1, event_type, dict(data))
        self._events.append(event)
        return event

    def resume(self, last_event_id: int | None = None) -> tuple[TextEvent, ...]:
        offset = int(last_event_id or 0)
        if offset < 0:
            raise ValueError("last_event_id_invalid")
        return tuple(event for event in self._events if event.event_id > offset)

    def partial_text(self) -> str:
        return "".join(str(event.data.get("text", "")) for event in self._events if event.event_type == "text.delta")
