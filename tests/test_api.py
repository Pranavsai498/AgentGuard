"""Tests for FastAPI skeleton, health endpoint, security middleware, CORS, and errors."""

from __future__ import annotations

import hashlib
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.core.config import AppEnvironment, RuntimeMode, Settings
from app.main import create_app


def _make_settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "app_env": AppEnvironment.TEST,
        "app_mode": RuntimeMode.MOCK,
        "local_only_mode": True,
        "cors_allow_origins_raw": "http://localhost:5173",
        "rate_limit_default": "60/minute",
        "rate_limit_health": "120/minute",
        "max_request_body_bytes": 2048,
        "gemini_api_key": None,
        "openai_api_key": None,
        "anthropic_api_key": None,
    }
    defaults.update(overrides)
    return Settings(_env_file=None, **defaults)


def test_health_endpoint_and_security_headers() -> None:
    app = create_app(_make_settings())
    client = TestClient(app)

    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["service"] == "AgentGuard"
    assert data["mode"] == "MOCK"
    assert data["local_only_mode"] is True
    assert data["kill_switch_active"] is False
    assert data["llm_key_configured"] is False
    assert "timestamp" in data

    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "default-src 'none'" in resp.headers["content-security-policy"]
    assert "x-request-id" in resp.headers


def test_docs_endpoint_uses_docs_csp() -> None:
    app = create_app(_make_settings())
    client = TestClient(app)

    resp = client.get("/docs")
    assert resp.status_code == 200
    assert "cdn.jsdelivr.net" in resp.headers["content-security-policy"]
    assert resp.headers["x-frame-options"] == "DENY"


def test_cors_allowlist_permits_configured_and_blocks_unknown_origin() -> None:
    app = create_app(_make_settings(cors_allow_origins_raw="http://localhost:5173"))
    client = TestClient(app)

    allowed = client.get("/health", headers={"Origin": "http://localhost:5173"})
    assert allowed.status_code == 200
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"

    blocked = client.get("/health", headers={"Origin": "https://evil.example.com"})
    assert blocked.status_code == 200
    assert "access-control-allow-origin" not in blocked.headers


def test_error_envelope_on_404_and_unhandled_500() -> None:
    app = create_app(_make_settings())

    @app.get("/boom")
    async def boom() -> dict[str, str]:
        raise RuntimeError("sensitive internal traceback detail")

    client = TestClient(app, raise_server_exceptions=False)

    not_found = client.get("/does-not-exist")
    assert not_found.status_code == 404
    err_404 = not_found.json()["error"]
    assert err_404["code"] == "http_404"
    assert err_404["request_id"]

    server_err = client.get("/boom")
    assert server_err.status_code == 500
    err_500 = server_err.json()["error"]
    assert err_500["code"] == "internal_error"
    assert err_500["message"] == "Internal server error."
    assert "sensitive internal traceback" not in server_err.text


def test_request_body_size_limit_returns_413() -> None:
    app = create_app(_make_settings(max_request_body_bytes=1024))

    @app.post("/echo")
    async def echo(payload: dict[str, str]) -> dict[str, str]:
        return {"digest": hashlib.sha256(payload["text"].encode("utf-8")).hexdigest()}

    client = TestClient(app)
    oversized = client.post("/echo", json={"text": "x" * 2048})
    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "payload_too_large"
    assert oversized.headers["x-content-type-options"] == "nosniff"


def test_rate_limit_enforced_with_429_envelope() -> None:
    app = create_app(_make_settings(rate_limit_health="2/minute"))
    client = TestClient(app)

    assert client.get("/health").status_code == 200
    assert client.get("/health").status_code == 200
    third = client.get("/health")
    assert third.status_code == 429
    assert third.json()["error"]["code"] == "rate_limit_exceeded"


def test_request_id_sanitization() -> None:
    app = create_app(_make_settings())
    client = TestClient(app)

    valid_resp = client.get("/health", headers={"X-Request-ID": "trace-abc-12345"})
    assert valid_resp.headers["x-request-id"] == "trace-abc-12345"

    bad_resp = client.get("/health", headers={"X-Request-ID": "bad id; drop table"})
    assert bad_resp.headers["x-request-id"] != "bad id; drop table"


def test_settings_reject_wildcard_cors_and_live_in_local_only_mode() -> None:
    with pytest.raises(ValidationError, match="Wildcard"):
        _make_settings(cors_allow_origins_raw="*")

    with pytest.raises(ValidationError, match="LOCAL_ONLY_MODE"):
        _make_settings(app_mode=RuntimeMode.LIVE, local_only_mode=True)

    fake_gemini_key = "AIza" + "Sy" + "DummyTestKeyForUnitTestsOnly123456"
    live_ok = _make_settings(
        app_mode=RuntimeMode.LIVE,
        local_only_mode=False,
        gemini_api_key=SecretStr(fake_gemini_key),
    )
    assert live_ok.llm_key_configured is True
