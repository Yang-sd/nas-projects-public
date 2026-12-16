from __future__ import annotations

from dataclasses import dataclass


class OffloadProfileError(ValueError):
    pass


@dataclass(frozen=True)
class OffloadProfile:
    quantization: str
    device_memory_gib: float
    cpu_offload: bool = False
    disk_offload: bool = False
    max_resolution: int = 1024
    batch_size: int = 1


def validate_offload_profile(profile: OffloadProfile) -> OffloadProfile:
    if profile.quantization not in {"fp16", "int8", "int4"}:
        raise OffloadProfileError("quantization_invalid")
    if profile.device_memory_gib <= 0:
        raise OffloadProfileError("device_memory_invalid")
    if profile.disk_offload and not profile.cpu_offload:
        raise OffloadProfileError("disk_offload_requires_cpu_offload")
    if profile.max_resolution < 64 or profile.max_resolution > 8192:
        raise OffloadProfileError("resolution_invalid")
    if not 1 <= profile.batch_size <= 16:
        raise OffloadProfileError("batch_invalid")
    return profile
