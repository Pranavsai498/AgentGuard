"""Structured JSON logging with defense-in-depth secret redaction."""

from __future__ import annotations

import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from app.core.config import Settings

REDACTED = "[REDACTED]"

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

_SENSITIVE_KEY_SUBSTRINGS: tuple[str, ...] = (
    "api_key",
    "apikey",
    "secret",
    "password",
    "passwd",
    "token",
    "authorization",
    "cookie",
    "credential",
    "service_role",
    "jwt",
    "database_url",
    "dsn",
)

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(bearer\s+)[a-z0-9\-._~+/]+=*"),
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"sk-[0-9A-Za-z\-_]{16,}"),
    re.compile(r"eyJ[0-9A-Za-z\-_]{10,}\.[0-9A-Za-z\-_]{10,}\.[0-9A-Za-z\-_]{10,}"),
    re.compile(r"(?i)(://[^:/\s]+:)([^@/\s]+)(@)"),
    re.compile(
        r"(?i)((?:api[_-]?key|password|passwd|secret|access[_-]?token|stream[_-]?token|"
        r"service[_-]?role[_-]?key|supabase[_-]?jwt[_-]?secret)\s*[:=]\s*[\"']?)([^\s\"',;&}]+)"
    ),
)

_STANDARD_RECORD_ATTRS: frozenset[str] = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)


def redact_text(text: str, exact_secrets: tuple[str, ...] = ()) -> str:
    """Scrub exact secret values and common credential patterns from a string."""
    result = text
    for secret in exact_secrets:
        if secret and secret in result:
            result = result.replace(secret, REDACTED)

    result = _SECRET_PATTERNS[0].sub(rf"\1{REDACTED}", result)
    result = _SECRET_PATTERNS[1].sub(REDACTED, result)
    result = _SECRET_PATTERNS[2].sub(REDACTED, result)
    result = _SECRET_PATTERNS[3].sub(REDACTED, result)
    result = _SECRET_PATTERNS[4].sub(rf"\1{REDACTED}\3", result)
    result = _SECRET_PATTERNS[5].sub(rf"\1{REDACTED}", result)
    return result


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in _SENSITIVE_KEY_SUBSTRINGS)


def redact_value(value: Any, exact_secrets: tuple[str, ...] = ()) -> Any:
    """Recursively redact secrets inside mappings, lists, tuples, and strings."""
    if isinstance(value, str):
        return redact_text(value, exact_secrets)
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if _is_sensitive_key(key_str):
                cleaned[key_str] = REDACTED
            else:
                cleaned[key_str] = redact_value(v, exact_secrets)
        return cleaned
    if isinstance(value, list):
        return [redact_value(item, exact_secrets) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_value(item, exact_secrets) for item in value)
    if isinstance(value, (set, frozenset)):
        return [redact_value(item, exact_secrets) for item in value]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return redact_text(str(value), exact_secrets)


class SecretRedactionFilter(logging.Filter):
    """Logging filter that strips secrets from messages, args, and extra fields."""

    def __init__(self, exact_secrets: tuple[str, ...] = ()) -> None:
        super().__init__()
        self._exact_secrets = exact_secrets

    def filter(self, record: logging.LogRecord) -> bool:
        """Sanitize record fields in-place and always allow the record through."""
        rendered = record.getMessage()
        record.msg = redact_text(rendered, self._exact_secrets)
        record.args = None

        if record.exc_text:
            record.exc_text = redact_text(record.exc_text, self._exact_secrets)

        for key in list(record.__dict__.keys()):
            if key in _STANDARD_RECORD_ATTRS:
                continue
            if _is_sensitive_key(key):
                record.__dict__[key] = REDACTED
            else:
                record.__dict__[key] = redact_value(record.__dict__[key], self._exact_secrets)

        return True


class JsonLogFormatter(logging.Formatter):
    """Render log records as single-line structured JSON."""

    def __init__(self, exact_secrets: tuple[str, ...] = ()) -> None:
        super().__init__()
        self._exact_secrets = exact_secrets

    def format(self, record: logging.LogRecord) -> str:
        """Format a LogRecord into a redacted JSON string."""
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage(), self._exact_secrets),
        }
        req_id = request_id_var.get()
        if req_id:
            payload["request_id"] = req_id

        extra: dict[str, Any] = {}
        for key, value in record.__dict__.items():
            if key in _STANDARD_RECORD_ATTRS:
                continue
            extra[key] = (
                REDACTED if _is_sensitive_key(key) else redact_value(value, self._exact_secrets)
            )
        if extra:
            payload["extra"] = extra

        if record.exc_info:
            payload["exception"] = redact_text(
                self.formatException(record.exc_info), self._exact_secrets
            )

        return json.dumps(payload, default=str, ensure_ascii=True)


def configure_logging(settings: Settings) -> None:
    """Configure root application logging with JSON formatting and redaction."""
    exact_secrets = settings.secret_values()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter(exact_secrets=exact_secrets))
    handler.addFilter(SecretRedactionFilter(exact_secrets=exact_secrets))

    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(getattr(logging, settings.log_level, logging.INFO))
    root.addHandler(handler)
    # Keep noisy third-party loggers aligned with the app handler
    for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        target = logging.getLogger(logger_name)
        target.handlers.clear()
        target.propagate = True
