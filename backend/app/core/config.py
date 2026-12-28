"""Application configuration validated via pydantic-settings."""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class RuntimeMode(StrEnum):
    """Execution mode for multi-agent runs."""

    MOCK = "MOCK"
    LIVE = "LIVE"


class AppEnvironment(StrEnum):
    """Deployment environment classification."""

    DEVELOPMENT = "development"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class Settings(BaseSettings):
    """Strongly typed configuration loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=_ROOT_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
    )

    # Application
    app_name: str = Field(default="AgentGuard", min_length=1, max_length=64)
    app_env: AppEnvironment = Field(default=AppEnvironment.DEVELOPMENT)
    app_version: str = Field(default="0.1.0", min_length=1, max_length=32)
    app_mode: RuntimeMode = Field(default=RuntimeMode.MOCK)
    log_level: str = Field(default="INFO", pattern="^(DEBUG|INFO|WARNING|ERROR|CRITICAL)$")
    local_only_mode: bool = Field(default=True)
    global_kill_switch: bool = Field(default=False)
    enable_tier1_ml: bool = Field(default=True)

    # Server & security controls
    backend_host: str = Field(default="127.0.0.1", min_length=1, max_length=128)
    backend_port: int = Field(default=8000, ge=1, le=65535)
    cors_allow_origins_raw: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173",
        alias="CORS_ALLOW_ORIGINS",
    )
    rate_limit_default: str = Field(default="60/minute", min_length=3, max_length=32)
    rate_limit_health: str = Field(default="120/minute", min_length=3, max_length=32)
    max_request_body_bytes: int = Field(default=1_048_576, ge=1024, le=10_485_760)
    max_upload_file_bytes: int = Field(default=4 * 1024 * 1024, ge=1024, le=4 * 1024 * 1024)
    org_creator_emails_raw: str = Field(default="", alias="ORG_CREATOR_EMAILS")
    stream_token_secret: SecretStr | None = Field(default=None)
    trust_proxy_headers: bool = Field(default=False)

    # Safety & budget defaults
    default_max_hops: int = Field(default=12, ge=1, le=100)
    default_max_retries: int = Field(default=2, ge=0, le=10)
    default_max_token_budget: int = Field(default=20_000, ge=100, le=500_000)
    default_max_time_seconds: int = Field(default=120, ge=5, le=1800)

    # LLM config (backend-only; never returned to frontend)
    llm_default_provider: str = Field(default="gemini", min_length=1, max_length=32)
    llm_default_model: str = Field(
        default="gemini/gemini-3.5-flash-lite", min_length=1, max_length=128
    )
    llm_verifier_provider: str = Field(default="gemini", min_length=1, max_length=32)
    llm_verifier_model: str = Field(
        default="gemini/gemini-3.1-flash-lite", min_length=1, max_length=128
    )
    allow_same_provider_verifier: bool = Field(default=False)
    gemini_api_key: SecretStr | None = Field(default=None)
    openai_api_key: SecretStr | None = Field(default=None)
    anthropic_api_key: SecretStr | None = Field(default=None)

    # Database / Supabase (backend-only)
    database_url: SecretStr | None = Field(default=None)
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=50)
    db_pool_timeout_seconds: int = Field(default=10, ge=1, le=60)
    supabase_url: str | None = Field(default=None)
    supabase_anon_key: SecretStr | None = Field(default=None)
    supabase_service_role_key: SecretStr | None = Field(default=None)
    supabase_jwt_secret: SecretStr | None = Field(default=None)
    supabase_jwt_audience: str = Field(default="authenticated", min_length=1, max_length=64)
    supabase_use_jwks: bool = Field(default=True)

    @property
    def cors_allow_origins(self) -> list[str]:
        """Return validated explicit CORS origins."""
        return [o.strip() for o in self.cors_allow_origins_raw.split(",") if o.strip()]

    @property
    def org_creator_emails(self) -> frozenset[str]:
        """Return normalized allow-list of emails permitted to create organizations."""
        return frozenset(
            e.strip().lower() for e in self.org_creator_emails_raw.split(",") if e.strip()
        )

    @property
    def database_configured(self) -> bool:
        """Return True if a non-placeholder database URL is configured."""
        if self.database_url is None:
            return False
        raw = self.database_url.get_secret_value().strip()
        return bool(raw) and "your-password-here" not in raw and "your-db-password" not in raw

    @property
    def auth_configured(self) -> bool:
        """Return True if either Supabase JWKS or a JWT secret is configured."""
        has_jwks = bool(self.supabase_use_jwks and self.supabase_url) and (
            "your-project-ref" not in (self.supabase_url or "")
        )
        has_hs256 = (
            self.supabase_jwt_secret is not None
            and len(self.supabase_jwt_secret.get_secret_value().strip()) >= 16
            and not self.supabase_jwt_secret.get_secret_value().strip().startswith("your-")
        )
        return has_jwks or has_hs256

    @property
    def llm_key_configured(self) -> bool:
        """Return True if a non-empty API key is configured for the default provider."""
        provider = self.llm_default_provider.lower()
        key_map: dict[str, SecretStr | None] = {
            "gemini": self.gemini_api_key,
            "google": self.gemini_api_key,
            "openai": self.openai_api_key,
            "anthropic": self.anthropic_api_key,
            "claude": self.anthropic_api_key,
        }
        secret = key_map.get(provider)
        if secret is None:
            return False
        raw = secret.get_secret_value().strip()
        return bool(raw) and not raw.startswith("your-")

    def secret_values(self) -> tuple[str, ...]:
        """Return non-empty secret strings so log redaction can scrub exact matches."""
        candidates = (
            self.gemini_api_key,
            self.openai_api_key,
            self.anthropic_api_key,
            self.database_url,
            self.supabase_anon_key,
            self.supabase_service_role_key,
            self.supabase_jwt_secret,
        )
        values: list[str] = []
        for item in candidates:
            if item is None:
                continue
            raw = item.get_secret_value().strip()
            if len(raw) >= 6:
                values.append(raw)
        return tuple(values)

    @model_validator(mode="after")
    def validate_security_invariants(self) -> Settings:
        """Enforce non-negotiable configuration security rules."""
        origins = self.cors_allow_origins
        if not origins:
            raise ValueError("CORS_ALLOW_ORIGINS must contain at least one explicit origin.")
        for origin in origins:
            if "*" in origin:
                raise ValueError("Wildcard '*' is forbidden in CORS_ALLOW_ORIGINS.")
            parsed = urlparse(origin)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError(f"Invalid CORS origin: {origin!r}")
            if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
                raise ValueError(f"CORS origin must not include path/query/fragment: {origin!r}")

        if self.local_only_mode and self.app_mode == RuntimeMode.LIVE:
            raise ValueError(
                "APP_MODE=LIVE cannot be enabled while LOCAL_ONLY_MODE=true. "
                "Set LOCAL_ONLY_MODE=false explicitly to allow external LLM calls."
            )

        if self.supabase_url:
            parsed_sb = urlparse(self.supabase_url)
            if parsed_sb.scheme not in {"http", "https"} or not parsed_sb.netloc:
                raise ValueError("SUPABASE_URL must be a valid http(s) URL.")

        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings loaded from the environment."""
    return Settings()
