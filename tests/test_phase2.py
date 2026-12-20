"""Phase 2 tests: migrations, JWT auth, RBAC, tenant isolation, and audit integrity."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import jwt
import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from alembic import command
from app.core.config import AppEnvironment, RuntimeMode, Settings
from app.main import create_app
from app.models.entities import (
    AuditLog,
    Claim,
    ClaimDependency,
    InjectedFault,
    Organization,
    OrganizationMember,
    VerificationResultRecord,
    Workflow,
    WorkflowExecution,
)
from app.schemas.core import GENESIS_HASH, AuditEventType
from app.services.audit import append_audit_log, verify_org_audit_chain

TEST_JWT_SECRET = "test-only-" + "hs256-signing-secret-key-0123456789abcdef"
TEST_ISSUER = "https://example-project.supabase.co/auth/v1"
REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"


def _make_token(
    *,
    sub: str,
    email: str,
    secret: str = TEST_JWT_SECRET,
    aud: str = "authenticated",
    iss: str = TEST_ISSUER,
    exp_offset: int = 3600,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    payload: dict[str, Any] = {
        "sub": sub,
        "email": email,
        "aud": aud,
        "iss": iss,
        "exp": int(time.time()) + exp_offset,
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, secret, algorithm="HS256")


def _run_alembic(db_url: str, action: str, target: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    prev = os.environ.get("ALEMBIC_DATABASE_URL")
    os.environ["ALEMBIC_DATABASE_URL"] = db_url
    try:
        if action == "upgrade":
            command.upgrade(cfg, target)
        elif action == "downgrade":
            command.downgrade(cfg, target)
        else:
            raise ValueError(f"Unsupported alembic action: {action}")
    finally:
        if prev is None:
            os.environ.pop("ALEMBIC_DATABASE_URL", None)
        else:
            os.environ["ALEMBIC_DATABASE_URL"] = prev


def _create_test_client(tmp_path: Path) -> tuple[TestClient, str]:
    db_file = tmp_path / "agentguard_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    _run_alembic(db_url, "upgrade", "head")

    settings = Settings(
        _env_file=None,
        app_env=AppEnvironment.TEST,
        app_mode=RuntimeMode.MOCK,
        local_only_mode=True,
        cors_allow_origins_raw="http://localhost:5173",
        rate_limit_default="200/minute",
        rate_limit_health="200/minute",
        database_url=SecretStr(db_url),
        supabase_url="https://example-project.supabase.co",
        supabase_use_jwks=False,
        supabase_jwt_secret=SecretStr(TEST_JWT_SECRET),
    )
    app = create_app(settings)
    return TestClient(app), db_url


def test_alembic_migrations_upgrade_downgrade_upgrade(tmp_path: Path) -> None:
    db_file = tmp_path / "migration_check.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    expected_tables = {
        "organizations",
        "user_profiles",
        "organization_members",
        "agents",
        "workflows",
        "workflow_executions",
        "agent_executions",
        "claims",
        "claim_dependencies",
        "evidence_records",
        "verification_results",
        "injected_faults",
        "recovery_operations",
        "telemetry_metrics",
        "audit_logs",
    }

    _run_alembic(db_url, "upgrade", "head")

    engine = create_engine(db_url)
    tables_after_up = set(inspect(engine).get_table_names())
    assert expected_tables.issubset(tables_after_up)
    engine.dispose()

    _run_alembic(db_url, "downgrade", "base")

    engine = create_engine(db_url)
    tables_after_down = set(inspect(engine).get_table_names())
    assert expected_tables.isdisjoint(tables_after_down)
    engine.dispose()

    _run_alembic(db_url, "upgrade", "head")


def test_migration_0002_contains_non_recursive_postgres_rls_and_trigger() -> None:
    source = (BACKEND_DIR / "alembic" / "versions" / "0002_rls_and_audit_trigger.py").read_text(
        encoding="utf-8"
    )
    assert "SECURITY DEFINER" in source
    assert "SET search_path = public, pg_temp" in source
    assert "trg_audit_logs_immutable" in source
    assert "BEFORE UPDATE OR DELETE ON audit_logs" in source
    assert "ENABLE ROW LEVEL SECURITY" in source
    assert "agentguard_is_org_member" in source
    assert "agentguard_has_org_role" in source
    assert "user_profiles" in source
    assert "organization_members" in source
    assert "audit_logs_tenant_select" in source


def test_unauthenticated_and_invalid_jwts_are_rejected(tmp_path: Path) -> None:
    client, _ = _create_test_client(tmp_path)

    assert client.get("/auth/me").status_code == 401
    assert client.post("/orgs", json={"name": "Org X", "slug": "org-x"}).status_code == 401

    bad_tokens = [
        "not-a-jwt",
        jwt.encode({"sub": "u1", "email": "a@example.com"}, "", algorithm="none"),
        _make_token(sub="u1", email="a@example.com", exp_offset=-60),
        _make_token(sub="u1", email="a@example.com", aud="wrong-aud"),
        _make_token(
            sub="u1",
            email="a@example.com",
            secret="wrong-" + "hs256-signing-secret-key-0123456789abcdef",
        ),
    ]
    for tok in bad_tokens:
        resp = client.get("/auth/me", headers={"Authorization": f"Bearer {tok}"})
        assert resp.status_code == 401, f"Expected 401 for invalid token, got {resp.status_code}"


def test_db_health_endpoint_ok_and_503_when_unconfigured(tmp_path: Path) -> None:
    client, _ = _create_test_client(tmp_path)
    ok = client.get("/health/db")
    assert ok.status_code == 200
    assert ok.json()["status"] == "ok"

    no_db_settings = Settings(
        _env_file=None,
        app_env=AppEnvironment.TEST,
        app_mode=RuntimeMode.MOCK,
        local_only_mode=True,
        cors_allow_origins_raw="http://localhost:5173",
        database_url=None,
    )
    unconfigured_client = TestClient(create_app(no_db_settings))
    fail = unconfigured_client.get("/health/db")
    assert fail.status_code == 503
    assert "sqlite" not in fail.text.lower()
    assert "postgres" not in fail.text.lower()


def test_cross_tenant_isolation_and_rbac_enforcement(tmp_path: Path) -> None:
    client, _ = _create_test_client(tmp_path)

    tok_a = _make_token(sub="user-a", email="alice@org1.example.com")
    tok_b = _make_token(sub="user-b", email="bob@org2.example.com")

    org1_resp = client.post(
        "/orgs",
        json={"name": "Org One", "slug": "org-one"},
        headers={"Authorization": f"Bearer {tok_a}"},
    )
    assert org1_resp.status_code == 201
    org1_id = org1_resp.json()["id"]

    org2_resp = client.post(
        "/orgs",
        json={"name": "Org Two", "slug": "org-two"},
        headers={"Authorization": f"Bearer {tok_b}"},
    )
    assert org2_resp.status_code == 201
    org2_id = org2_resp.json()["id"]

    wf1_resp = client.post(
        f"/orgs/{org1_id}/workflows",
        json={"name": "Pipeline One", "topology": "linear"},
        headers={"Authorization": f"Bearer {tok_a}"},
    )
    assert wf1_resp.status_code == 201

    wf2_resp = client.post(
        f"/orgs/{org2_id}/workflows",
        json={"name": "Secret Pipeline Two", "topology": "mesh"},
        headers={"Authorization": f"Bearer {tok_b}"},
    )
    assert wf2_resp.status_code == 201
    wf2_id = wf2_resp.json()["id"]

    # User A in Org 1 MUST NOT read, list, create, update, or verify Org 2 data.
    assert (
        client.get(
            f"/orgs/{org2_id}/workflows", headers={"Authorization": f"Bearer {tok_a}"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/orgs/{org2_id}/workflows",
            json={"name": "Injected", "topology": "star"},
            headers={"Authorization": f"Bearer {tok_a}"},
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/orgs/{org2_id}/workflows/{wf2_id}", headers={"Authorization": f"Bearer {tok_a}"}
        ).status_code
        == 403
    )
    # IDOR check: Org 2 workflow ID queried under Org 1 path must return 404.
    assert (
        client.get(
            f"/orgs/{org1_id}/workflows/{wf2_id}", headers={"Authorization": f"Bearer {tok_a}"}
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"/orgs/{org1_id}/workflows/{wf2_id}",
            json={"name": "Tampered"},
            headers={"Authorization": f"Bearer {tok_a}"},
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/orgs/{org2_id}/audit-logs", headers={"Authorization": f"Bearer {tok_a}"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/orgs/{org2_id}/audit-logs/verify", headers={"Authorization": f"Bearer {tok_a}"}
        ).status_code
        == 403
    )

    # RBAC: viewer with spoofed JWT role claim remains read-only.
    tok_v = _make_token(
        sub="user-v",
        email="viewer@org1.example.com",
        extra_claims={"role": "admin", "user_metadata": {"role": "admin"}},
    )
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {tok_v}"}).status_code == 200
    session_factory = client.app.state.session_factory  # type: ignore[attr-defined]
    with session_factory() as db:
        db.add(OrganizationMember(org_id=org1_id, user_id="user-v", role="viewer"))
        db.commit()

    assert (
        client.get(
            f"/orgs/{org1_id}/workflows", headers={"Authorization": f"Bearer {tok_v}"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/orgs/{org1_id}/workflows",
            json={"name": "Blocked Viewer Write", "topology": "linear"},
            headers={"Authorization": f"Bearer {tok_v}"},
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/orgs/{org1_id}/audit-logs", headers={"Authorization": f"Bearer {tok_v}"}
        ).status_code
        == 403
    )
    # Reject client-sent extra role fields in body via extra="forbid".
    assert (
        client.post(
            f"/orgs/{org1_id}/workflows",
            json={"name": "Extra Role", "topology": "linear", "role": "admin"},
            headers={"Authorization": f"Bearer {tok_a}"},
        ).status_code
        == 422
    )


def test_audit_chain_login_event_and_tamper_detection(tmp_path: Path) -> None:
    client, db_url = _create_test_client(tmp_path)
    tok = _make_token(sub="user-audit", email="auditor@org.example.com")

    org = client.post(
        "/orgs",
        json={"name": "Audit Org", "slug": "audit-org"},
        headers={"Authorization": f"Bearer {tok}"},
    ).json()
    org_id = org["id"]

    login_evt = client.post("/auth/login-event", headers={"Authorization": f"Bearer {tok}"})
    assert login_evt.status_code == 200
    assert org_id in login_evt.json()["recorded_for_orgs"]

    wf = client.post(
        f"/orgs/{org_id}/workflows",
        json={"name": "Tracked WF", "topology": "linear"},
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert wf.status_code == 201

    ok = client.post(
        f"/orgs/{org_id}/audit-logs/verify", headers={"Authorization": f"Bearer {tok}"}
    )
    assert ok.status_code == 200
    assert ok.json()["valid"] is True
    assert ok.json()["records_checked"] == 3

    engine = create_engine(db_url)
    # Tamper payload of record #1 directly in DB.
    with Session(engine) as db:
        row = db.execute(
            select(AuditLog).where(AuditLog.org_id == org_id, AuditLog.sequence_number == 1)
        ).scalar_one()
        original_payload = dict(row.payload)
        row.payload = {"email_domain": "tampered.example.com"}
        db.commit()

    tampered = client.post(
        f"/orgs/{org_id}/audit-logs/verify", headers={"Authorization": f"Bearer {tok}"}
    )
    assert tampered.status_code == 200
    assert tampered.json()["valid"] is False
    assert tampered.json()["broken_sequence_number"] == 1
    assert "mismatch" in tampered.json()["reason"].lower()

    # Restore payload, then delete middle record to verify gap detection.
    with Session(engine) as db:
        row = db.execute(
            select(AuditLog).where(AuditLog.org_id == org_id, AuditLog.sequence_number == 1)
        ).scalar_one()
        row.payload = original_payload
        db.commit()
        assert verify_org_audit_chain(db, org_id).valid is True

        db.delete(row)
        db.commit()
        gap_report = verify_org_audit_chain(db, org_id)
        assert gap_report.valid is False
        assert gap_report.broken_sequence_number == 2
        assert "gap" in (gap_report.reason or "").lower()

    # Verify fresh chain starts from GENESIS_HASH and breaks on bad prev_hash.
    with Session(engine) as db:
        org2 = Organization(id="org-gap", name="Fresh", slug="fresh")
        db.add(org2)
        db.commit()
        first = append_audit_log(
            db,
            org_id="org-gap",
            actor_id="sys",
            actor_role="admin",
            event_type=AuditEventType.CONFIG_CHANGED,
            resource_type="org",
            resource_id="org-gap",
        )
        assert first.prev_hash == GENESIS_HASH
        second = append_audit_log(
            db,
            org_id="org-gap",
            actor_id="sys",
            actor_role="admin",
            event_type=AuditEventType.SECURITY_EVENT,
            resource_type="org",
            resource_id="org-gap",
        )
        second.prev_hash = "f" * 64
        db.commit()
        bad_prev = verify_org_audit_chain(db, "org-gap")
        assert bad_prev.valid is False
        assert bad_prev.broken_sequence_number == 1
        assert "prev_hash" in (bad_prev.reason or "")
    engine.dispose()


def test_db_check_constraints_enforce_invariants(tmp_path: Path) -> None:
    client, _ = _create_test_client(tmp_path)
    session_factory = client.app.state.session_factory  # type: ignore[attr-defined]
    with session_factory() as db:
        db.add(Organization(id="o1", name="Org", slug="org"))
        db.flush()
        db.add(Workflow(id="w1", org_id="o1", name="WF", topology="linear"))
        db.flush()
        db.add(
            WorkflowExecution(
                id="r1",
                org_id="o1",
                workflow_id="w1",
                seed=42,
                mode="MOCK",
                defense_mode="agentguard",
            )
        )
        db.flush()
        db.add(
            Claim(id="c1", org_id="o1", workflow_execution_id="r1", origin_agent="a", statement="s")
        )
        db.commit()

        # Self-cycle blocked by check constraint.
        db.add(
            ClaimDependency(
                org_id="o1",
                workflow_execution_id="r1",
                parent_claim_id="c1",
                child_claim_id="c1",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Tier 1 nonzero tokens blocked by check constraint.
        db.add(
            VerificationResultRecord(
                org_id="o1",
                workflow_execution_id="r1",
                claim_id="c1",
                tier="tier_1",
                status="verified",
                latency_ms=10.0,
                tokens_used=5,
                rationale="invalid",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Non-simulated fault blocked by check constraint.
        db.add(
            InjectedFault(
                org_id="o1",
                workflow_execution_id="r1",
                fault_type="numeric_drift",
                target_agent="analyst",
                seed=42,
                intensity=1.0,
                simulated_only=False,
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
