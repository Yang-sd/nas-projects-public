from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MappingResult:
    parameters: dict[str, Any]
    dropped: dict[str, str]


def map_parameters(parameters: dict[str, Any], supported: set[str], aliases: dict[str, str] | None = None) -> MappingResult:
    aliases = aliases or {}
    mapped: dict[str, Any] = {}
    dropped: dict[str, str] = {}
    for key, value in parameters.items():
        target = aliases.get(key, key)
        if target not in supported:
            dropped[key] = "provider_unsupported"
            continue
        mapped[target] = value
    return MappingResult(mapped, dropped)
