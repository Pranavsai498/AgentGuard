"""ASGI security middleware: security headers, request IDs, and body size guard."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import request_id_var

_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9\-_]{8,64}$")

_API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
_DOCS_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "img-src 'self' data: https://fastapi.tiangolo.com; "
    "frame-ancestors 'none'; base-uri 'self'"
)
_DOCS_PATHS = frozenset({"/docs", "/redoc", "/docs/oauth2-redirect"})


def _get_header(scope: Scope, target: bytes) -> str | None:
    for name, value in scope.get("headers", []):
        if name.lower() == target:
            return bytes(value).decode("latin-1")
    return None


class _PayloadTooLargeError(BaseException):
    """Raised internally when a streamed HTTP request body exceeds the configured limit."""


class SecurityHeadersMiddleware:
    """Attach strict HTTP security headers and a validated X-Request-ID."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming_id = _get_header(scope, b"x-request-id")
        req_id = (
            incoming_id
            if incoming_id and _REQUEST_ID_PATTERN.match(incoming_id)
            else str(uuid.uuid4())
        )
        token = request_id_var.set(req_id)
        path = str(scope.get("path", ""))
        csp = _DOCS_CSP if path in _DOCS_PATHS else _API_CSP

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                raw_headers: list[tuple[bytes, bytes]] = list(message.get("headers", []))
                security_headers: dict[bytes, bytes] = {
                    b"x-request-id": req_id.encode("ascii"),
                    b"x-content-type-options": b"nosniff",
                    b"x-frame-options": b"DENY",
                    b"referrer-policy": b"strict-origin-when-cross-origin",
                    b"permissions-policy": b"camera=(), microphone=(), geolocation=()",
                    b"cross-origin-opener-policy": b"same-origin",
                    b"cross-origin-resource-policy": b"same-site",
                    b"content-security-policy": csp.encode("ascii"),
                    b"cache-control": b"no-store",
                }
                existing_keys = {k.lower() for k, _ in raw_headers}
                for key, val in security_headers.items():
                    if key not in existing_keys:
                        raw_headers.append((key, val))
                message["headers"] = raw_headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            request_id_var.reset(token)


class MaxBodySizeMiddleware:
    """Enforce a maximum HTTP request body size for both Content-Length and chunked uploads."""

    def __init__(
        self,
        app: ASGIApp,
        max_body_bytes: int,
        upload_max_body_bytes: int | None = None,
    ) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes
        self.upload_max_body_bytes = (
            upload_max_body_bytes if upload_max_body_bytes is not None else max_body_bytes
        )

    def _effective_limit(self, scope: Scope) -> int:
        path = str(scope.get("path", ""))
        if path.endswith("/customer/sources/upload"):
            return self.upload_max_body_bytes
        return self.max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit = self._effective_limit(scope)
        content_length_raw = _get_header(scope, b"content-length")
        if content_length_raw is not None:
            stripped_len = content_length_raw.strip()
            if not (stripped_len.isascii() and stripped_len.isdigit()):
                await self._send_json_error(
                    send,
                    status_code=400,
                    code="invalid_content_length",
                    message="Invalid Content-Length header.",
                )
                return
            content_length = int(stripped_len)
            if content_length > limit:
                await self._send_json_error(
                    send,
                    status_code=413,
                    code="payload_too_large",
                    message=f"Request body exceeds limit of {limit} bytes.",
                )
                return

        bytes_seen = 0
        response_started = False

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        async def guarded_receive() -> Message:
            nonlocal bytes_seen
            message = await receive()
            if message["type"] == "http.request":
                body = message.get("body", b"")
                bytes_seen += len(body)
                if bytes_seen > limit:
                    raise _PayloadTooLargeError
            return message

        try:
            await self.app(scope, guarded_receive, tracking_send)
        except _PayloadTooLargeError:
            if not response_started:
                await self._send_json_error(
                    send,
                    status_code=413,
                    code="payload_too_large",
                    message=f"Request body exceeds limit of {limit} bytes.",
                )

    @staticmethod
    async def _send_json_error(
        send: Send,
        *,
        status_code: int,
        code: str,
        message: str,
    ) -> None:
        payload: dict[str, Any] = {
            "error": {
                "code": code,
                "message": message,
                "request_id": request_id_var.get(),
                "details": [],
            }
        }
        body = json.dumps(payload).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": status_code,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
