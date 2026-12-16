from __future__ import annotations

from dataclasses import dataclass

from .resources import ResourceSnapshot


@dataclass(frozen=True)
class ResourceEstimate:
    memory_bytes: int
    disk_bytes: int = 0
    duration_seconds: int = 1


def queue_reason(estimate: ResourceEstimate, snapshot: ResourceSnapshot) -> str | None:
    if not snapshot.has_headroom(estimate.memory_bytes):
        return "insufficient_memory_headroom"
    if snapshot.disk_available_bytes < estimate.disk_bytes:
        return "insufficient_disk_space"
    return None
