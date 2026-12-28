"""Rate-limiting setup using slowapi with optional trusted hosting-proxy IP extraction."""

from __future__ import annotations

import ipaddress

from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request

from app.core.config import Settings


def _parse_valid_ip(raw: str | None) -> str | None:
    if not raw:
        return None
    candidate = raw.split(",", 1)[0].strip()
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def resolve_client_ip(request: Request, *, trust_proxy_headers: bool) -> str:
    """Read client IP from trusted hosting headers only when explicitly enabled."""
    if trust_proxy_headers:
        for header in ("x-vercel-forwarded-for", "x-real-ip"):
            parsed = _parse_valid_ip(request.headers.get(header))
            if parsed is not None:
                return parsed
    return get_remote_address(request)


def create_limiter(settings: Settings) -> Limiter:
    """Create a slowapi Limiter configured from application settings."""
    trust_proxy = settings.trust_proxy_headers

    def _key_func(request: Request) -> str:
        return resolve_client_ip(request, trust_proxy_headers=trust_proxy)

    return Limiter(
        key_func=_key_func,
        default_limits=[settings.rate_limit_default],
        headers_enabled=False,
    )
