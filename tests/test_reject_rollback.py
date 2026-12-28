"""Failing-first test for Item 6: Reject restores original pre-repair text & marks unverified."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import jwt
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr

from alembic import command
from app.core.config import AppEnvironment, RuntimeMode, Settings
from app.main import create_app
from app.models.entities import CustomerInput, IncidentReport
from app.schemas.core import NliLabel
from app.services.customer_runner import execute_customer_run
from app.services.planner_router import PlannedAgentStep
from app.services.tier1_verifier import MlSignals, Tier1MlModels, Tier1Verifier
from app.services.tier2_verifier import Tier2Verifier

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
    db_file = tmp_path / "rollback.db"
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


def test_reject_restores_original_text_and_exposes_matched_source_sentence(tmp_path: Path) -> None:
    client = _setup_client(tmp_path)
    headers = {"Authorization": f"Bearer {_tok('owner-u')}"}
    org_id = client.post(
        "/orgs", json={"name": "Rollback Org", "slug": "rollback-org"}, headers=headers
    ).json()["id"]

    def _inject_bad(*, step: PlannedAgentStep, step_text: str, sources: Any) -> str:
        del sources
        return (
            "Quarterly revenue reached $99.9 million in Q3."
            if step.agent_role == "analysis"
            else step_text
        )

    app = client.app
    with app.state.session_factory() as db:  # type: ignore[attr-defined]
        ci = CustomerInput(
            org_id=org_id,
            created_by="owner-u",
            run_kind="customer",
            task_text="Report quarterly revenue metrics from the attached earnings note.",
            protection_level="strict",
            sources=[
                {
                    "source_id": "s1",
                    "source_type": "user_input",
                    "label": "Earnings",
                    "text": "Quarterly revenue reached $12.4 million in Q3.",
                }
            ],
        )
        db.add(ci)
        db.flush()
        res = execute_customer_run(
            db=db,
            org_id=org_id,
            user_id="owner-u",
            actor_role="admin",
            customer_input=ci,
            settings=app.state.settings,  # type: ignore[attr-defined]
            mode=RuntimeMode.MOCK,
            seed=33,
            token_budget=12_000,
            time_limit_seconds=60,
            tier1_verifier=app.state.tier1_verifier,  # type: ignore[attr-defined]
            tier2_verifier=Tier2Verifier(),
            extra_evidence_hook=_inject_bad,
        )
        assert res.incident_id is not None
        inc = db.get(IncidentReport, res.incident_id)
        assert inc is not None
        root_claim_id = inc.root_cause_claim_id
        assert root_claim_id is not None
        exec_id = res.execution_id

    # Detail endpoint exposes original_statement and matched_source_sentence.
    detail = client.get(f"/orgs/{org_id}/customer/runs/{exec_id}", headers=headers).json()
    root_cl = next(c for c in detail["claims"] if c["id"] == root_claim_id)
    assert root_cl["original_statement"] is not None
    assert "$99.9 million" in root_cl["original_statement"]
    assert "$12.4 million" in root_cl["matched_source_sentence"]

    # Rejecting the repaired claim MUST restore original pre-repair text & mark unverified!
    rej = client.post(
        f"/orgs/{org_id}/customer/runs/{exec_id}/claims/{root_claim_id}/review",
        json={"decision": "rejected"},
        headers=headers,
    )
    assert rej.status_code == 200
    rej_data = rej.json()
    assert rej_data["restored_original"] is True
    assert "$99.9 million" in rej_data["restored_statement"]
    assert rej_data["decision"] == "rejected"
    assert rej_data["claims_flagged"] >= 1

    after = client.get(f"/orgs/{org_id}/customer/runs/{exec_id}", headers=headers).json()
    restored_cl = next(c for c in after["claims"] if c["id"] == root_claim_id)
    assert restored_cl["verification_status"] == "rejected"
    assert "$99.9 million" in restored_cl["statement"]
    assert "$99.9 million" in after["answer_text"]
