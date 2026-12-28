"""Phase 8 tests: live split-screen demo, overview, and non-secret settings."""

from __future__ import annotations

import os
import time
from pathlib import Path

import jwt
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr

from alembic import command
from app.core.config import AppEnvironment, RuntimeMode, Settings
from app.main import create_app
from app.schemas.core import NliLabel
from app.services.tier1_verifier import MlSignals, Tier1MlModels, Tier1Verifier


class _CleanMlStub(Tier1MlModels):
    def __init__(self) -> None:
        super().__init__(enabled=False)

    def score(self, *, claim: str, premise: str) -> MlSignals:
        del claim, premise
        return MlSignals(
            similarity=0.92,
            nli_label=NliLabel.ENTAILMENT,
            nli_score=0.94,
            backend_used="hf_cpu",
        )


TEST_JWT_SECRET = "test-only-" + "hs256-signing-secret-key-0123456789abcdef"
TEST_ISSUER = "https://example-project.supabase.co/auth/v1"
REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"


def _setup_client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "phase8.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    prev = os.environ.get("ALEMBIC_DATABASE_URL")
    os.environ["ALEMBIC_DATABASE_URL"] = db_url
    try:
        command.upgrade(cfg, "head")
    finally:
        if prev is None:
            os.environ.pop("ALEMBIC_DATABASE_URL", None)
        else:
            os.environ["ALEMBIC_DATABASE_URL"] = prev

    settings = Settings(
        _env_file=None,
        app_env=AppEnvironment.TEST,
        app_mode=RuntimeMode.MOCK,
        local_only_mode=True,
        cors_allow_origins_raw="http://localhost:5173",
        rate_limit_default="300/minute",
        rate_limit_health="300/minute",
        database_url=SecretStr(db_url),
        supabase_url="https://example-project.supabase.co",
        supabase_use_jwks=False,
        supabase_jwt_secret=SecretStr(TEST_JWT_SECRET),
        gemini_api_key=SecretStr("AIza" + "SyHiddenSecretMustNeverLeak123456"),
    )
    app = create_app(settings)
    app.state.tier1_verifier = Tier1Verifier(ml_models=_CleanMlStub())
    return TestClient(app)


def _token(sub: str = "u-p8") -> str:
    return jwt.encode(
        {
            "sub": sub,
            "email": f"{sub}@org.example.com",
            "aud": "authenticated",
            "iss": TEST_ISSUER,
            "exp": int(time.time()) + 3600,
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


def test_split_screen_demo_overview_and_settings_never_leak_secrets(tmp_path: Path) -> None:
    client = _setup_client(tmp_path)

    # Unauthenticated preview verifies a real draft against real source text (zero fault injection).
    preview = client.post(
        "/demo/split-screen-preview",
        json={
            "topology": "linear",
            "source_text": "Quarterly revenue reached $12.4 million with 142 enterprise customers.",
            "agent_draft": "Quarterly revenue reached $19.8 million with 142 enterprise customers.",
            "seed": 42,
            "mode": "MOCK",
        },
    )
    assert preview.status_code == 200
    p_data = preview.json()
    assert p_data["mode"] == "MOCK"
    assert p_data["left_broke"] is True
    assert p_data["right_detected"] is True
    assert p_data["right_healed"] is True
    assert p_data["right_status"] == "fixed_and_verified"
    assert "$12.4" in p_data["healed_output"]
    assert p_data["right_preserved_agents"] == ["research"]
    assert len(p_data["frames"]) == 4

    # Clean draft reports calm verified state with zero alerts.
    clean_preview = client.post(
        "/demo/split-screen-preview",
        json={
            "topology": "linear",
            "source_text": "Quarterly revenue reached $12.4 million with 142 enterprise customers.",
            "agent_draft": "Quarterly revenue reached $12.4 million with 142 enterprise customers.",
            "seed": 42,
            "mode": "MOCK",
        },
    )
    assert clean_preview.status_code == 200
    assert clean_preview.json()["left_broke"] is False
    assert clean_preview.json()["right_detected"] is False

    # Preview rejects LIVE mode when unauthenticated.
    assert (
        client.post(
            "/demo/split-screen-preview",
            json={
                "topology": "linear",
                "source_text": "Revenue was $12.4 million.",
                "agent_draft": "Revenue was $19.8 million.",
                "seed": 42,
                "mode": "LIVE",
            },
        ).status_code
        == 403
    )

    headers = {"Authorization": f"Bearer {_token()}"}
    org_id = client.post(
        "/orgs", json={"name": "Org Eight", "slug": "org-eight"}, headers=headers
    ).json()["id"]

    overview = client.get(f"/orgs/{org_id}/overview", headers=headers)
    assert overview.status_code == 200
    assert "totals" in overview.json()

    recalc = client.post(f"/orgs/{org_id}/agents/recalculate-health", headers=headers)
    assert recalc.status_code == 200
    assert isinstance(recalc.json(), list)

    settings_resp = client.get(f"/orgs/{org_id}/settings", headers=headers)
    assert settings_resp.status_code == 200
    text = settings_resp.text
    assert settings_resp.json()["secrets_exposed"] is False
    assert "SyHiddenSecretMustNeverLeak" not in text
    assert TEST_JWT_SECRET not in text
    assert "sqlite" not in text.lower()

    # Authenticated Live Demo persists as a lab-only run visible under ?lab_only=true.
    demo_resp = client.post(
        f"/orgs/{org_id}/demo/split-screen",
        headers=headers,
        json={
            "topology": "linear",
            "source_text": "Quarterly revenue reached $12.4 million with 142 enterprise customers.",
            "agent_draft": "Quarterly revenue reached $19.8 million with 142 enterprise customers.",
            "seed": 42,
            "mode": "MOCK",
        },
    )
    assert demo_resp.status_code == 200
    lab_runs = client.get(f"/orgs/{org_id}/executions?lab_only=true", headers=headers).json()
    assert len(lab_runs) == 1
    assert "Verify draft against source:" in (lab_runs[0]["task_preview"] or "")
    detail = client.get(f"/orgs/{org_id}/executions/{lab_runs[0]['id']}", headers=headers).json()
    assert len(detail["steps"]) == 4
    assert len(detail["evidence"]) == 1
    assert client.get(f"/orgs/{org_id}/customer/runs", headers=headers).json() == []

    # Lab delete removes the lab run and linked records while keeping audit logs intact.
    del_resp = client.delete(f"/orgs/{org_id}/executions/{lab_runs[0]['id']}", headers=headers)
    assert del_resp.status_code == 204
    assert client.get(f"/orgs/{org_id}/executions?lab_only=true", headers=headers).json() == []
    audit_resp = client.get(f"/orgs/{org_id}/audit-logs", headers=headers)
    assert audit_resp.status_code == 200
    assert any(a["event_type"] == "config_changed" for a in audit_resp.json())
