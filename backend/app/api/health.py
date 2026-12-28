"""Health check endpoint."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel
from slowapi import Limiter

from app.core.config import RuntimeMode, Settings
from app.database.session import check_database_health


class HealthResponse(BaseModel):
    """Public non-sensitive service health snapshot."""

    status: Literal["ok"]
    service: str
    version: str
    environment: str
    mode: RuntimeMode
    local_only_mode: bool
    kill_switch_active: bool
    llm_key_configured: bool
    database_configured: bool
    auth_configured: bool
    ml_enabled: bool = True
    ml_loaded: bool = False
    ml_load_error: str | None = None
    llm_model: str = ""
    llm_verifier_model: str = ""
    llm_fallback_configured: bool = False
    timestamp: datetime


class DatabaseHealthResponse(BaseModel):
    """Database connectivity probe response."""

    status: Literal["ok"]
    timestamp: datetime


def build_health_router(settings: Settings, limiter: Limiter) -> APIRouter:
    """Create the health router bound to the active settings and rate limiter."""
    health_router = APIRouter(tags=["system"])

    @health_router.get("/health", response_model=HealthResponse, summary="Service health check")
    @limiter.limit(settings.rate_limit_health)
    async def get_health(request: Request) -> HealthResponse:
        """Return service status, ML/LLM readiness, and safety flags without leaking secrets."""
        t1 = getattr(request.app.state, "tier1_verifier", None)
        ml_obj = getattr(t1, "_ml", None) if t1 is not None else None
        ml_loaded = bool(getattr(ml_obj, "_available", False)) if ml_obj is not None else False
        ml_err = getattr(ml_obj, "load_error", None) if ml_obj is not None else None
        fallback_cfg = bool(
            settings.llm_verifier_model
            and settings.llm_verifier_model.strip() != settings.llm_default_model.strip()
        )
        return HealthResponse(
            status="ok",
            service=settings.app_name,
            version=settings.app_version,
            environment=settings.app_env.value,
            mode=settings.app_mode,
            local_only_mode=settings.local_only_mode,
            kill_switch_active=settings.global_kill_switch,
            llm_key_configured=settings.llm_key_configured,
            database_configured=settings.database_configured,
            auth_configured=settings.auth_configured,
            ml_enabled=settings.enable_tier1_ml,
            ml_loaded=ml_loaded,
            ml_load_error=ml_err,
            llm_model=settings.llm_default_model,
            llm_verifier_model=settings.llm_verifier_model,
            llm_fallback_configured=fallback_cfg,
            timestamp=datetime.now(UTC),
        )

    @health_router.get(
        "/health/db",
        response_model=DatabaseHealthResponse,
        summary="Database connectivity check",
    )
    @limiter.limit(settings.rate_limit_health)
    def get_db_health(request: Request) -> DatabaseHealthResponse:
        """Probe PostgreSQL/database connectivity safely via SELECT 1."""
        engine = getattr(request.app.state, "engine", None)
        if not check_database_health(engine):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database is unavailable or not configured.",
            )
        return DatabaseHealthResponse(status="ok", timestamp=datetime.now(UTC))

    return health_router
