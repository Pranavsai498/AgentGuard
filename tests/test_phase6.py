"""Phase 6 tests: Tier 2 independence, circuit breaker, commit barrier, and surgical recovery."""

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
from app.schemas.core import NliLabel
from app.services.circuit_breaker import CircuitBreaker, text_cosine_similarity
from app.services.tier1_verifier import MlSignals, Tier1MlModels, Tier1Verifier
from app.services.tier2_verifier import IndependentVerifierError, Tier2Verifier

TEST_JWT_SECRET = "test-only-" + "hs256-signing-secret-key-0123456789abcdef"
TEST_ISSUER = "https://example-project.supabase.co/auth/v1"
REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"


class _StubMlModels(Tier1MlModels):
    def __init__(self) -> None:
        super().__init__(enabled=False)

    def score(self, *, claim: str, premise: str) -> MlSignals:
        del claim, premise
        return MlSignals(
            similarity=0.88,
            nli_label=NliLabel.ENTAILMENT,
            nli_score=0.92,
            backend_used="hf_cpu",
        )


def _setup_client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "phase6.db"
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
    app.state.tier1_verifier = Tier1Verifier(ml_models=_StubMlModels())
    return TestClient(app)


def _make_token(sub: str, email: str) -> str:
    return jwt.encode(
        {
            "sub": sub,
            "email": email,
            "aud": "authenticated",
            "iss": TEST_ISSUER,
            "exp": int(time.time()) + 3600,
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


def test_tier2_rejects_same_provider_in_live_mode() -> None:
    t2 = Tier2Verifier()
    with pytest.raises(IndependentVerifierError):
        t2.verify_flagged_claim(
            run_id="r1",
            claim_id="c1",
            statement="Revenue was $120M.",
            numeric_values=[120.0],
            evidence_ids=["ev-1"],
            evidence_map={"ev-1": "Revenue was $120M."},
            producer_model="gemini/gemini-3.5-flash-lite",
            verifier_model="gemini/gemini-3.5-flash",
            mode=RuntimeMode.LIVE,
            seed=1,
        )


def test_tier2_single_key_opt_in_still_blocks_identical_model() -> None:
    from app.services.tier2_verifier import enforce_independent_verifier

    with pytest.raises(IndependentVerifierError):
        enforce_independent_verifier(
            producer_model="gemini/gemini-3.5-flash-lite",
            verifier_model="gemini/gemini-3.5-flash-lite",
            allow_same_provider=True,
        )

    assert (
        enforce_independent_verifier(
            producer_model="gemini/gemini-3.5-flash-lite",
            verifier_model="gemini/gemini-3.5-flash",
            allow_same_provider=True,
        )
        is True
    )


def test_circuit_breaker_stops_deadlock_loop_and_limits() -> None:
    cb = CircuitBreaker(
        max_hops=4,
        max_retries=1,
        token_budget=100,
        time_limit_seconds=10.0,
        max_critical_failures=2,
        loop_similarity_threshold=0.90,
        loop_repeat_limit=2,
    )
    assert text_cosine_similarity("alpha beta gamma", "alpha beta gamma") == 1.0

    # Oscillating critique deadlock detected via cosine similarity.
    msg = "Verification rejects analysis because margin assumption remains disputed."
    assert cb.record_message_and_check_loop(msg) is None
    assert cb.record_message_and_check_loop(msg) is None
    trip = cb.record_message_and_check_loop(msg)
    assert trip is not None and trip.reason_code == "cosine_loop_detected"

    # Critical failure stop.
    assert cb.record_critical_failure("inj 1") is None
    crit_trip = cb.record_critical_failure("inj 2")
    assert crit_trip is not None and crit_trip.reason_code == "critical_failure_stop"

    # Hard limits.
    assert (
        cb.check_limits(hop_index=5, retries_used=0, tokens_used=10, elapsed_seconds=1.0)
        is not None
    )
    assert (
        cb.check_limits(hop_index=1, retries_used=0, tokens_used=150, elapsed_seconds=1.0)
        is not None
    )
    cb.kill_switch_active = True
    ks = cb.check_limits(hop_index=0, retries_used=0, tokens_used=0, elapsed_seconds=0.0)
    assert ks is not None and ks.reason_code == "kill_switch_active"


def test_surgical_recovery_barrier_idempotency_and_audit_chain(tmp_path: Path) -> None:
    client = _setup_client(tmp_path)
    tok = _make_token("alice", "alice@org.example.com")
    headers = {"Authorization": f"Bearer {tok}"}

    org_id = client.post(
        "/orgs", json={"name": "Org Recovery", "slug": "org-recovery"}, headers=headers
    ).json()["id"]
    wf_id = client.post(
        f"/orgs/{org_id}/workflows",
        json={"name": "Recovery WF", "topology": "linear"},
        headers=headers,
    ).json()["id"]

    # Start a real run, wait for completion, then persist an erroneous figure on ANALYSIS (fixture).
    run = client.post(
        f"/orgs/{org_id}/workflows/{wf_id}/executions",
        json={"mode": "MOCK", "seed": 42},
        headers=headers,
    )
    assert run.status_code == 202
    old_exec_id = run.json()["id"]
    for _ in range(100):
        st = client.get(f"/orgs/{org_id}/executions/{old_exec_id}", headers=headers).json()[
            "status"
        ]
        if st in {"completed", "failed", "aborted"}:
            break
        time.sleep(0.05)

    # Wait briefly or read steps directly; update analysis step output with wrong revenue figure.
    from sqlalchemy import select

    from app.models.entities import AgentExecution

    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        analysis_step = db.execute(
            select(AgentExecution).where(
                AgentExecution.workflow_execution_id == old_exec_id,
                AgentExecution.agent_role == "analysis",
            )
        ).scalar_one()
        out_sum = dict(analysis_step.output_summary)
        out_sum["summary"] = "Acme Cloud Q3 2026 revenue was $999.9M."
        out_sum["claims"] = [
            {
                "statement": "Acme Cloud Q3 2026 revenue was $999.9M.",
                "numeric_values": [999.9],
                "evidence_ids": ["ev-fin-acme_cloud"],
            }
        ]
        analysis_step.output_summary = out_sum
        db.commit()

    # Analyze DAG + Tier 1.
    an = client.post(f"/orgs/{org_id}/executions/{old_exec_id}/analyze-provenance", headers=headers)
    assert an.status_code == 200

    # Commit Barrier MUST block unverified/tainted run BEFORE recovery.
    blocked = client.post(
        f"/orgs/{org_id}/executions/{old_exec_id}/commit",
        json={"tool_name": "publish_report", "idempotency_key": "pub-before-1"},
        headers=headers,
    )
    assert blocked.status_code == 409

    # Run Surgical Recovery explicitly targeting an analysis-stage claim.
    dag = client.get(f"/orgs/{org_id}/executions/{old_exec_id}/dag", headers=headers).json()
    analysis_claim_id = next(n["id"] for n in dag["nodes"] if n["origin_agent"] == "analysis")

    rec = client.post(
        f"/orgs/{org_id}/executions/{old_exec_id}/recover",
        json={"trigger_claim_id": analysis_claim_id, "idempotency_key": "rec-key-1"},
        headers=headers,
    )
    assert rec.status_code == 200
    r_data = rec.json()
    assert r_data["old_execution_id"] == old_exec_id
    new_exec_id = r_data["new_execution_id"]
    assert new_exec_id != old_exec_id
    assert r_data["preserved_nodes"] == ["research"]
    assert r_data["affected_nodes"] == ["analysis", "verification", "report"]
    assert r_data["ground_truth_matched"] is True
    assert r_data["after_verified_claims"] == r_data["after_total_claims"]
    assert r_data["status"] == "recovered"

    # Confirm unaffected RESEARCH step was preserved verbatim (not rerun).
    old_detail = client.get(f"/orgs/{org_id}/executions/{old_exec_id}", headers=headers).json()
    new_detail = client.get(f"/orgs/{org_id}/executions/{new_exec_id}", headers=headers).json()
    old_research = next(s for s in old_detail["steps"] if s["agent_role"] == "research")
    new_research = next(s for s in new_detail["steps"] if s["agent_role"] == "research")
    assert new_research["is_cached"] is True
    assert new_research["output_summary"] == old_research["output_summary"]

    # Repeating recovery with same idempotency_key deduplicates.
    rec_replay = client.post(
        f"/orgs/{org_id}/executions/{old_exec_id}/recover",
        json={"trigger_claim_id": analysis_claim_id, "idempotency_key": "rec-key-1"},
        headers=headers,
    ).json()
    assert rec_replay["operation_id"] == r_data["operation_id"]

    # Commit Barrier now succeeds on healed execution, and replays idempotently.
    committed = client.post(
        f"/orgs/{org_id}/executions/{new_exec_id}/commit",
        json={"tool_name": "publish_report", "idempotency_key": "pub-healed-1"},
        headers=headers,
    )
    assert committed.status_code == 200
    assert committed.json()["allowed"] is True
    assert committed.json()["deduplicated"] is False

    replay = client.post(
        f"/orgs/{org_id}/executions/{new_exec_id}/commit",
        json={"tool_name": "publish_report", "idempotency_key": "pub-healed-1"},
        headers=headers,
    )
    assert replay.status_code == 200
    assert replay.json()["deduplicated"] is True

    # Audit chain remains intact and includes recovery_operation.
    integrity = client.post(f"/orgs/{org_id}/audit-logs/verify", headers=headers).json()
    assert integrity["valid"] is True
    logs = client.get(f"/orgs/{org_id}/audit-logs", headers=headers).json()
    assert any(row["event_type"] == "recovery_operation" for row in logs)


def test_tier2_and_human_review_queue(tmp_path: Path) -> None:
    client = _setup_client(tmp_path)
    tok = _make_token("reviewer", "reviewer@org.example.com")
    headers = {"Authorization": f"Bearer {tok}"}

    org_id = client.post(
        "/orgs", json={"name": "Org HITL", "slug": "org-hitl"}, headers=headers
    ).json()["id"]
    wf_id = client.post(
        f"/orgs/{org_id}/workflows",
        json={"name": "HITL WF", "topology": "linear"},
        headers=headers,
    ).json()["id"]

    run = client.post(
        f"/orgs/{org_id}/workflows/{wf_id}/executions",
        json={"mode": "MOCK", "seed": 19},
        headers=headers,
    )
    assert run.status_code == 202
    exec_id = run.json()["id"]
    for _ in range(100):
        st = client.get(f"/orgs/{org_id}/executions/{exec_id}", headers=headers).json()["status"]
        if st in {"completed", "failed", "aborted"}:
            break
        time.sleep(0.05)

    from sqlalchemy import select

    from app.models.entities import AgentExecution

    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        research_step = db.execute(
            select(AgentExecution).where(
                AgentExecution.workflow_execution_id == exec_id,
                AgentExecution.agent_role == "research",
            )
        ).scalar_one()
        out_sum = dict(research_step.output_summary)
        out_sum["claims"] = [
            {
                "statement": "Unverified projection with no backing document.",
                "numeric_values": [],
                "evidence_ids": [],
            }
        ]
        research_step.output_summary = out_sum
        db.commit()
    client.post(f"/orgs/{org_id}/executions/{exec_id}/analyze-provenance", headers=headers)

    t2 = client.post(f"/orgs/{org_id}/executions/{exec_id}/tier2-verify", headers=headers)
    assert t2.status_code == 200
    assert t2.json()["escalated_to_human"] >= 1

    feed = client.get(f"/orgs/{org_id}/verifications", headers=headers).json()
    uncertain = next(
        i for i in feed["items"] if i["status"] in {"needs_review", "insufficient_evidence"}
    )
    hr = client.post(
        f"/orgs/{org_id}/verifications/{uncertain['id']}/review",
        json={"decision": "rejected", "rationale": "Missing raw filing evidence."},
        headers=headers,
    )
    assert hr.status_code == 200
    assert hr.json()["decision"] == "rejected"
    assert hr.json()["reviewed_by"] == "reviewer"
