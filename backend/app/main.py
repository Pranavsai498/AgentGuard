"""FastAPI application factory for AgentGuard."""

from __future__ import annotations

import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi.middleware import SlowAPIMiddleware

from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.customer import router as customer_router
from app.api.errors import register_exception_handlers
from app.api.executions import router as executions_router
from app.api.health import build_health_router
from app.api.multilingual import router as multilingual_router
from app.api.orgs import router as orgs_router
from app.api.provenance import router as provenance_router
from app.api.recovery import router as recovery_router
from app.api.telemetry import router as telemetry_router
from app.core.config import AppEnvironment, Settings, get_settings
from app.core.logging import configure_logging
from app.database.session import build_engine, build_session_factory
from app.security.auth import SupabaseJwtVerifier
from app.security.middleware import MaxBodySizeMiddleware, SecurityHeadersMiddleware
from app.security.rate_limit import create_limiter
from app.security.stream_tokens import StreamTokenService
from app.services.execution_events import ExecutionBroker
from app.services.llm_gateway import LiteLLMGateway, ResponseCache
from app.services.tier1_verifier import Tier1MlModels, Tier1Verifier
from app.services.tier2_verifier import Tier2Verifier

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings)
    engine = build_engine(resolved_settings)
    session_factory = build_session_factory(engine)
    jwt_verifier = SupabaseJwtVerifier(resolved_settings)
    shutdown_event = threading.Event()

    tier1_verifier = Tier1Verifier(
        ml_models=Tier1MlModels(enabled=resolved_settings.enable_tier1_ml)
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "Starting AgentGuard API",
            extra={
                "version": resolved_settings.app_version,
                "mode": resolved_settings.app_mode.value,
                "local_only_mode": resolved_settings.local_only_mode,
                "kill_switch_active": resolved_settings.global_kill_switch,
                "database_configured": resolved_settings.database_configured,
                "auth_configured": resolved_settings.auth_configured,
            },
        )
        if resolved_settings.app_env != AppEnvironment.TEST and resolved_settings.enable_tier1_ml:
            threading.Thread(
                target=tier1_verifier.warmup,
                name="tier1-warmup",
                daemon=True,
            ).start()
        yield
        shutdown_event.set()
        if engine is not None:
            engine.dispose()
        logger.info("Shutting down AgentGuard API")

    app = FastAPI(
        title=f"{resolved_settings.app_name} API",
        version=resolved_settings.app_version,
        description=(
            "Real-life verification, claim provenance, and self-healing resilience platform "
            "for multi-agent AI systems."
        ),
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    limiter = create_limiter(resolved_settings)
    app.state.settings = resolved_settings
    app.state.limiter = limiter
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.jwt_verifier = jwt_verifier
    stream_secret = (
        resolved_settings.stream_token_secret.get_secret_value()
        if resolved_settings.stream_token_secret is not None
        else (
            resolved_settings.supabase_jwt_secret.get_secret_value()
            if resolved_settings.supabase_jwt_secret is not None
            else None
        )
    )
    app.state.stream_tokens = StreamTokenService.from_secret_string(stream_secret)
    app.state.shutdown_event = shutdown_event
    app.state.execution_broker = ExecutionBroker()
    gateway = LiteLLMGateway(resolved_settings, cache=ResponseCache())
    app.state.llm_gateway = gateway
    app.state.tier1_verifier = tier1_verifier
    app.state.tier2_verifier = Tier2Verifier(
        gateway=gateway,
        allow_same_provider=resolved_settings.allow_same_provider_verifier,
    )

    register_exception_handlers(app)

    # Middleware runs LIFO on request: SecurityHeaders -> CORS -> MaxBodySize -> SlowAPI -> Route
    app.add_middleware(SlowAPIMiddleware)
    app.add_middleware(
        MaxBodySizeMiddleware,
        max_body_bytes=resolved_settings.max_request_body_bytes,
        upload_max_body_bytes=max(
            resolved_settings.max_request_body_bytes,
            resolved_settings.max_upload_file_bytes + 64_000,
        ),
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_allow_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Request-ID",
            "Idempotency-Key",
        ],
        expose_headers=["X-Request-ID"],
        max_age=600,
    )
    app.add_middleware(SecurityHeadersMiddleware)

    app.include_router(build_health_router(resolved_settings, limiter))
    app.include_router(multilingual_router)
    app.include_router(auth_router)
    app.include_router(chat_router)
    app.include_router(customer_router)
    app.include_router(orgs_router)
    app.include_router(executions_router)
    app.include_router(provenance_router)
    app.include_router(recovery_router)
    app.include_router(telemetry_router)

    return app


app = create_app()
