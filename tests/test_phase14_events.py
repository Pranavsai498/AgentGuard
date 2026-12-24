"""Phase 14 backend tests: real ring lifecycle events and customer SSE stream auth."""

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
from app.models.entities import Organization, OrganizationMember, Workflow, WorkflowExecution
from app.schemas.core import NliLabel
from app.services.tier1_verifier import MlSignals, Tier1MlModels, Tier1Verifier

TEST_JWT_SECRET = "phase14-" + "hs256-signing-secret-key-0123456789abcdef"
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


def _jwt(sub: str, email: str) -> str:
    now = int(time.time())
    return jwt.encode(
        {
            "sub": sub,
            "email": email,
            "aud": "authenticated",
            "iss": TEST_ISSUER,
            "iat": now,
            "exp": now + 3600,
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


def _build_client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "phase14.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    prev = os.environ.get("ALEMBIC_DATABASE_URL")
    os.environ["ALEMBIC_DATABASE_URL"] = db_url
    try:
        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
        cfg.set_main_option("sqlalchemy.url", db_url)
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
        database_url=SecretStr(db_url),
        supabase_url="https://example-project.supabase.co",
        supabase_use_jwks=False,
        supabase_jwt_secret=SecretStr(TEST_JWT_SECRET),
    )
    app = create_app(settings)
    app.state.tier1_verifier = Tier1Verifier(ml_models=_CleanMlStub())
    return TestClient(app)


def test_real_ring_events_emitted_and_customer_stream_token_scoped(tmp_path: Path) -> None:
    client = _build_client(tmp_path)
    hdr_a = {"Authorization": f"Bearer {_jwt('p14-a', 'a@example.com')}"}
    hdr_b = {"Authorization": f"Bearer {_jwt('p14-b', 'b@example.com')}"}

    org_a = client.post("/auth/customer-signup-bootstrap", headers=hdr_a).json()["memberships"][0][
        "org_id"
    ]
    client.post("/auth/customer-signup-bootstrap", headers=hdr_b)

    run = client.post(
        f"/orgs/{org_a}/customer/runs",
        headers=hdr_a,
        json={
            "task_text": "Summarize quarterly revenue.",
            "protection_level": "standard",
            "sources": [{"label": "Q3", "text": "Quarterly revenue reached $12.4 million."}],
        },
    )
    assert run.status_code == 201
    exec_id = run.json()["execution_id"]

    # Check real backend broker recorded fine-grained ring lifecycle events.
    broker: Any = client.app.state.execution_broker  # type: ignore[attr-defined]
    events, done = broker.read_since(exec_id, 0)
    assert done is True
    event_types = {e.event_type for e in events}
    assert "run_started" in event_types
    assert "plan_ready" in event_types
    assert "step_started" in event_types
    assert "step_completed" in event_types
    assert "claim_extracted" in event_types
    assert "tier1_result" in event_types
    assert "run_completed" in event_types

    # Customer A CAN mint an SSE stream token for their own customer run.
    tok_ok = client.post(
        f"/orgs/{org_a}/executions/{exec_id}/stream-token",
        headers=hdr_a,
    )
    assert tok_ok.status_code == 200
    assert tok_ok.json()["stream_path"] == f"/stream/executions/{exec_id}"

    # Customer B in another org CANNOT mint a stream token for org A's run.
    tok_cross = client.post(
        f"/orgs/{org_a}/executions/{exec_id}/stream-token",
        headers=hdr_b,
    )
    assert tok_cross.status_code == 403

    # Customer A CANNOT mint a stream token for a Lab-only execution in the same org.
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        db.add(Organization(id="org-mix", name="Mix", slug="mix-org", plan="customer"))
        db.flush()
        db.add(OrganizationMember(org_id="org-mix", user_id="p14-a", role="customer"))
        wf = Workflow(
            id="wf-mix",
            org_id="org-mix",
            name="Lab",
            description="Lab",
            topology="linear",
            definition={},
            created_by="p14-a",
        )
        db.add(wf)
        db.flush()
        db.add(
            WorkflowExecution(
                id="exec-mix-lab",
                org_id="org-mix",
                workflow_id="wf-mix",
                initiated_by="p14-a",
                status="completed",
                mode="MOCK",
                defense_mode="agentguard",
                topology="linear",
                seed=1,
            )
        )
        db.commit()
    assert (
        client.post(
            "/orgs/org-mix/executions/exec-mix-lab/stream-token",
            headers=hdr_a,
        ).status_code
        == 404
    )


def test_safe_math_fastpath_and_injection_rejection(tmp_path: Path) -> None:
    from app.security.safe_math import extract_pure_arithmetic_task, safe_eval_arithmetic

    assert extract_pure_arithmetic_task("1+2+3+3+2=") == ("1+2+3+3+2", 11.0)
    assert safe_eval_arithmetic("(10 + 5) * 2") == 30.0
    # Must strictly reject code injection, attribute access, and huge exponents.
    assert safe_eval_arithmetic("__import__('os').system('id')") is None
    assert safe_eval_arithmetic("9 ** 999") is None
    assert safe_eval_arithmetic("1 / 0") is None

    client = _build_client(tmp_path)
    hdr = {"Authorization": f"Bearer {_jwt('p14-math', 'math@example.com')}"}
    org_id = client.post("/auth/customer-signup-bootstrap", headers=hdr).json()["memberships"][0][
        "org_id"
    ]
    resp = client.post(
        f"/orgs/{org_id}/customer/runs",
        headers=hdr,
        json={"task_text": "1+2+3+3+2=", "protection_level": "standard", "sources": []},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert "11" in data["answer_text"]
    assert data["tokens_used"] == 0
    assert data["protection_status"] == "clean"
    assert data["claims_verified"] == data["claims_total"]


def test_markdown_table_rows_stay_intact_without_question_splits() -> None:
    from app.security.claim_extractor import extract_claims_rule_based

    md = (
        "| Metric / Item | Source 1 | Source 3 |\n"
        "|---|---|---|\n"
        "| (1) Q3 revenue | $14.8M | $99.0M |\n"
        "| (4) Monthly churn trend | Rose or fell? |\n"
        "What is the forecast?\n"
    )
    out = extract_claims_rule_based(payload={"summary": md}, default_evidence_ids=["ev-1"])
    stmts = [c.statement for c in out.claims]
    assert len(stmts) == 1
    assert "$14.8M" in stmts[0] and "$99.0M" in stmts[0]
