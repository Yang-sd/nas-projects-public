from __future__ import annotations

import os
import ipaddress
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = 8130
    data_path: Path = Path("data/hub.json")
    log_level: str = "INFO"
    require_auth: bool = False
    max_body_bytes: int = 1_000_000
    trusted_lan_cidrs: tuple[str, ...] = ()

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "Settings":
        values = environ if environ is not None else os.environ
        port = cls._int(values.get("HUB_PORT", str(cls.port)), "HUB_PORT", 1, 65535)
        max_body = cls._int(values.get("HUB_MAX_BODY_BYTES", str(cls.max_body_bytes)), "HUB_MAX_BODY_BYTES", 1, 100_000_000)
        log_level = values.get("HUB_LOG_LEVEL", cls.log_level).upper()
        if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
            raise ValueError("HUB_LOG_LEVEL must be DEBUG, INFO, WARNING or ERROR")
        cidrs = tuple(item.strip() for item in values.get("HUB_TRUSTED_LAN_CIDRS", "").split(",") if item.strip())
        host = values.get("HUB_HOST", cls.host)
        validate_bind_host(host, cidrs)
        return cls(
            host=host,
            port=port,
            data_path=Path(values.get("HUB_DATA_PATH", str(cls.data_path))).expanduser(),
            log_level=log_level,
            require_auth=values.get("HUB_REQUIRE_AUTH", "false").lower() in {"1", "true", "yes"},
            max_body_bytes=max_body,
            trusted_lan_cidrs=cidrs,
        )

    @staticmethod
    def _int(value: str, name: str, minimum: int, maximum: int) -> int:
        try:
            parsed = int(value)
        except ValueError as error:
            raise ValueError(f"{name} must be an integer") from error
        if not minimum <= parsed <= maximum:
            raise ValueError(f"{name} must be between {minimum} and {maximum}")
        return parsed


def validate_bind_host(host: str, trusted_lan_cidrs: tuple[str, ...] = ()) -> str:
    """Allow loopback by default; permit only explicitly trusted private LAN IPs."""

    try:
        address = ipaddress.ip_address(host)
    except ValueError as error:
        raise ValueError("HUB_HOST must be a loopback or private LAN address") from error
    if address.is_loopback:
        return host
    if not trusted_lan_cidrs:
        raise ValueError("HUB_HOST non-loopback requires HUB_TRUSTED_LAN_CIDRS")
    try:
        networks = tuple(ipaddress.ip_network(item, strict=False) for item in trusted_lan_cidrs)
    except ValueError as error:
        raise ValueError("HUB_TRUSTED_LAN_CIDRS contains an invalid network") from error
    if not address.is_private or not any(address in network and network.is_private for network in networks):
        raise ValueError("HUB_HOST must be inside a trusted private LAN CIDR")
    return host
