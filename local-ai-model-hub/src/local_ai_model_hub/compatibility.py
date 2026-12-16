from __future__ import annotations

from typing import Any


def check_compatibility(manifest: dict[str, Any], device: dict[str, Any]) -> dict[str, Any]:
    requirements = manifest.get("requirements", {})
    reasons: list[str] = []
    architecture = device.get("architecture")
    if requirements.get("architectures") and architecture not in requirements["architectures"]:
        reasons.append("architecture_mismatch")
    backend = requirements.get("backend")
    if backend and backend not in set(device.get("backends", [])):
        reasons.append("backend_unavailable")
    minimum_memory = requirements.get("minMemoryGiB")
    if minimum_memory is not None and float(device.get("memoryGiB", 0)) < float(minimum_memory):
        reasons.append("insufficient_memory")
    runtime = requirements.get("runtime")
    if runtime and runtime not in set(device.get("runtimes", [])):
        reasons.append("runtime_unavailable")
    if manifest.get("status") != "active":
        reasons.append("manifest_not_active")
    return {"compatible": not reasons, "reasons": reasons}
