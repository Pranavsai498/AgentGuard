"""Whitelisted Ask AgentGuard retrieval & confirmation-gated action tools (Part C1-C3).

Zero raw SQL, zero shell access, strict org_id isolation on every single query.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from typing import Any

import networkx as nx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import RuntimeMode, Settings
from app.models.entities import (
    Claim,
    ClaimDependency,
    CustomerInput,
    EvidenceRecord,
    IncidentReport,
    RecoveryOperation,
    VerificationResultRecord,
    WorkflowExecution,
)
from app.schemas.core import AuditEventType
from app.services.audit import append_audit_log
from app.services.customer_telemetry import compute_customer_telemetry
from app.services.llm_gateway import RunBudgetTracker
from app.services.tier2_verifier import Tier2Verifier

ALLOWED_CHAT_ACTIONS = frozenset(
    {
        "reverify_claim_tier2",
        "rerun_from_step",
        "exclude_source_and_rerun",
        "retry_fix_alternate_model",
    }
)

_FALLBACK_KEY = secrets.token_bytes(32)


def _signing_key(settings: Settings) -> bytes:
    if settings.supabase_jwt_secret is not None:
        raw = settings.supabase_jwt_secret.get_secret_value().strip()
        if len(raw) >= 16:
            return hmac.new(
                raw.encode("utf-8"), b"agentguard-chat-action-v1", hashlib.sha256
            ).digest()
    return _FALLBACK_KEY


def _params_digest(params: dict[str, Any] | None) -> str:
    canonical = json.dumps(params or {}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def issue_confirmation_token(
    *,
    settings: Settings,
    org_id: str,
    session_id: str,
    action_id: str,
    action_type: str,
    execution_id: str = "",
    user_id: str = "",
    params: dict[str, Any] | None = None,
    expires_at: int | None = None,
) -> str:
    """Create a domain-separated HMAC confirmation token bound to org/session/user/run/params."""
    exp = int(expires_at) if expires_at is not None else int(time.time()) + 900
    msg = (
        f"{org_id}|{session_id}|{user_id}|{execution_id}|{action_id}|{action_type}|"
        f"{_params_digest(params)}|{exp}"
    ).encode()
    sig = hmac.new(_signing_key(settings), msg, hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def verify_confirmation_token(
    *,
    settings: Settings,
    org_id: str,
    session_id: str,
    action_id: str,
    action_type: str,
    provided_token: str,
    execution_id: str = "",
    user_id: str = "",
    params: dict[str, Any] | None = None,
) -> bool:
    """Constant-time, expiry-checked verification for chat action confirmation tokens."""
    token = provided_token.strip()
    if "." not in token:
        return False
    exp_raw, sig = token.split(".", 1)
    if not exp_raw.isdigit():
        return False
    exp = int(exp_raw)
    if exp < int(time.time()):
        return False
    expected = issue_confirmation_token(
        settings=settings,
        org_id=org_id,
        session_id=session_id,
        action_id=action_id,
        action_type=action_type,
        execution_id=execution_id,
        user_id=user_id,
        params=params,
        expires_at=exp,
    )
    return hmac.compare_digest(expected, f"{exp}.{sig}")


def retrieve_run_context(
    db: Session,
    *,
    org_id: str,
    execution_id: str,
) -> dict[str, Any] | None:
    """Load strictly tenant-scoped run data (claims, evidence, DAG, verifications, incidents)."""
    row = db.execute(
        select(CustomerInput, WorkflowExecution)
        .join(WorkflowExecution, WorkflowExecution.id == CustomerInput.workflow_execution_id)
        .where(
            CustomerInput.org_id == org_id,
            CustomerInput.workflow_execution_id == execution_id,
            CustomerInput.deleted_by_customer.is_(False),
        )
    ).first()
    if row is None:
        return None
    ci, ex = row[0], row[1]

    claims = (
        db.execute(
            select(Claim).where(
                Claim.org_id == org_id,
                Claim.workflow_execution_id == execution_id,
            )
        )
        .scalars()
        .all()
    )
    deps = (
        db.execute(
            select(ClaimDependency).where(
                ClaimDependency.org_id == org_id,
                ClaimDependency.workflow_execution_id == execution_id,
            )
        )
        .scalars()
        .all()
    )
    evidences = (
        db.execute(
            select(EvidenceRecord).where(
                EvidenceRecord.org_id == org_id,
                EvidenceRecord.workflow_execution_id == execution_id,
            )
        )
        .scalars()
        .all()
    )
    verifs = (
        db.execute(
            select(VerificationResultRecord).where(
                VerificationResultRecord.org_id == org_id,
                VerificationResultRecord.workflow_execution_id == execution_id,
            )
        )
        .scalars()
        .all()
    )
    incident = (
        db.execute(
            select(IncidentReport)
            .where(
                IncidentReport.org_id == org_id,
                IncidentReport.workflow_execution_id == execution_id,
            )
            .order_by(IncidentReport.created_at.desc())
        )
        .scalars()
        .first()
    )
    ops = (
        db.execute(
            select(RecoveryOperation)
            .where(
                RecoveryOperation.org_id == org_id,
                RecoveryOperation.workflow_execution_id == execution_id,
            )
            .order_by(RecoveryOperation.created_at.asc())
        )
        .scalars()
        .all()
    )

    dag: nx.DiGraph = nx.DiGraph()
    for cl in claims:
        dag.add_node(cl.id, agent=cl.origin_agent)
    for dep in deps:
        if dep.parent_claim_id in dag and dep.child_claim_id in dag:
            dag.add_edge(dep.parent_claim_id, dep.child_claim_id)

    return {
        "customer_input": ci,
        "execution": ex,
        "claims": claims,
        "evidences": evidences,
        "verifications": verifs,
        "incident": incident,
        "recovery_ops": ops,
        "dag": dag,
    }


def get_org_metrics_summary(db: Session, org_id: str) -> dict[str, Any]:
    """Return customer telemetry metrics strictly scoped to org_id."""
    return compute_customer_telemetry(db, org_id, run_kind="customer")


def execute_confirmed_chat_action(
    *,
    db: Session,
    org_id: str,
    user_id: str,
    actor_role: str,
    execution_id: str,
    action_type: str,
    params: dict[str, Any],
    settings: Settings,
    tier2_verifier: Tier2Verifier,
    mode: RuntimeMode,
) -> dict[str, Any]:
    """Execute one whitelisted action ONLY after confirmation-token verification."""
    if action_type not in ALLOWED_CHAT_ACTIONS:
        raise ValueError(f"Disallowed chat action '{action_type}'.")

    ctx = retrieve_run_context(db, org_id=org_id, execution_id=execution_id)
    if ctx is None:
        raise ValueError("Run not found for this organization.")

    claims: list[Claim] = ctx["claims"]
    evidences: list[EvidenceRecord] = ctx["evidences"]
    ev_map = {ev.id: ev.snippet for ev in evidences}
    detail: str

    if action_type == "reverify_claim_tier2":
        requested_claim_id = params.get("claim_id")
        target = next((c for c in claims if c.id == requested_claim_id), None)
        if target is None:
            raise ValueError("Claim not found.")
        budget = RunBudgetTracker(token_budget=4000, time_limit_seconds=30.0)
        out = tier2_verifier.verify_flagged_claim(
            run_id=execution_id,
            claim_id=target.id,
            statement=target.statement,
            numeric_values=[float(v) for v in target.numeric_values],
            evidence_ids=[str(e) for e in target.evidence_ids],
            evidence_map=ev_map,
            producer_model=settings.llm_default_model,
            verifier_model=settings.llm_verifier_model,
            mode=mode,
            seed=42,
            budget=budget,
        )
        db.add(
            VerificationResultRecord(
                org_id=org_id,
                workflow_execution_id=execution_id,
                claim_id=target.id,
                tier="tier_2",
                status=out.result.status.value,
                verifier_model=out.result.verifier_model,
                numeric_check_passed=out.result.numeric_check_passed,
                schema_check_passed=out.result.schema_check_passed,
                evidence_anchored=out.result.evidence_anchored,
                latency_ms=out.result.latency_ms,
                tokens_used=out.result.tokens_used,
                reason_codes=list(out.result.reason_codes),
                rationale=out.result.rationale,
            )
        )
        target.verification_status = out.result.status.value
        db.flush()
        execution_row = db.get(WorkflowExecution, execution_id)
        if execution_row is not None:
            from app.services.run_totals import recompute_run_claim_totals

            recompute_run_claim_totals(
                db, org_id, execution_id, execution_row, dict(execution_row.run_metadata or {})
            )
        detail = (
            f"Tier 2 re-verified claim [{target.id[:8]}] as '{out.result.status.value}': "
            f"{out.result.rationale}"
        )
    elif action_type in {
        "rerun_from_step",
        "exclude_source_and_rerun",
        "retry_fix_alternate_model",
    }:
        # Be strictly honest: do not claim an asynchronous rerun ran when none was queued.
        detail = (
            f"Action '{action_type}' is not automated in chat yet — open Past Runs or run a new "
            f"task on /workspace with your updated sources/instructions (run {execution_id[:8]})."
        )
        return {"action_type": action_type, "status": "unsupported", "detail": detail}
    else:
        raise ValueError(f"Disallowed chat action '{action_type}'.")

    append_audit_log(
        db,
        org_id=org_id,
        actor_id=user_id,
        actor_role=actor_role,
        event_type=AuditEventType.RECOVERY_OPERATION,
        resource_type="chat_confirmed_action",
        resource_id=execution_id,
        payload={"action_type": action_type, "detail": detail[:240]},
        commit=True,
    )
    return {"action_type": action_type, "status": "executed", "detail": detail}
