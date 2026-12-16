from __future__ import annotations


SUPPORTED_VERSIONS = {"v1"}


def negotiate_version(requested: str | None) -> str:
    version = (requested or "v1").lower().strip()
    if version not in SUPPORTED_VERSIONS:
        raise ValueError("api_version_unsupported")
    return version


def deprecation_headers(version: str) -> dict[str, str]:
    negotiate_version(version)
    return {"API-Version": version, "Deprecation": "false"}


def negotiate_capabilities(client: set[str], server: set[str]) -> set[str]:
    return client & server
