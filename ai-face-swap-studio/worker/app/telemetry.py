from __future__ import annotations

from typing import Any

import psutil

from backend.app.config import get_settings

process = psutil.Process()
settings = get_settings()


def resource_snapshot() -> dict[str, Any]:
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage(settings.resolved_storage_root)
    try:
        rss_bytes = process.memory_info().rss
        process_cpu = process.cpu_percent(interval=None)
        open_files = len(process.open_files())
        thread_count = process.num_threads()
        descriptor_count = process.num_fds() if hasattr(process, "num_fds") else None
    except psutil.Error:
        rss_bytes = 0
        process_cpu = 0.0
        open_files = 0
        thread_count = 0
        descriptor_count = None
    return {
        "processRssBytes": rss_bytes,
        "processCpuPercent": process_cpu,
        "processOpenFiles": open_files,
        "processThreads": thread_count,
        "processFileDescriptors": descriptor_count,
        "systemCpuPercent": psutil.cpu_percent(interval=None),
        "systemMemoryPercent": memory.percent,
        "systemMemoryAvailableBytes": memory.available,
        "diskFreeBytes": disk.free,
    }
