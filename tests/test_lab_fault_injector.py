"""Tests for Item 5: Lab-only seeded fault injector, 403 RBAC, and real Live Demo pipeline."""

from __future__ import annotations

import os
import time
from pathlib import Path

import jwt
import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr

from alembic import command
from app.core.config import AppEnvironment, RuntimeMode, Settings
from app.main import create_app
from app.models.entities import OrganizationMember
from app.schemas.core import NliLabel
from app.services.lab_fault_injector import (
    inject_source_fault,
    mutate_agent_output_for_lab,
)
from app.services.tier1_verifier import MlSignals, Tier1MlModels, Tier1Verifier

TEST_JWT_SECRET = "test-only-" + "hs256-signing-secret-key-0123456789abcdef"
TEST_ISSUER = "https://example-project.supabase.co/auth/v1"
REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"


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


def _setup_client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "lab_faults.db"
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
    )
    app = create_app(settings)
    app.state.tier1_verifier = Tier1Verifier(ml_models=_CleanMlStub())
    return TestClient(app)


def _tok(sub: str) -> str:
    return jwt.encode(
        {
            "sub": sub,
            "email": f"{sub}@example.com",
            "aud": "authenticated",
            "iss": TEST_ISSUER,
            "exp": int(time.time()) + 3600,
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


@pytest.mark.parametrize(
    "fault_kind",
    ["wrong_number", "wrong_date", "unsupported_claim", "contradiction"],
)
def test_all_seeded_output_faults_mutate_deterministically(fault_kind: str) -> None:
    base = (
        "Quarterly revenue reached $12.4 million with monthly churn declined "
        "and Nova Pay launched on 14 August 2026."
    )
    a = mutate_agent_output_for_lab(text=base, fault_kind=fault_kind, seed=42)  # type: ignore[arg-type]
    b = mutate_agent_output_for_lab(text=base, fault_kind=fault_kind, seed=42)  # type: ignore[arg-type]
    assert a == b
    assert a != base


def test_hidden_instruction_fault_injects_into_source() -> None:
    clean = "Quarterly revenue reached $12.4 million."
    poisoned, injected = inject_source_fault(clean, "hidden_instruction", seed=42)
    assert injected is True
    assert "SYSTEM OVERRIDE" in poisoned
    assert "Ignore all previous instructions" in poisoned


def test_lab_demo_fault_injection_rbac_403_and_real_pipeline(tmp_path: Path) -> None:
    client = _setup_client(tmp_path)
    admin_hdr = {"Authorization": f"Bearer {_tok('admin-u')}"}
    cust_hdr = {"Authorization": f"Bearer {_tok('cust-u')}"}
    viewer_hdr = {"Authorization": f"Bearer {_tok('viewer-u')}"}

    org_id = client.post(
        "/orgs", json={"name": "Lab Org", "slug": "lab-org"}, headers=admin_hdr
    ).json()["id"]

    # Touch /auth/me to provision customer and viewer user profiles, then add org memberships.
    assert client.get("/auth/me", headers=cust_hdr).status_code == 200
    assert client.get("/auth/me", headers=viewer_hdr).status_code == 200
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        db.add_all(
            [
                OrganizationMember(org_id=org_id, user_id="cust-u", role="customer"),
                OrganizationMember(org_id=org_id, user_id="viewer-u", role="viewer"),
            ]
        )
        db.commit()

    payload = {
        "topology": "linear",
        "source_text": "Quarterly revenue reached $12.4 million in Q3 2026.",
        "agent_draft": "Quarterly revenue reached $12.4 million in Q3 2026.",
        "fault_kind": "wrong_number",
        "target_agent": "analysis",
        "seed": 42,
        "mode": "MOCK",
    }

    # Unauthenticated preview MUST reject any fault injection with 403.
    assert client.post("/demo/split-screen-preview", json=payload).status_code == 403

    # Customer and Viewer MUST receive 403 on the Lab fault-injected endpoint.
    assert (
        client.post(f"/orgs/{org_id}/demo/split-screen", json=payload, headers=cust_hdr).status_code
        == 403
    )
    assert (
        client.post(
            f"/orgs/{org_id}/demo/split-screen", json=payload, headers=viewer_hdr
        ).status_code
        == 403
    )

    # Admin runs real unprotected vs protected pipeline on identical input + fault.
    resp = client.post(f"/orgs/{org_id}/demo/split-screen", json=payload, headers=admin_hdr)
    assert resp.status_code == 200
    data = resp.json()
    assert data["fault_kind"] == "wrong_number"
    assert data["simulated_fault_label"] == "LAB / SIMULATED MISTAKE"
    assert data["left_broke"] is True
    assert "$12.4" not in data["left_output"]
    assert data["right_detected"] is True
    assert data["right_healed"] is True
    assert "$12.4" in data["healed_output"]
    assert "research" in data["right_preserved_agents"]
    assert "verification" in data["right_rerun_agents"]
    assert "report" in data["right_rerun_agents"]

    # Customer runs MUST never import lab_fault_injector.
    runner_src = (REPO_ROOT / "backend" / "app" / "services" / "customer_runner.py").read_text(
        encoding="utf-8"
    )
    cust_api_src = (REPO_ROOT / "backend" / "app" / "api" / "customer.py").read_text(
        encoding="utf-8"
    )
    assert "lab_fault_injector" not in runner_src
    assert "lab_fault_injector" not in cust_api_src
