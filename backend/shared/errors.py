"""Standardized API envelopes, domain exceptions, and FastAPI exception handlers."""

from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class WinterWiseError(Exception):
    """Base domain exception mapped to safe HTTP error responses."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


class ValidationDomainError(WinterWiseError):
    def __init__(self, message: str, code: str = "VALIDATION_ERROR") -> None:
        super().__init__(code=code, message=message, status_code=422)


class ForbiddenError(WinterWiseError):
    def __init__(self, message: str = "Insufficient permissions", code: str = "FORBIDDEN") -> None:
        super().__init__(code=code, message=message, status_code=403)


class UnauthorizedError(WinterWiseError):
    def __init__(
        self, message: str = "Authentication required", code: str = "UNAUTHORIZED"
    ) -> None:
        super().__init__(code=code, message=message, status_code=401)


class NotFoundError(WinterWiseError):
    def __init__(self, message: str = "Resource not found", code: str = "NOT_FOUND") -> None:
        super().__init__(code=code, message=message, status_code=404)


class ConflictError(WinterWiseError):
    def __init__(self, message: str, code: str = "CONFLICT") -> None:
        super().__init__(code=code, message=message, status_code=409)


class GoneError(WinterWiseError):
    def __init__(self, message: str, code: str = "EXPIRED") -> None:
        super().__init__(code=code, message=message, status_code=410)


class StaleStateError(WinterWiseError):
    def __init__(self, message: str, code: str = "STALE_STATE") -> None:
        super().__init__(code=code, message=message, status_code=409)


def get_request_id(request: Request) -> str:
    """Return existing request ID or generate one."""
    rid = getattr(request.state, "request_id", None)
    if rid:
        return rid
    rid = request.headers.get("X-Request-Id") or f"req-{uuid4().hex[:12]}"
    request.state.request_id = rid
    return rid


def success_response(
    data: Any,
    message: str = "Operation completed",
    request_id: str | None = None,
    status_code: int = 200,
) -> JSONResponse:
    """Build standard WINTERWISE success envelope."""
    return JSONResponse(
        status_code=status_code,
        content={
            "success": True,
            "data": data,
            "message": message,
            "requestId": request_id or f"req-{uuid4().hex[:12]}",
        },
    )


def error_response(
    code: str,
    message: str,
    status_code: int,
    request_id: str,
) -> JSONResponse:
    """Build standard WINTERWISE safe error envelope."""
    return JSONResponse(
        status_code=status_code,
        content={
            "success": False,
            "error": {
                "code": code,
                "message": message,
                "requestId": request_id,
            },
        },
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach global safe exception handlers to a FastAPI application."""

    @app.exception_handler(WinterWiseError)
    async def handle_domain_error(request: Request, exc: WinterWiseError) -> JSONResponse:
        return error_response(
            code=exc.code,
            message=exc.message,
            status_code=exc.status_code,
            request_id=get_request_id(request),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        first_err = exc.errors()[0] if exc.errors() else {"msg": "Invalid request payload"}
        loc = ".".join(str(p) for p in first_err.get("loc", []))
        msg = f"{loc}: {first_err.get('msg', 'Invalid input')}" if loc else "Invalid request"
        return error_response(
            code="VALIDATION_ERROR",
            message=msg,
            status_code=422,
            request_id=get_request_id(request),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, _exc: Exception) -> JSONResponse:
        return error_response(
            code="INTERNAL_ERROR",
            message="An internal operational error occurred",
            status_code=500,
            request_id=get_request_id(request),
        )
