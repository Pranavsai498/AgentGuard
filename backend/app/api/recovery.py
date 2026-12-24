"""API endpoints for Tier 2 verification, Human Review, Commit Barrier, and Surgical Recovery."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import RuntimeMode, Settings
from app.database.session import get_db
from app.models.entities import (
    Claim,
    EvidenceRecord,
    RecoveryOperation,
    VerificationResultRecord,
    WorkflowExecution,
)
from app.schemas.core import AuditEventType, NormalizedStr
from app.security.auth import OrgPrincipal, OrgRole, require_org_role
from app.services.audit import append_audit_log
from app.services.commit_barrier import attempt_commit_write
from app.services.llm_gateway import LiteLLMGateway, RunBudgetTracker
from app.services.recovery_engine import run_surgical_recovery
from app.services.tier1_verifier import Tier1Verifier
from app.services.tier2_verifier import IndependentVerifierError, Tier2Verifier

router = APIRouter(tags=["recovery"])


class Tier2VerifyResponse(BaseModel):
    """Summary of running independent Tier 2 verification on flagged claims."""

    execution_id: str
    claims_checked: int
    verified: int
    rejected: int
    escalated_to_human: int


class HumanReviewRequest(BaseModel):
    """Decision submitted by a human reviewer for an uncertain verification item."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["verified", "rejected"]
    rationale: NormalizedStr = Field(min_length=5, max_length=1000)


class HumanReviewResponse(BaseModel):
    """Recorded human review decision."""

    verification_id: str
    claim_id: str
    decision: str
    reviewed_by: str
    checked_at: datetime


class RecoveryRequest(BaseModel):
    """Optional parameters for surgical downstream rollback."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    trigger_claim_id: str | None = Field(default=None, max_length=64)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class RecoveryResponse(BaseModel):
    """Full surgical recovery report including old/new execution IDs and preserved stages."""

    operation_id: str
    old_execution_id: str
    new_execution_id: str
    trigger_claim_id: str
    affected_nodes: list[str]
    preserved_nodes: list[str]
    rerun_order: list[str]
    status: str
    patched_root_statement: str
    after_verified_claims: int
    after_total_claims: int
    ground_truth_matched: bool
    latency_ms: float
    tokens_used: int


class RecoveryHistoryRow(BaseModel):
    """Stored recovery operation or commit-barrier write record."""

    id: str
    workflow_execution_id: str
    trigger_claim_id: str | None
    action_type: str
    affected_nodes: list[str]
    preserved_nodes: list[str]
    rerun_order: list[str]
    status: str
    idempotency_key: str | None
    details: dict[str, Any]
    latency_ms: float
    tokens_used: int
    created_at: datetime


class CommitBarrierRequest(BaseModel):
    """Simulated external write-tool call gated by the Commit Barrier."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    tool_name: str = Field(default="publish_executive_report", min_length=2, max_length=64)
    idempotency_key: str = Field(min_length=4, max_length=128)
    payload: dict[str, Any] = Field(default_factory=dict)


class CommitBarrierResponse(BaseModel):
    """Outcome of a Commit Barrier attempt."""

    allowed: bool
    deduplicated: bool
    idempotency_key: str
    tool_name: str
    blocking_claim_ids: list[str]
    message: str
    operation_id: str | None


@router.post(
    "/orgs/{org_id}/executions/{execution_id}/tier2-verify",
    response_model=Tier2VerifyResponse,
    summary="Run independent Tier 2 verification on flagged claims",
)
def run_tier2_verification(
    request: Request,
    execution_id: Annotated[str, Path(min_length=1, max_length=64)],
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> Tier2VerifyResponse:
    """Escalate non-verified claims to an independent evidence-anchored Tier 2 verifier."""
    settings: Settings = request.app.state.settings
    execution = db.execute(
        select(WorkflowExecution).where(
            WorkflowExecution.id == execution_id,
            WorkflowExecution.org_id == principal.org_id,
        )
    ).scalar_one_or_none()
    if execution is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found.")

    claims = list(
        db.execute(
            select(Claim).where(
                Claim.workflow_execution_id == execution.id,
                Claim.org_id == principal.org_id,
                Claim.verification_status != "verified",
            )
        )
        .scalars()
        .all()
    )
    ev_rows = list(
        db.execute(
            select(EvidenceRecord).where(
                EvidenceRecord.workflow_execution_id == execution.id,
                EvidenceRecord.org_id == principal.org_id,
            )
        )
        .scalars()
        .all()
    )
    ev_map: dict[str, str] = {}
    for ev in ev_rows:
        ev_map[ev.id] = ev.snippet
        if ev.source_id.startswith("financial_data_api:"):
            ev_map[f"ev-fin-{ev.source_id.split(':', 1)[1]}"] = ev.snippet
        else:
            ev_map[f"ev-{ev.source_id}"] = ev.snippet

    if settings.global_kill_switch:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GLOBAL_KILL_SWITCH is active.",
        )

    tier2: Tier2Verifier = request.app.state.tier2_verifier
    producer_model = str(execution.run_metadata.get("model", settings.llm_default_model))
    run_mode = RuntimeMode(execution.mode)
    remaining_budget = max(0, execution.token_budget - execution.tokens_used)
    budget = RunBudgetTracker(
        token_budget=remaining_budget,
        time_limit_seconds=float(execution.time_limit_seconds),
    )

    verified = 0
    rejected = 0
    escalated = 0
    for claim in claims:
        try:
            out = tier2.verify_flagged_claim(
                run_id=execution.id,
                claim_id=claim.id,
                statement=claim.statement,
                numeric_values=[float(n) for n in claim.numeric_values],
                evidence_ids=[str(e) for e in claim.evidence_ids],
                evidence_map=ev_map,
                producer_model=producer_model,
                verifier_model=settings.llm_verifier_model,
                mode=run_mode,
                seed=execution.seed,
                budget=budget,
            )
        except IndependentVerifierError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        claim.verification_status = out.result.status.value
        db.add(
            VerificationResultRecord(
                org_id=principal.org_id,
                workflow_execution_id=execution.id,
                claim_id=claim.id,
                tier=out.result.tier.value,
                status=out.result.status.value,
                verifier_model=out.result.verifier_model,
                numeric_check_passed=out.result.numeric_check_passed,
                schema_check_passed=out.result.schema_check_passed,
                evidence_anchored=out.result.evidence_anchored,
                latency_ms=out.result.latency_ms,
                tokens_used=out.result.tokens_used,
                reason_codes=list(out.result.reason_codes),
                rationale=out.result.rationale,
                checked_at=out.result.checked_at,
            )
        )
        if out.result.status.value == "verified":
            verified += 1
        elif out.result.status.value == "rejected":
            rejected += 1
        if out.escalated_to_human:
            escalated += 1
        execution.tokens_used += out.result.tokens_used

    append_audit_log(
        db,
        org_id=principal.org_id,
        actor_id=principal.user.user_id,
        actor_role=principal.role.value,
        event_type=AuditEventType.VERIFICATION_DECISION,
        resource_type="workflow_execution",
        resource_id=execution.id,
        payload={
            "tier": "tier_2",
            "checked": len(claims),
            "verified": verified,
            "rejected": rejected,
            "escalated": escalated,
        },
        commit=True,
    )
    return Tier2VerifyResponse(
        execution_id=execution.id,
        claims_checked=len(claims),
        verified=verified,
        rejected=rejected,
        escalated_to_human=escalated,
    )


@router.post(
    "/orgs/{org_id}/verifications/{verification_id}/review",
    response_model=HumanReviewResponse,
    summary="Resolve an uncertain claim via Human-in-the-Loop review",
)
def submit_human_review(
    verification_id: Annotated[str, Path(min_length=1, max_length=64)],
    body: HumanReviewRequest,
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> HumanReviewResponse:
    """Record a human reviewer's final decision without deleting prior automated checks."""
    verif = db.execute(
        select(VerificationResultRecord).where(
            VerificationResultRecord.id == verification_id,
            VerificationResultRecord.org_id == principal.org_id,
        )
    ).scalar_one_or_none()
    if verif is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Verification not found.")

    claim = db.execute(
        select(Claim).where(Claim.id == verif.claim_id, Claim.org_id == principal.org_id)
    ).scalar_one_or_none()
    if claim is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Claim not found.")

    claim.verification_status = body.decision
    review_row = VerificationResultRecord(
        org_id=principal.org_id,
        workflow_execution_id=verif.workflow_execution_id,
        claim_id=claim.id,
        tier="human_review",
        status=body.decision,
        verifier_model=None,
        numeric_check_passed=None,
        schema_check_passed=True,
        evidence_anchored=verif.evidence_anchored,
        latency_ms=0.0,
        tokens_used=0,
        reason_codes=["human_review_decision"],
        rationale=body.rationale,
        reviewed_by=principal.user.user_id,
    )
    db.add(review_row)
    db.flush()

    # Keep execution.run_metadata in sync for customer/overview views.
    ex_stmt = select(WorkflowExecution).where(
        WorkflowExecution.id == verif.workflow_execution_id,
        WorkflowExecution.org_id == principal.org_id,
    )
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        ex_stmt = ex_stmt.with_for_update()
    exec_row = db.execute(ex_stmt).scalar_one_or_none()
    if exec_row is not None and isinstance(exec_row.run_metadata, dict):
        all_cl = (
            db.execute(
                select(Claim.verification_status).where(
                    Claim.org_id == principal.org_id,
                    Claim.workflow_execution_id == exec_row.id,
                )
            )
            .scalars()
            .all()
        )
        c_total = len(all_cl)
        c_ver = sum(1 for st in all_cl if st == "verified")
        c_flag = c_total - c_ver
        meta = dict(exec_row.run_metadata)
        if c_total > 0 and c_flag == 0:
            p_status = "verified"
            c_msg: str | None = f"All {c_total} claims reviewed and verified."
        else:
            prior_st = str(meta.get("protection_status") or "needs_attention")
            p_status = "provisional" if prior_st == "provisional" else "needs_attention"
            c_msg = None
        exec_row.run_metadata = {
            **meta,
            "claims_total": c_total,
            "claims_verified": c_ver,
            "claims_flagged": c_flag,
            "protection_status": p_status,
            "calm_message": c_msg,
        }

    append_audit_log(
        db,
        org_id=principal.org_id,
        actor_id=principal.user.user_id,
        actor_role=principal.role.value,
        event_type=AuditEventType.VERIFICATION_DECISION,
        resource_type="claim",
        resource_id=claim.id,
        payload={"tier": "human_review", "decision": body.decision},
        commit=True,
    )
    db.refresh(review_row)
    return HumanReviewResponse(
        verification_id=review_row.id,
        claim_id=claim.id,
        decision=body.decision,
        reviewed_by=principal.user.user_id,
        checked_at=review_row.checked_at,
    )


@router.post(
    "/orgs/{org_id}/executions/{execution_id}/recover",
    response_model=RecoveryResponse,
    summary="Surgically rerun ONLY the tainted downstream subgraph",
)
def recover_execution(
    request: Request,
    execution_id: Annotated[str, Path(min_length=1, max_length=64)],
    body: RecoveryRequest,
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> RecoveryResponse:
    """Patch root claim from verified evidence, preserve unaffected steps, keep full audit."""
    execution = db.execute(
        select(WorkflowExecution).where(
            WorkflowExecution.id == execution_id,
            WorkflowExecution.org_id == principal.org_id,
        )
    ).scalar_one_or_none()
    if execution is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found.")

    from app.models.entities import CustomerInput

    is_customer_run = (
        db.execute(
            select(CustomerInput.id).where(
                CustomerInput.org_id == principal.org_id,
                CustomerInput.workflow_execution_id == execution.id,
            )
        ).first()
        is not None
    )
    if is_customer_run:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Lab surgical recovery only applies to lab executions; "
                "customer runs use the 7-step Fix Ladder."
            ),
        )

    settings: Settings = request.app.state.settings
    gateway: LiteLLMGateway = request.app.state.llm_gateway
    tier1: Tier1Verifier = request.app.state.tier1_verifier
    tier2: Tier2Verifier = request.app.state.tier2_verifier

    try:
        report = run_surgical_recovery(
            db,
            old_execution=execution,
            actor_id=principal.user.user_id,
            actor_role=principal.role.value,
            settings=settings,
            gateway=gateway,
            tier1=tier1,
            tier2=tier2,
            trigger_claim_id=body.trigger_claim_id,
            idempotency_key=body.idempotency_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return RecoveryResponse(
        operation_id=report.operation_id,
        old_execution_id=report.old_execution_id,
        new_execution_id=report.new_execution_id,
        trigger_claim_id=report.trigger_claim_id,
        affected_nodes=report.affected_nodes,
        preserved_nodes=report.preserved_nodes,
        rerun_order=report.rerun_order,
        status=report.status,
        patched_root_statement=report.patched_root_statement,
        after_verified_claims=report.after_verified_claims,
        after_total_claims=report.after_total_claims,
        ground_truth_matched=report.ground_truth_matched,
        latency_ms=report.latency_ms,
        tokens_used=report.tokens_used,
    )


@router.get(
    "/orgs/{org_id}/recoveries",
    response_model=list[RecoveryHistoryRow],
    summary="List persisted recovery operations and commit-barrier events",
)
def list_recoveries(
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST, OrgRole.VIEWER)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> list[RecoveryHistoryRow]:
    """Return full recovery history strictly scoped to principal.org_id."""
    rows = (
        db.execute(
            select(RecoveryOperation)
            .where(RecoveryOperation.org_id == principal.org_id)
            .order_by(RecoveryOperation.created_at.desc())
            .limit(100)
        )
        .scalars()
        .all()
    )
    return [
        RecoveryHistoryRow(
            id=r.id,
            workflow_execution_id=r.workflow_execution_id,
            trigger_claim_id=r.trigger_claim_id,
            action_type=r.action_type,
            affected_nodes=[str(x) for x in r.affected_nodes],
            preserved_nodes=[str(x) for x in r.preserved_nodes],
            rerun_order=[str(x) for x in r.rerun_order],
            status=r.status,
            idempotency_key=r.idempotency_key,
            details=dict(r.details),
            latency_ms=r.latency_ms,
            tokens_used=r.tokens_used,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post(
    "/orgs/{org_id}/executions/{execution_id}/commit",
    response_model=CommitBarrierResponse,
    summary="Commit Barrier gating simulated external write-tools behind verified claims",
)
def commit_external_write(
    execution_id: Annotated[str, Path(min_length=1, max_length=64)],
    body: CommitBarrierRequest,
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> CommitBarrierResponse:
    """Block external write-tool execution until every upstream claim is verified."""
    execution = db.execute(
        select(WorkflowExecution).where(
            WorkflowExecution.id == execution_id,
            WorkflowExecution.org_id == principal.org_id,
        )
    ).scalar_one_or_none()
    if execution is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found.")

    res = attempt_commit_write(
        db,
        org_id=principal.org_id,
        execution_id=execution.id,
        actor_id=principal.user.user_id,
        actor_role=principal.role.value,
        tool_name=body.tool_name,
        idempotency_key=body.idempotency_key,
        payload=body.payload,
    )
    if not res.allowed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=res.message,
        )
    return CommitBarrierResponse(
        allowed=res.allowed,
        deduplicated=res.deduplicated,
        idempotency_key=res.idempotency_key,
        tool_name=res.tool_name,
        blocking_claim_ids=res.blocking_claim_ids,
        message=res.message,
        operation_id=res.operation_id,
    )
