from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone


@dataclass
class WorkerRecord:
    worker_id: str
    capabilities: frozenset[str]
    device: str
    heartbeat_at: datetime
    status: str = "ready"
    active_leases: int = 0


class WorkerRegistry:
    def __init__(self):
        self.workers: dict[str, WorkerRecord] = {}

    def register(self, worker_id: str, capabilities: set[str], device: str, *, now: datetime | None = None) -> WorkerRecord:
        if not worker_id.strip() or not capabilities or not device.strip():
            raise ValueError("worker_registration_invalid")
        record = WorkerRecord(worker_id, frozenset(capabilities), device, now or datetime.now(timezone.utc))
        self.workers[worker_id] = record
        return record

    def heartbeat(self, worker_id: str, *, now: datetime | None = None) -> WorkerRecord:
        record = self.workers.get(worker_id)
        if record is None:
            raise KeyError("worker_not_found")
        record.heartbeat_at = now or datetime.now(timezone.utc)
        if record.status == "offline":
            record.status = "ready"
        return record

    def sweep(self, *, now: datetime | None = None, timeout_seconds: int = 90) -> list[str]:
        current = now or datetime.now(timezone.utc)
        removed = []
        for worker_id, record in self.workers.items():
            if current - record.heartbeat_at > timedelta(seconds=timeout_seconds):
                record.status = "offline"
                removed.append(worker_id)
        return removed

    def eligible(self, capability: str, device: str | None = None) -> list[WorkerRecord]:
        return [record for record in self.workers.values() if record.status == "ready" and capability in record.capabilities and (device is None or record.device == device)]
