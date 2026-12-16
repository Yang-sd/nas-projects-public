from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ResourceSnapshot:
    device_id: str
    memory_used_bytes: int
    memory_available_bytes: int
    gpu_memory_used_bytes: int | None
    gpu_memory_available_bytes: int | None
    temperature_c: float | None
    disk_available_bytes: int
    model_residencies: tuple[str, ...] = ()

    def has_headroom(self, required_bytes: int, *, margin_percent: int = 20) -> bool:
        if required_bytes < 1 or not 0 <= margin_percent < 100:
            raise ValueError("resource_headroom_invalid")
        available = self.gpu_memory_available_bytes if self.gpu_memory_available_bytes is not None else self.memory_available_bytes
        return available >= required_bytes * (100 + margin_percent) / 100
