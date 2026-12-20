"""Rate-limiting setup using slowapi."""

from __future__ import annotations

from slowapi import Limiter
from slowapi.util import get_remote_address

from app.core.config import Settings


def create_limiter(settings: Settings) -> Limiter:
    """Create a slowapi Limiter configured from application settings."""
    return Limiter(
        key_func=get_remote_address,
        default_limits=[settings.rate_limit_default],
        headers_enabled=False,
    )
