from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


@dataclass
class Residency:
    model_version_id: str
    memory_bytes: int
    loaded_at: datetime
    last_used_at: datetime
    pinned: bool = False
    warm: bool = False


class ResidencyManager:
    def __init__(self):
        self.items: dict[str, Residency] = {}

    def load(self, model_version_id: str, memory_bytes: int, *, now: datetime | None = None, pinned: bool = False) -> Residency:
        current = now or datetime.now(timezone.utc)
        record = Residency(model_version_id, memory_bytes, current, current, pinned, warm=False)
        self.items[model_version_id] = record
        return record

    def warmup(self, model_version_id: str) -> Residency:
        record = self.items[model_version_id]
        record.warm = True
        return record

    def touch(self, model_version_id: str, *, now: datetime | None = None) -> Residency:
        record = self.items[model_version_id]
        record.last_used_at = now or datetime.now(timezone.utc)
        return record

    def evict_idle(self, *, idle_seconds: int, now: datetime | None = None) -> list[str]:
        current = now or datetime.now(timezone.utc)
        evicted = []
        for model_id, record in list(self.items.items()):
            if not record.pinned and current - record.last_used_at >= timedelta(seconds=idle_seconds):
                evicted.append(model_id)
                del self.items[model_id]
        return evicted
