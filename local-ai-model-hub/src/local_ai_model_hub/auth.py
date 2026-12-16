from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass


@dataclass
class ApiKeyRecord:
    key_id: str
    application_id: str
    prefix: str
    salt: bytes
    digest: bytes
    algorithm: str = "scrypt"
    status: str = "active"


class ApiKeyManager:
    def __init__(self):
        self.records: dict[str, ApiKeyRecord] = {}

    def create(self, application_id: str) -> tuple[ApiKeyRecord, str]:
        if not application_id.strip():
            raise ValueError("application_id_required")
        plaintext = "hub_" + secrets.token_urlsafe(32)
        salt = secrets.token_bytes(16)
        digest, algorithm = self._derive(plaintext, salt)
        key_id = secrets.token_hex(12)
        record = ApiKeyRecord(key_id, application_id, plaintext[:12], salt, digest, algorithm)
        self.records[key_id] = record
        return record, plaintext

    def verify(self, plaintext: str) -> ApiKeyRecord | None:
        for record in self.records.values():
            if record.status != "active":
                continue
            digest, _ = self._derive(plaintext, record.salt, record.algorithm)
            if hmac.compare_digest(digest, record.digest):
                return record
        return None

    def revoke(self, key_id: str) -> None:
        self.records[key_id].status = "revoked"

    def rotate(self, key_id: str) -> tuple[ApiKeyRecord, str]:
        old = self.records[key_id]
        self.revoke(key_id)
        return self.create(old.application_id)

    @staticmethod
    def _derive(plaintext: str, salt: bytes, algorithm: str | None = None) -> tuple[bytes, str]:
        selected = algorithm or ("scrypt" if hasattr(hashlib, "scrypt") else "pbkdf2-sha256")
        if selected == "scrypt" and hasattr(hashlib, "scrypt"):
            return hashlib.scrypt(plaintext.encode(), salt=salt, n=2**14, r=8, p=1), selected
        if selected == "pbkdf2-sha256":
            return hashlib.pbkdf2_hmac("sha256", plaintext.encode(), salt, 600_000), selected
        raise ValueError("api_key_hash_algorithm_unavailable")
