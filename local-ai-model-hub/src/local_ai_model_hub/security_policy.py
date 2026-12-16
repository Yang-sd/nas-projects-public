"""TLS, origin and TOTP policy primitives for the gateway/proxy boundary."""

from __future__ import annotations

import base64
import hashlib
import hmac
import struct
import time
from dataclasses import dataclass


class SecurityPolicyError(ValueError):
    pass


@dataclass(frozen=True)
class SecurityPolicy:
    environment: str = "development"
    tls_cert_path: str | None = None
    tls_key_path: str | None = None
    allowed_origins: tuple[str, ...] = ()
    admin_totp_secret: str | None = None

    def validate(self) -> "SecurityPolicy":
        if self.environment not in {"development", "test", "staging", "production"}:
            raise SecurityPolicyError("environment_invalid")
        if self.environment == "production" and (not self.tls_cert_path or not self.tls_key_path):
            raise SecurityPolicyError("production_tls_required")
        if any(not origin.startswith("https://") for origin in self.allowed_origins):
            raise SecurityPolicyError("origin_must_use_https")
        if self.admin_totp_secret and len(self.admin_totp_secret) < 16:
            raise SecurityPolicyError("totp_secret_too_short")
        return self

    def origin_allowed(self, origin: str) -> bool:
        return origin in self.allowed_origins

    def admin_authorized(self, origin: str, code: str, *, now: int | None = None) -> bool:
        if not self.origin_allowed(origin):
            return False
        if not self.admin_totp_secret:
            return self.environment != "production"
        return verify_totp(self.admin_totp_secret, code, now=now)


def verify_totp(secret: str, code: str, *, now: int | None = None, window: int = 1) -> bool:
    if not isinstance(code, str) or len(code) != 6 or not code.isdigit() or window < 0:
        return False
    try:
        key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8), casefold=True)
    except (ValueError, TypeError):
        return False
    counter = int((time.time() if now is None else now) // 30)
    for offset in range(-window, window + 1):
        message = struct.pack(">Q", counter + offset)
        digest = hmac.new(key, message, hashlib.sha1).digest()
        index = digest[-1] & 0x0F
        value = (struct.unpack(">I", digest[index : index + 4])[0] & 0x7FFFFFFF) % 1_000_000
        if hmac.compare_digest(f"{value:06d}", code):
            return True
    return False
