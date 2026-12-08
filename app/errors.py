"""Uniform error envelope for every non-2xx response."""

from typing import Any, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class ApiError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Optional[dict[str, Any]] = None,
        retryable: bool = False,
        suggested_actions: Optional[list[str]] = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}
        self.retryable = retryable
        self.suggested_actions = suggested_actions or []


def not_found(resource: str, id_: Any) -> ApiError:
    return ApiError(404, "NOT_FOUND", f"{resource} {id_} not found.", {"resource": resource, "id": id_})


def validation_error(message: str, details: Optional[dict[str, Any]] = None) -> ApiError:
    return ApiError(400, "VALIDATION_ERROR", message, details)


def invalid_state(resource: str, id_: int, action: str, status: str, allowed_actions: list[str]) -> ApiError:
    return ApiError(
        409,
        "INVALID_STATE",
        f"Cannot {action} {resource} {id_} in status {status}.",
        {"resource": resource, "id": id_, "current_status": status, "allowed_actions": allowed_actions},
        suggested_actions=allowed_actions,
    )


def _envelope(status_code: int, code: str, message: str, details=None, retryable=False, suggested_actions=None):
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": details or {},
                "retryable": retryable,
                "suggested_actions": suggested_actions or [],
            }
        },
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError):
        return _envelope(exc.status_code, exc.code, exc.message, exc.details, exc.retryable, exc.suggested_actions)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        errors = [
            {"loc": list(e.get("loc", [])), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()
        ]
        return _envelope(400, "VALIDATION_ERROR", "Request failed validation.", {"errors": errors})

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "HTTP_ERROR")
        return _envelope(exc.status_code, code, str(exc.detail))

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):  # pragma: no cover
        return _envelope(500, "INTERNAL_ERROR", "Unexpected server error.", {"type": type(exc).__name__})
