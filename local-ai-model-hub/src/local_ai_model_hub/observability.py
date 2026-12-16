from __future__ import annotations

import re
import uuid
from typing import Any


TRACE_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
SECRET_PATTERN = re.compile(r"(?i)(bearer|basic|api[_-]?key|token|password)=?\s*[^\s,;]+")
PII_PATTERN = re.compile(r"\b[^\s@]+@[^\s@]+\.[^\s@]+\b|(?<!\d)(?:\+?\d[\d -]{7,}\d)(?!\d)")
PATH_PATTERN = re.compile(r"(?<![A-Za-z0-9])(?:/Users/|/var/|/private/|/tmp/)[^\s,;]+")
SENSITIVE_FIELDS = {"prompt", "content", "input", "messages", "path", "storagekey", "token", "apikey", "password", "secret", "authorization"}


def trace_id(candidate: str | None = None) -> str:
    value = str(candidate or "").strip()
    return value if TRACE_PATTERN.fullmatch(value) else uuid.uuid4().hex


def redact(message: str) -> str:
    value = SECRET_PATTERN.sub(lambda match: match.group(1) + "=[REDACTED]", str(message))
    value = PATH_PATTERN.sub("[PATH]", value)
    return PII_PATTERN.sub("[PII]", value)


def redact_fields(fields: Any) -> Any:
    """Recursively redact sensitive mapping keys without changing safe metadata."""

    if isinstance(fields, dict):
        return {
            key: "[REDACTED]" if str(key).lower().replace("_", "") in SENSITIVE_FIELDS else redact_fields(value)
            for key, value in fields.items()
        }
    if isinstance(fields, list):
        return [redact_fields(value) for value in fields]
    if isinstance(fields, tuple):
        return tuple(redact_fields(value) for value in fields)
    if isinstance(fields, str):
        return redact(fields)
    return fields


def error_payload(error: Exception, request_trace_id: str) -> dict[str, Any]:
    message = redact(str(error))
    return {
        "error": type(error).__name__,
        "code": message.split(":", 1)[0] if ":" in message else type(error).__name__,
        "message": message,
        "traceId": request_trace_id,
    }


def log_context(request_trace_id: str, **fields: Any) -> dict[str, Any]:
    return {"traceId": request_trace_id, **redact_fields(fields)}
