"""Consistent JSON error envelopes and exception handlers."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from slowapi.errors import RateLimitExceeded
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import request_id_var
from app.database.session import DatabaseUnavailableError

logger = logging.getLogger(__name__)


class ErrorBody(BaseModel):
    """Structured error payload returned to clients."""

    code: str
    message: str
    request_id: str | None = None
    details: list[dict[str, Any]] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    """Top-level error response envelope."""

    error: ErrorBody


def build_error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    details: list[dict[str, Any]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Create a standardized JSON error response without internal leakage."""
    body = ErrorResponse(
        error=ErrorBody(
            code=code,
            message=message,
            request_id=request_id_var.get(),
            details=details or [],
        )
    )
    return JSONResponse(status_code=status_code, content=body.model_dump(), headers=headers)


def register_exception_handlers(app: FastAPI) -> None:
    """Attach uniform exception handlers to the FastAPI application."""

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = f"http_{exc.status_code}"
        message = (
            str(exc.detail)
            if exc.status_code in {502, 503} or exc.status_code < 500
            else "Internal server error."
        )
        if exc.status_code >= 500:
            logger.error(
                "HTTP server exception",
                extra={"status_code": exc.status_code, "path": request.url.path},
            )
        return build_error_response(
            status_code=exc.status_code,
            code=code,
            message=message,
            headers=dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        sanitized_details = [
            {
                "loc": [str(part) for part in err.get("loc", ())],
                "msg": str(err.get("msg", "Invalid value")),
                "type": str(err.get("type", "validation_error")),
            }
            for err in exc.errors()
        ]
        logger.warning(
            "Request validation failed",
            extra={"path": request.url.path, "error_count": len(sanitized_details)},
        )
        return build_error_response(
            status_code=422,
            code="validation_error",
            message="Request validation failed.",
            details=sanitized_details,
        )

    @app.exception_handler(DatabaseUnavailableError)
    async def db_unavailable_handler(
        request: Request, exc: DatabaseUnavailableError
    ) -> JSONResponse:
        del exc
        logger.warning("Database requested while unavailable", extra={"path": request.url.path})
        return build_error_response(
            status_code=503,
            code="database_unavailable",
            message="Database service is not configured.",
        )

    @app.exception_handler(RateLimitExceeded)
    async def rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
        logger.warning("Rate limit exceeded", extra={"path": request.url.path})
        return build_error_response(
            status_code=429,
            code="rate_limit_exceeded",
            message="Too many requests. Please retry shortly.",
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled server exception", extra={"path": request.url.path})
        return build_error_response(
            status_code=500,
            code="internal_error",
            message="Internal server error.",
        )
