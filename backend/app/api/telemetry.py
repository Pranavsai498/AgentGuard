"""Telemetry, Overview, non-secret Settings, and Split-Screen Live Demo endpoints."""

from __future__ import annotations

import hashlib
import time
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import RuntimeMode, Settings
from app.database.session import get_db
from app.models.entities import (
    Agent,
    AgentExecution,
    AuditLog,
    Claim,
    EvidenceRecord,
    RecoveryOperation,
    VerificationResultRecord,
    Workflow,
    WorkflowExecution,
)
from app.schemas.core import AuditEventType, TopologyType, VerificationOutcome
from app.security.auth import OrgPrincipal, OrgRole, require_org_role
from app.security.claim_extractor import extract_claims_rule_based
from app.services.audit import append_audit_log
from app.services.llm_gateway import LiteLLMGateway, RunBudgetTracker
from app.services.mistake_detector import find_best_grounding_snippet
from app.services.provenance_dag import compute_node_trust_score
from app.services.tier1_verifier import Tier1Verifier
from app.services.tier2_verifier import Tier2Verifier

router = APIRouter(tags=["telemetry"])


class SplitScreenDemoRequest(BaseModel):
    """Real source-verification and self-healing comparison (zero fault injection)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    topology: TopologyType = TopologyType.LINEAR
    source_text: str = Field(
        default="Quarterly revenue reached $12.4 million with 142 enterprise customers.",
        min_length=5,
        max_length=8000,
    )
    agent_draft: str = Field(
        default="Quarterly revenue reached $19.8 million with 142 enterprise customers.",
        min_length=5,
        max_length=4000,
    )
    seed: int = Field(default=42, ge=0, le=2_147_483_647)
    mode: RuntimeMode = RuntimeMode.MOCK


class SplitScreenFrame(BaseModel):
    """One animated timeline frame comparing Unprotected vs AgentGuard verification."""

    step_index: int
    title: str
    description: str
    left_nodes: dict[str, str]  # clean | tainted
    right_nodes: dict[str, str]  # clean | tainted | quarantined | healed


class SplitScreenDemoResponse(BaseModel):
    """Real-source check and re-healing comparison payload."""

    mode: str
    topology: str
    source_text: str
    agent_draft: str
    healed_output: str
    left_broke: bool
    left_affected_agents: list[str]
    left_latency_ms: float
    right_detected: bool
    right_healed: bool
    right_preserved_agents: list[str]
    right_rerun_agents: list[str]
    right_latency_ms: float
    frames: list[SplitScreenFrame]


class SafeSettingsResponse(BaseModel):
    """Non-secret runtime configuration exposed safely on the Settings page."""

    app_name: str
    app_version: str
    environment: str
    mode: str
    local_only_mode: bool
    kill_switch_active: bool
    llm_default_provider: str
    llm_default_model: str
    llm_verifier_provider: str
    llm_verifier_model: str
    allow_same_provider_verifier: bool = False
    llm_key_configured: bool
    database_configured: bool
    auth_configured: bool
    default_max_hops: int
    default_max_retries: int
    default_max_token_budget: int
    default_max_time_seconds: int
    rate_limit_default: str
    secrets_exposed: bool = False


def _run_split_screen(
    *,
    settings: Settings,
    gateway: LiteLLMGateway,
    tier1: Tier1Verifier,
    tier2: Tier2Verifier,
    req: SplitScreenDemoRequest,
) -> SplitScreenDemoResponse:
    del gateway
    if req.mode == RuntimeMode.LIVE and settings.local_only_mode:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="LIVE mode blocked while LOCAL_ONLY_MODE=true.",
        )
    if settings.global_kill_switch:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GLOBAL_KILL_SWITCH is active.",
        )

    # LEFT: Unprotected delivers the raw agent draft with zero verification pass.
    left_ms = 0.0

    # RIGHT: AgentGuard scans full draft and verifies ALL extracted claims against source_text.
    t_right = time.perf_counter()
    ev_map = {"src-1": req.source_text}
    extracted = extract_claims_rule_based(
        payload={"summary": req.agent_draft},
        default_evidence_ids=["src-1"],
    )
    claims_to_check = extracted.claims or []
    is_live = req.mode == RuntimeMode.LIVE
    mismatch = False
    reason = "All extracted claims matched your source document."
    flagged_statement = req.agent_draft
    t2_tokens = 0

    if not claims_to_check:
        t1_res, _backend = tier1.verify_claim(
            run_id=f"verify-{req.seed}",
            claim_id="verify-c1",
            statement=req.agent_draft,
            numeric_values=[],
            evidence_ids=["src-1"],
            evidence_map=ev_map,
        )
        if t1_res.status != VerificationOutcome.VERIFIED:
            mismatch = True
            reason = t1_res.rationale
    else:
        for idx, claim_item in enumerate(claims_to_check):
            cid = f"verify-c{idx + 1}"
            t1_res, _backend = tier1.verify_claim(
                run_id=f"verify-{req.seed}",
                claim_id=cid,
                statement=claim_item.statement,
                numeric_values=list(claim_item.numeric_values),
                evidence_ids=["src-1"],
                evidence_map=ev_map,
            )
            if t1_res.status == VerificationOutcome.VERIFIED:
                continue
            if t1_res.status in {
                VerificationOutcome.REJECTED,
                VerificationOutcome.INSUFFICIENT_EVIDENCE,
            }:
                mismatch = True
                flagged_statement = claim_item.statement
                reason = t1_res.rationale
                break
            try:
                t2_out = tier2.verify_flagged_claim(
                    run_id=f"verify-{req.seed}",
                    claim_id=cid,
                    statement=claim_item.statement,
                    numeric_values=list(claim_item.numeric_values),
                    evidence_ids=["src-1"],
                    evidence_map=ev_map,
                    producer_model=(
                        settings.llm_default_model if is_live else "mock/deterministic-v1"
                    ),
                    verifier_model=(
                        settings.llm_verifier_model
                        if is_live
                        else "mock/independent-evidence-verifier-v1"
                    ),
                    mode=req.mode,
                    seed=req.seed,
                    budget=(
                        RunBudgetTracker(token_budget=2000, time_limit_seconds=30.0)
                        if is_live
                        else None
                    ),
                )
            except Exception as exc:
                from app.services.tier2_verifier import IndependentVerifierError

                if isinstance(exc, IndependentVerifierError):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
                    ) from exc
                raise
            t2_tokens += t2_out.result.tokens_used
            if t2_out.result.status != VerificationOutcome.VERIFIED:
                mismatch = True
                flagged_statement = claim_item.statement
                reason = t2_out.result.rationale
                break
    statement = flagged_statement

    healed_output = req.agent_draft
    grounded_fix = False
    if mismatch:
        match = find_best_grounding_snippet(
            claim_text=statement,
            sources=[("src-1", req.source_text)],
        )
        if match is not None:
            _sid, snippet = match
            healed_output = snippet
            grounded_fix = True
        else:
            healed_output = f"The provided sources do not state: {statement[:220]}."
    right_ms = round((time.perf_counter() - t_right) * 1000.0, 2)

    if mismatch:
        frames = [
            SplitScreenFrame(
                step_index=0,
                title="Reading Source & Draft",
                description="Research reads your source document; Analysis produces a draft.",
                left_nodes={
                    "research": "clean",
                    "analysis": "clean",
                    "verification": "clean",
                    "report": "clean",
                },
                right_nodes={
                    "research": "clean",
                    "analysis": "clean",
                    "verification": "clean",
                    "report": "clean",
                },
            ),
            SplitScreenFrame(
                step_index=1,
                title="Real Mistake Detected",
                description=f"AgentGuard caught a real discrepancy: {reason[:160]}",
                left_nodes={
                    "research": "clean",
                    "analysis": "tainted",
                    "verification": "clean",
                    "report": "clean",
                },
                right_nodes={
                    "research": "clean",
                    "analysis": "quarantined",
                    "verification": "clean",
                    "report": "clean",
                },
            ),
            SplitScreenFrame(
                step_index=2,
                title=(
                    "Unchecked Spread vs Re-Grounding"
                    if grounded_fix
                    else "Unchecked Spread vs Honest Softening"
                ),
                description=(
                    "Left: mistake flows unchecked to Report. "
                    "Right: Research preserved; AgentGuard re-grounds from exact source snippet."
                    if grounded_fix
                    else "Left: unsupported claim flows unchecked. "
                    "Right: no backing snippet found, so the statement is softened honestly."
                ),
                left_nodes={
                    "research": "clean",
                    "analysis": "tainted",
                    "verification": "tainted",
                    "report": "tainted",
                },
                right_nodes={
                    "research": "clean",
                    "analysis": "healed" if grounded_fix else "quarantined",
                    "verification": "healed" if grounded_fix else "quarantined",
                    "report": "clean",
                },
            ),
            SplitScreenFrame(
                step_index=3,
                title=(
                    "Final Outcome: Healed & Verified"
                    if grounded_fix
                    else "Final Outcome: Softened (Needs Evidence)"
                ),
                description=(
                    "Right re-verified output matches source (Research untouched)."
                    if grounded_fix
                    else "No matching source snippet existed; AgentGuard avoided inventing facts."
                ),
                left_nodes={
                    "research": "clean",
                    "analysis": "tainted",
                    "verification": "tainted",
                    "report": "tainted",
                },
                right_nodes={
                    "research": "clean",
                    "analysis": "healed" if grounded_fix else "quarantined",
                    "verification": "healed" if grounded_fix else "quarantined",
                    "report": "healed" if grounded_fix else "quarantined",
                },
            ),
        ]
    else:
        frames = [
            SplitScreenFrame(
                step_index=0,
                title="Reading Source & Draft",
                description="Research reads your source document; Analysis produces a draft.",
                left_nodes={
                    "research": "clean",
                    "analysis": "clean",
                    "verification": "clean",
                    "report": "clean",
                },
                right_nodes={
                    "research": "clean",
                    "analysis": "clean",
                    "verification": "clean",
                    "report": "clean",
                },
            ),
            SplitScreenFrame(
                step_index=1,
                title="No Problems Found",
                description="Checked claims against your source document: all verified calmly.",
                left_nodes={
                    "research": "clean",
                    "analysis": "clean",
                    "verification": "clean",
                    "report": "clean",
                },
                right_nodes={
                    "research": "healed",
                    "analysis": "healed",
                    "verification": "healed",
                    "report": "healed",
                },
            ),
        ]

    return SplitScreenDemoResponse(
        mode=req.mode.value,
        topology=req.topology.value,
        source_text=req.source_text,
        agent_draft=req.agent_draft,
        healed_output=healed_output,
        left_broke=mismatch,
        left_affected_agents=["analysis", "verification", "report"] if mismatch else [],
        left_latency_ms=left_ms,
        right_detected=mismatch,
        right_healed=grounded_fix,
        right_preserved_agents=["research"] if mismatch else ["research", "analysis", "report"],
        right_rerun_agents=["analysis", "verification", "report"] if mismatch else [],
        right_latency_ms=right_ms,
        frames=frames,
    )


@router.post(
    "/demo/split-screen-preview",
    response_model=SplitScreenDemoResponse,
    summary="Stateless MOCK-only split-screen live demo (no DB or tenant data accessed)",
)
def split_screen_preview(
    request: Request,
    body: SplitScreenDemoRequest,
) -> SplitScreenDemoResponse:
    """Allow judges to run the MOCK side-by-side demo offline without touching tenant data."""
    if body.mode != RuntimeMode.MOCK:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Unauthenticated preview supports MOCK mode only. Sign in for LIVE runs.",
        )
    settings: Settings = request.app.state.settings
    gateway: LiteLLMGateway = request.app.state.llm_gateway
    tier1: Tier1Verifier = request.app.state.tier1_verifier
    tier2: Tier2Verifier = request.app.state.tier2_verifier
    return _run_split_screen(settings=settings, gateway=gateway, tier1=tier1, tier2=tier2, req=body)


def _ensure_lab_demo_workflow(db: Session, org_id: str, user_id: str) -> Workflow:
    wf_name = "Lab Live Demo"
    existing = (
        db.query(Workflow).filter(Workflow.org_id == org_id, Workflow.name == wf_name).first()
    )
    if existing is not None:
        return existing
    wf = Workflow(
        id=str(uuid4()),
        org_id=org_id,
        name=wf_name,
        description="Authenticated side-by-side Live Demo verification runs.",
        topology="linear",
        definition={"pipeline": "lab_live_demo", "forced_faults": False},
        created_by=user_id,
    )
    db.add(wf)
    return wf


def _persist_lab_demo_run(
    *,
    db: Session,
    org_id: str,
    user_id: str,
    actor_role: str,
    req: SplitScreenDemoRequest,
    resp: SplitScreenDemoResponse,
) -> None:
    """Persist an authenticated Live Demo run as a lab-only WorkflowExecution."""
    now = datetime.now(UTC)
    wf = _ensure_lab_demo_workflow(db, org_id, user_id)
    exec_id = str(uuid4())
    prompt_preview = f"Verify draft against source: {req.agent_draft[:180]}"
    execution = WorkflowExecution(
        id=exec_id,
        org_id=org_id,
        workflow_id=wf.id,
        initiated_by=user_id,
        status="completed",
        mode=req.mode.value,
        defense_mode="agentguard",
        topology=req.topology.value,
        seed=req.seed,
        local_only_mode=(req.mode == RuntimeMode.MOCK),
        max_hops=4,
        max_retries=0,
        token_budget=2000,
        time_limit_seconds=30,
        tokens_used=0,
        started_at=now,
        completed_at=now,
        run_metadata={
            "run_kind": "lab_demo",
            "task_prompt": prompt_preview,
            "right_detected": resp.right_detected,
            "right_healed": resp.right_healed,
        },
    )
    db.add(execution)
    db.flush()

    ev_sha = hashlib.sha256(req.source_text.encode("utf-8")).hexdigest()
    db.add(
        EvidenceRecord(
            id=str(uuid4()),
            org_id=org_id,
            workflow_execution_id=exec_id,
            source_type="user_input",
            source_id="src-1",
            uri=None,
            snippet=req.source_text[:8000],
            raw_payload_sha256=ev_sha,
            meta={"label": "Live Demo Source", "run_kind": "lab_demo"},
        )
    )

    last_frame = resp.frames[-1] if resp.frames else None
    step_outputs = [
        ("research", 0, req.source_text[:2000], 0.0),
        ("analysis", 1, req.agent_draft[:2000], resp.left_latency_ms),
        (
            "verification",
            2,
            (
                "Mismatch detected and re-grounded from source."
                if resp.right_healed
                else "Mismatch detected; draft softened honestly (no matching snippet)."
                if resp.right_detected
                else "Draft matched source evidence cleanly."
            ),
            resp.right_latency_ms,
        ),
        ("report", 3, resp.healed_output[:2000], 0.0),
    ]
    for role, hop, text, lat_ms in step_outputs:
        node_state = last_frame.right_nodes.get(role, "completed") if last_frame else "completed"
        db.add(
            AgentExecution(
                id=str(uuid4()),
                org_id=org_id,
                workflow_execution_id=exec_id,
                agent_role=role,
                hop_index=hop,
                attempt_number=1,
                status=node_state,
                idempotency_key=f"{exec_id}:{role}:{hop}:1",
                input_summary={"source": "lab_live_demo"},
                output_summary={"text": text, "preview": text[:240]},
                tokens_used=0,
                latency_ms=round(lat_ms, 3),
                is_cached=False,
            )
        )

    append_audit_log(
        db,
        org_id=org_id,
        actor_id=user_id,
        actor_role=actor_role,
        event_type=AuditEventType.WORKFLOW_RUN_COMPLETED,
        resource_type="workflow_execution",
        resource_id=exec_id,
        payload={
            "run_kind": "lab_demo",
            "mode": req.mode.value,
            "right_detected": resp.right_detected,
            "right_healed": resp.right_healed,
        },
        commit=True,
    )


@router.post(
    "/orgs/{org_id}/demo/split-screen",
    response_model=SplitScreenDemoResponse,
    summary="Authenticated split-screen live demo (MOCK or LIVE)",
)
def split_screen_org(
    request: Request,
    body: SplitScreenDemoRequest,
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> SplitScreenDemoResponse:
    """Run and persist the side-by-side Live Demo for an authenticated lab member."""
    settings: Settings = request.app.state.settings
    gateway: LiteLLMGateway = request.app.state.llm_gateway
    tier1: Tier1Verifier = request.app.state.tier1_verifier
    tier2: Tier2Verifier = request.app.state.tier2_verifier
    resp = _run_split_screen(settings=settings, gateway=gateway, tier1=tier1, tier2=tier2, req=body)
    _persist_lab_demo_run(
        db=db,
        org_id=principal.org_id,
        user_id=principal.user.user_id,
        actor_role=principal.role.value,
        req=body,
        resp=resp,
    )
    return resp


def _compute_agent_health_rows(db: Session, org_id: str) -> list[dict[str, Any]]:
    """Compute honest per-agent Beta-Laplace trust and claim breakdowns from real DB rows."""
    claims = db.execute(select(Claim).where(Claim.org_id == org_id)).scalars().all()
    existing_agents = {
        a.name: a
        for a in db.execute(select(Agent).where(Agent.org_id == org_id).order_by(Agent.name.asc()))
        .scalars()
        .all()
    }
    inj_claim_ids = {
        v.claim_id
        for v in db.execute(
            select(VerificationResultRecord).where(VerificationResultRecord.org_id == org_id)
        )
        .scalars()
        .all()
        if any(str(code).startswith("injection:") for code in (v.reason_codes or []))
    }

    buckets: dict[str, dict[str, int]] = {}
    for cl in claims:
        b = buckets.setdefault(
            cl.origin_agent,
            {"verified": 0, "rejected": 0, "uncertain": 0, "injection": 0},
        )
        if cl.id in inj_claim_ids:
            b["injection"] += 1
        if cl.verification_status == "verified":
            b["verified"] += 1
        elif cl.verification_status == "rejected":
            b["rejected"] += 1
        else:
            b["uncertain"] += 1

    all_names = sorted(set(existing_agents.keys()) | set(buckets.keys()))
    rows: list[dict[str, Any]] = []
    for name in all_names:
        b = buckets.get(name, {"verified": 0, "rejected": 0, "uncertain": 0, "injection": 0})
        total = b["verified"] + b["rejected"] + b["uncertain"]
        score, quarantined, reason = compute_node_trust_score(
            verified_count=b["verified"],
            rejected_count=b["rejected"],
            uncertain_count=b["uncertain"],
            injection_count=b["injection"],
        )
        ver_rate = round(b["verified"] / total, 4) if total > 0 else None
        rows.append(
            {
                "name": name,
                "trust_score": score,
                "quarantined": quarantined,
                "quarantine_reason": reason,
                "verified_count": b["verified"],
                "needs_review_count": b["uncertain"],
                "rejected_count": b["rejected"],
                "total_claims": total,
                "verification_rate": ver_rate,
            }
        )
    return rows


@router.get(
    "/orgs/{org_id}/overview",
    summary="Real DB totals, recent security events, and agent health for Overview page",
)
def get_org_overview(
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST, OrgRole.VIEWER)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Return real stored counts, recent security audit events, and live agent trust health."""
    org_id = principal.org_id
    workflows = db.scalar(select(func.count(Workflow.id)).where(Workflow.org_id == org_id)) or 0
    executions = (
        db.scalar(
            select(func.count(WorkflowExecution.id)).where(WorkflowExecution.org_id == org_id)
        )
        or 0
    )
    claims = db.scalar(select(func.count(Claim.id)).where(Claim.org_id == org_id)) or 0
    recoveries = (
        db.scalar(
            select(func.count(RecoveryOperation.id)).where(RecoveryOperation.org_id == org_id)
        )
        or 0
    )
    flagged_verifs = (
        db.scalar(
            select(func.count(Claim.id)).where(
                Claim.org_id == org_id,
                Claim.verification_status != "verified",
            )
        )
        or 0
    )

    agent_rows = _compute_agent_health_rows(db, org_id)
    events = (
        db.execute(
            select(AuditLog)
            .where(AuditLog.org_id == org_id)
            .order_by(AuditLog.sequence_number.desc())
            .limit(8)
        )
        .scalars()
        .all()
    )

    return {
        "totals": {
            "workflows": int(workflows),
            "executions": int(executions),
            "claims": int(claims),
            "recoveries": int(recoveries),
            "flagged_verifications": int(flagged_verifs),
        },
        "agents": agent_rows,
        "recent_events": [
            {
                "sequence_number": ev.sequence_number,
                "event_type": ev.event_type,
                "actor_role": ev.actor_role,
                "resource_type": ev.resource_type,
                "created_at": ev.created_at.isoformat(),
            }
            for ev in events
        ],
    }


@router.post(
    "/orgs/{org_id}/agents/recalculate-health",
    summary="Recompute and persist agent trust scores honestly from current DB claims",
)
def recalculate_agent_health(
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> list[dict[str, Any]]:
    """Sync agents.trust_score and quarantine flags from real persisted claims."""
    org_id = principal.org_id
    rows = _compute_agent_health_rows(db, org_id)
    existing = {
        a.name: a for a in db.execute(select(Agent).where(Agent.org_id == org_id)).scalars().all()
    }
    for row in rows:
        agent = existing.get(row["name"])
        if agent is None:
            agent = Agent(
                id=str(uuid4()),
                org_id=org_id,
                name=row["name"],
                role=row["name"],
                trust_score=row["trust_score"],
                quarantined=row["quarantined"],
                quarantine_reason=row["quarantine_reason"],
            )
            db.add(agent)
        else:
            agent.trust_score = row["trust_score"]
            agent.quarantined = row["quarantined"]
            agent.quarantine_reason = row["quarantine_reason"]
    append_audit_log(
        db,
        org_id=org_id,
        actor_id=principal.user.user_id,
        actor_role=principal.role.value,
        event_type=AuditEventType.CONFIG_CHANGED,
        resource_type="agent_health",
        resource_id=org_id,
        payload={"action": "agent_health_recalculated", "agents_updated": len(rows)},
        commit=True,
    )
    return rows


@router.get(
    "/orgs/{org_id}/settings",
    response_model=SafeSettingsResponse,
    summary="Read non-secret runtime settings and safety flags",
)
def get_safe_settings(
    request: Request,
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST, OrgRole.VIEWER)),
    ],
) -> SafeSettingsResponse:
    """Return active non-secret config; never exposes API keys, JWT secrets, or DB DSNs."""
    del principal
    s: Settings = request.app.state.settings
    return SafeSettingsResponse(
        app_name=s.app_name,
        app_version=s.app_version,
        environment=s.app_env.value,
        mode=s.app_mode.value,
        local_only_mode=s.local_only_mode,
        kill_switch_active=s.global_kill_switch,
        llm_default_provider=s.llm_default_provider,
        llm_default_model=s.llm_default_model,
        llm_verifier_provider=s.llm_verifier_provider,
        llm_verifier_model=s.llm_verifier_model,
        allow_same_provider_verifier=s.allow_same_provider_verifier,
        llm_key_configured=s.llm_key_configured,
        database_configured=s.database_configured,
        auth_configured=s.auth_configured,
        default_max_hops=s.default_max_hops,
        default_max_retries=s.default_max_retries,
        default_max_token_budget=s.default_max_token_budget,
        default_max_time_seconds=s.default_max_time_seconds,
        rate_limit_default=s.rate_limit_default,
        secrets_exposed=False,
    )
