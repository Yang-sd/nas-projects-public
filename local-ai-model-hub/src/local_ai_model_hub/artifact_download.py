"""Authorized, short-lived artifact downloads with single-range support."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from .storage_paths import StoragePathError, validate_relative_key


class DownloadError(ValueError):
    pass


class RangeNotSatisfiable(DownloadError):
    pass


@dataclass(frozen=True)
class ByteRange:
    start: int
    end: int
    total: int

    @property
    def length(self) -> int:
        return max(0, self.end - self.start + 1)


@dataclass(frozen=True)
class DownloadResponse:
    status: int
    headers: dict[str, str]
    body: bytes


def parse_range_header(value: str | None, total: int) -> ByteRange:
    if total < 0:
        raise RangeNotSatisfiable("file_size_invalid")
    if not value:
        return ByteRange(0, max(0, total - 1), total)
    if not value.startswith("bytes=") or "," in value:
        raise RangeNotSatisfiable("range_unsupported")
    raw = value[6:].strip()
    if "-" not in raw:
        raise RangeNotSatisfiable("range_invalid")
    start_text, end_text = raw.split("-", 1)
    try:
        if not start_text:
            suffix = int(end_text)
            if suffix <= 0 or total == 0:
                raise RangeNotSatisfiable("range_unsatisfiable")
            start, end = max(0, total - suffix), total - 1
        else:
            start = int(start_text)
            end = total - 1 if not end_text else int(end_text)
            if start < 0 or end < start or start >= total:
                raise RangeNotSatisfiable("range_unsatisfiable")
            end = min(end, total - 1)
    except (TypeError, ValueError) as error:
        raise RangeNotSatisfiable("range_invalid") from error
    return ByteRange(start, end, total)


class DownloadAuthorizer:
    """Stateless HMAC grants; only revoked token IDs are retained in memory."""

    def __init__(self, secret: bytes, *, clock=time.time) -> None:
        if not isinstance(secret, bytes) or len(secret) < 32:
            raise ValueError("download_secret_too_short")
        self._secret = secret
        self._clock = clock
        self._revoked: set[str] = set()

    def issue(
        self,
        artifact_id: str,
        owner_app: str,
        *,
        authorized_app: str | None = None,
        ttl_seconds: int = 300,
    ) -> str:
        if not artifact_id.strip() or not owner_app.strip():
            raise DownloadError("download_identity_required")
        if not 1 <= ttl_seconds <= 3600:
            raise DownloadError("download_ttl_invalid")
        payload = {
            "artifactId": artifact_id,
            "ownerApp": owner_app,
            "authorizedApp": authorized_app,
            "expiresAt": int(self._clock()) + ttl_seconds,
            "tokenId": secrets.token_urlsafe(12),
        }
        encoded = _encode(payload)
        return encoded + "." + _signature(self._secret, encoded)

    def revoke(self, token: str) -> None:
        payload = self._decode(token)
        self._revoked.add(payload["tokenId"])

    def authorize(self, token: str, artifact_id: str, requester_app: str) -> dict[str, object]:
        payload = self._decode(token)
        if payload.get("artifactId") != artifact_id:
            raise DownloadError("download_artifact_mismatch")
        if payload.get("tokenId") in self._revoked:
            raise DownloadError("download_revoked")
        if int(payload.get("expiresAt", 0)) < int(self._clock()):
            raise DownloadError("download_expired")
        if requester_app not in {payload.get("ownerApp"), payload.get("authorizedApp")}:
            raise DownloadError("download_forbidden")
        return payload

    def _decode(self, token: str) -> dict[str, object]:
        try:
            encoded, signature = token.split(".", 1)
            expected = _signature(self._secret, encoded)
            if not hmac.compare_digest(signature, expected):
                raise DownloadError("download_token_invalid")
            payload = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
            if not isinstance(payload, dict) or not payload.get("tokenId"):
                raise DownloadError("download_token_invalid")
            return payload
        except (ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise DownloadError("download_token_invalid") from error


def _encode(payload: dict[str, object]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _signature(secret: bytes, encoded: str) -> str:
    return base64.urlsafe_b64encode(hmac.new(secret, encoded.encode("ascii"), hashlib.sha256).digest()).decode("ascii").rstrip("=")


class ArtifactDownloadService:
    def __init__(self, authorizer: DownloadAuthorizer) -> None:
        self.authorizer = authorizer

    @staticmethod
    def url(base_url: str, artifact_id: str, token: str) -> str:
        if not base_url or not artifact_id.strip():
            raise DownloadError("download_url_invalid")
        return f"{base_url.rstrip('/')}/v1/artifacts/{quote(artifact_id, safe='')}/download?token={quote(token, safe='')}"

    def open(
        self,
        *,
        token: str,
        artifact_id: str,
        requester_app: str,
        root: str | Path,
        storage_key: str,
        expected_sha256: str,
        mime_type: str,
        range_header: str | None = None,
    ) -> DownloadResponse:
        self.authorizer.authorize(token, artifact_id, requester_app)
        try:
            key = validate_relative_key(storage_key)
            if len(expected_sha256) != 64 or any(c not in "0123456789abcdef" for c in expected_sha256):
                raise DownloadError("sha256_invalid")
            resolved_root = Path(root).resolve()
            path = (resolved_root / key).resolve()
            path.relative_to(resolved_root)
        except (StoragePathError, OSError, ValueError) as error:
            raise DownloadError("storage_key_unsafe") from error
        if not path.is_file():
            raise DownloadError("artifact_not_found")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != expected_sha256:
            raise DownloadError("artifact_hash_mismatch")
        data = path.read_bytes()
        byte_range = parse_range_header(range_header, len(data))
        partial = bool(range_header)
        body = data[byte_range.start : byte_range.end + 1] if data else b""
        headers = {
            "Content-Type": mime_type,
            "Content-Length": str(len(body)),
            "Accept-Ranges": "bytes",
            "Cache-Control": "private, no-store",
            "ETag": '"' + expected_sha256 + '"',
        }
        if partial:
            headers["Content-Range"] = f"bytes {byte_range.start}-{byte_range.end}/{byte_range.total}"
        return DownloadResponse(206 if partial else 200, headers, body)
