"""Device and host resource metric snapshots with explicit unavailable fields."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SystemMetrics:
    device_id: str
    cpu_percent: float | None
    memory_used_bytes: int
    memory_available_bytes: int
    gpu_memory_used_bytes: int | None
    gpu_memory_available_bytes: int | None
    temperature_c: float | None
    disk_available_bytes: int
    network_rx_bytes: int | None
    network_tx_bytes: int | None
    measured_at: str

    def validate(self) -> "SystemMetrics":
        if not self.device_id.strip() or not self.measured_at.strip():
            raise ValueError("system_metric_identity_invalid")
        if self.cpu_percent is not None and not 0 <= self.cpu_percent <= 100:
            raise ValueError("cpu_percent_invalid")
        for value, name in ((self.memory_used_bytes, "memory_used"), (self.memory_available_bytes, "memory_available"), (self.disk_available_bytes, "disk_available")):
            if value < 0:
                raise ValueError(f"{name}_invalid")
        for value, name in ((self.gpu_memory_used_bytes, "gpu_memory_used"), (self.gpu_memory_available_bytes, "gpu_memory_available"), (self.network_rx_bytes, "network_rx"), (self.network_tx_bytes, "network_tx")):
            if value is not None and value < 0:
                raise ValueError(f"{name}_invalid")
        if self.temperature_c is not None and not -100 <= self.temperature_c <= 200:
            raise ValueError("temperature_invalid")
        return self

    def as_record(self) -> dict[str, object]:
        self.validate()
        return {
            "deviceId": self.device_id,
            "cpuPercent": self.cpu_percent,
            "memoryUsedBytes": self.memory_used_bytes,
            "memoryAvailableBytes": self.memory_available_bytes,
            "gpuMemoryUsedBytes": self.gpu_memory_used_bytes,
            "gpuMemoryAvailableBytes": self.gpu_memory_available_bytes,
            "temperatureC": self.temperature_c,
            "diskAvailableBytes": self.disk_available_bytes,
            "networkRxBytes": self.network_rx_bytes,
            "networkTxBytes": self.network_tx_bytes,
            "measuredAt": self.measured_at,
        }
