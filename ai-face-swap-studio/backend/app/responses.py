from typing import Any


def api_success(data: Any, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"ok": True, "data": data, "error": None, "meta": meta or {}}


def api_error(code: str, message: str, details: Any = None) -> dict[str, Any]:
    return {
        "ok": False,
        "data": None,
        "error": {"code": code, "message": message, "details": details},
        "meta": {},
    }
