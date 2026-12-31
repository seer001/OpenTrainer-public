"""Structured API errors and JSON-safety helpers."""

from __future__ import annotations

import math
import uuid
from datetime import date, datetime
from typing import Any

from fastapi.responses import JSONResponse


class ApiError(Exception):
    """Expected application error rendered using the v1 error envelope."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


def ensure_json_safe(value: Any) -> Any:
    """Validate/normalize JSON values; reject NaN and infinities explicitly."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("JSON numeric values must be finite")
        return value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, BaseException):
        # Pydantic validation contexts can contain the original ValueError.
        # Error details must remain plain JSON data, never Python objects.
        return str(value)
    if isinstance(value, dict):
        return {str(key): ensure_json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [ensure_json_safe(item) for item in value]
    item = getattr(value, "item", None)
    if callable(item):
        return ensure_json_safe(item())
    raise ValueError(f"unsupported JSON value type: {type(value).__name__}")


def error_response(
    code: str,
    message: str,
    *,
    status_code: int,
    details: dict[str, Any] | None = None,
    request_id: str | None = None,
) -> JSONResponse:
    resolved_request_id = request_id or str(uuid.uuid4())
    body = {
        "error": {
            "code": code,
            "message": message,
            "details": ensure_json_safe(details or {}),
            "request_id": resolved_request_id,
        }
    }
    return JSONResponse(
        status_code=status_code,
        content=body,
        headers={"X-Request-ID": resolved_request_id},
    )
