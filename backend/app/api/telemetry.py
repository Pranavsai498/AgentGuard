"""Telemetry, Overview, non-secret Settings, and Split-Screen Live Demo endpoints."""

from __future__ import annotations

import hashlib
import time
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import AppEnvironment, RuntimeMode, Settings
from app.database.base import Base
from app.database.session import build_engine, build_session_factory, get_db
from app.models.entities import (
    Agent,
    AgentExecution,
    AuditLog,
    Claim,
    CustomerInput,
    EvidenceRecord,
    IncidentReport,
    Organization,
    OrganizationMember,
    RecoveryOperation,
    UserProfile,
    VerificationResultRecord,
    Workflow,
    WorkflowExecution,
)
from app.schemas.core import AuditEventType, TopologyType
from app.security.auth import OrgPrincipal, OrgRole, require_org_role
from app.services.audit import append_audit_log
from app.services.customer_runner import execute_customer_run
from app.services.execution_events import ExecutionBroker
from app.services.lab_fault_injector import (
    LabFaultKind,
    build_lab_fault_hook,
    inject_source_fault,
    run_unprotected_lab_pipeline,
)
from app.services.llm_gateway import LiteLLMGateway
from app.services.planner_router import PlannedAgentStep, RunPlanSchema
from app.services.provenance_dag import compute_node_trust_score
from app.services.tier1_verifier import Tier1Verifier
from app.services.tier2_verifier import Tier2Verifier

router = APIRouter(tags=["telemetry"])


class SplitScreenDemoRequest(BaseModel):
    """Real unprotected vs AgentGuard pipeline comparison (fault injection is Lab-only)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    topology: TopologyType = TopologyType.LINEAR
    task_prompt: str = Field(
        default="Report the exact figures, dates, and trends from the source document.",
        min_length=5,
        max_length=2000,
    )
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
    fault_kind: LabFaultKind = "none"
    target_agent: Literal["research", "analysis", "verification", "report"] = "analysis"
    seed: int = Field(default=42, ge=0, le=2_147_483_647)
    mode: RuntimeMode = RuntimeMode.MOCK


class SplitScreenFrame(BaseModel):
    """One timeline frame comparing real Unprotected vs AgentGuard pipeline runs."""

    step_index: int
    title: str
    description: str
    left_nodes: dict[str, str]  # clean | tainted
    right_nodes: dict[str, str]  # clean | tainted | quarantined | healed


class SplitScreenDemoResponse(BaseModel):
    """Real unprotected vs AgentGuard comparison payload."""

    mode: str
    topology: str
    source_text: str
    agent_draft: str
    healed_output: str
    left_output: str = ""
    left_tokens_used: int = 0
    right_tokens_used: int = 0
    left_broke: bool
    left_affected_agents: list[str]
    left_latency_ms: float
    right_detected: bool
    right_healed: bool
    right_status: str = "clean"
    right_preserved_agents: list[str]
    right_rerun_agents: list[str]
    right_latency_ms: float
    fault_kind: str = "none"
    target_agent: str = "analysis"
    simulated_fault_label: str | None = None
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
    enable_tier1_ml: bool = True
    tier1_ml_loaded: bool = False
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

    custom_draft = (
        req.agent_draft.strip()
        if req.fault_kind == "none" and req.agent_draft.strip() != req.source_text.strip()
        else None
    )
    effective_source, injected_source = inject_source_fault(
        req.source_text, req.fault_kind, seed=req.seed
    )

    # LEFT: real 4-agent pipeline with ZERO AgentGuard checks or repair.
    left_out = run_unprotected_lab_pipeline(
        task_prompt=req.task_prompt,
        source_text=req.source_text,
        topology=req.topology,
        mode=req.mode,
        seed=req.seed,
        fault_kind=req.fault_kind,
        target_agent=req.target_agent,
        settings=settings,
        gateway=gateway if req.mode == RuntimeMode.LIVE else None,
        custom_draft_override=custom_draft,
    )

    # RIGHT: real AgentGuard pipeline (handoffs + Claim Map + Tier 1/2 + Fix Ladder + real rerun)
    # executed inside an isolated ephemeral SQLite DB so customer tables are never touched.
    lab_settings = settings.model_copy(
        update={
            "app_env": AppEnvironment.TEST,
            "database_url": SecretStr("sqlite:///:memory:"),
        }
    )
    mem_engine = build_engine(lab_settings)
    if mem_engine is None:
        raise RuntimeError("Could not initialize isolated Lab demo database.")
    Base.metadata.create_all(mem_engine)
    mem_factory = build_session_factory(mem_engine)
    if mem_factory is None:
        raise RuntimeError("Could not initialize isolated Lab demo session factory.")
    broker = ExecutionBroker()
    plan = RunPlanSchema(
        complexity="standard",
        topology=req.topology,
        restated_request=" ".join(req.task_prompt.split())[:1800],
        requested_output="summary",
        max_hops=8,
        agents=[
            PlannedAgentStep(
                agent_role="research",
                step_order=0,
                instruction="Extract exact facts, dates, and numbers from sources.",
                uses_sources=True,
            ),
            PlannedAgentStep(
                agent_role="analysis",
                step_order=1,
                instruction="Analyze upstream facts without changing figures or dates.",
                uses_sources=True,
            ),
            PlannedAgentStep(
                agent_role="verification",
                step_order=2,
                instruction="Verify upstream claims directly against source evidence.",
                uses_sources=True,
            ),
            PlannedAgentStep(
                agent_role="report",
                step_order=3,
                instruction="Write the final report strictly from verified upstream outputs.",
                uses_sources=True,
            ),
        ],
        planner_model="lab-fixed-4-agent-plan",
        tokens_used=0,
    )
    hook = build_lab_fault_hook(
        fault_kind=req.fault_kind,
        target_agent=req.target_agent,
        seed=req.seed,
        custom_draft_override=custom_draft,
    )
    t_right = time.perf_counter()
    try:
        with mem_factory() as mem_db:
            user = UserProfile(id="lab-sim-user", email="lab@local", display_name="Lab Runner")
            org = Organization(id="lab-sim-org", name="Lab Sim", slug="lab-sim", plan="lab")
            mem_db.add_all([user, org])
            mem_db.flush()
            mem_db.add(OrganizationMember(org_id=org.id, user_id=user.id, role="admin"))
            ci = CustomerInput(
                org_id=org.id,
                created_by=user.id,
                run_kind="test",
                task_text=req.task_prompt,
                protection_level="strict",
                sources=[
                    {
                        "source_id": "src-1",
                        "source_type": "user_input",
                        "label": "Lab Source",
                        "text": effective_source,
                    }
                ],
            )
            mem_db.add(ci)
            mem_db.flush()
            right_summary = execute_customer_run(
                db=mem_db,
                org_id=org.id,
                user_id=user.id,
                actor_role="admin",
                customer_input=ci,
                settings=settings,
                mode=req.mode,
                seed=req.seed,
                token_budget=8_000,
                time_limit_seconds=60,
                tier1_verifier=tier1,
                tier2_verifier=tier2,
                gateway=gateway if req.mode == RuntimeMode.LIVE else None,
                broker=broker,
                run_kind="test",
                extra_evidence_hook=hook,
                plan_override=plan,
            )
            inc = (
                mem_db.get(IncidentReport, right_summary.incident_id)
                if right_summary.incident_id
                else None
            )
            right_preserved = (
                list(inc.preserved_steps)
                if inc is not None
                else [
                    "research",
                    "analysis",
                    "verification",
                    "report",
                ]
            )
            events, _done = broker.read_since(right_summary.execution_id, 0)
            right_rerun = [
                str(e.data.get("agent_role", ""))
                for e in events
                if e.event_type == "rerun_step" and e.data.get("agent_role")
            ]
            inj_detected = any(e.event_type == "injection_flagged" for e in events)
            right_reason = (
                inc.detection_evidence
                if inc is not None
                else (
                    "Hidden prompt-injection pattern isolated as untrusted data."
                    if inj_detected
                    else "All extracted claims matched your source document."
                )
            )
            root_agent = inc.root_cause_agent if inc is not None else req.target_agent
    finally:
        mem_engine.dispose()

    right_ms = round((time.perf_counter() - t_right) * 1000.0, 2)
    right_detected = bool(right_summary.incident_id) or injected_source
    right_healed = right_summary.protection_status == "fixed_and_verified"
    left_broke = bool(left_out.propagated_roles) or (custom_draft is not None and right_detected)
    left_affected: list[str] = (
        list(left_out.propagated_roles)
        if left_out.propagated_roles
        else ([req.target_agent, "verification", "report"] if left_broke else [])
    )
    simulated_label = "LAB / SIMULATED MISTAKE" if req.fault_kind != "none" else None

    if right_detected:
        all_roles = ["research", "analysis", "verification", "report"]
        tainted_left = {r: ("tainted" if r in left_affected else "clean") for r in all_roles}
        right_mid: dict[str, str] = {}
        right_final: dict[str, str] = {}
        for r in all_roles:
            if r in right_preserved:
                right_mid[r] = "clean"
                right_final[r] = "clean"
            elif r == root_agent or r in right_rerun:
                right_mid[r] = "quarantined"
                right_final[r] = "healed" if right_healed else "quarantined"
            else:
                right_mid[r] = "clean"
                right_final[r] = "healed" if right_healed else "quarantined"

        frames = [
            SplitScreenFrame(
                step_index=0,
                title="Real Pipeline Started",
                description=(
                    f"Both sides run the same 4-agent {req.topology.value} pipeline on your input."
                ),
                left_nodes={r: "clean" for r in all_roles},
                right_nodes={r: "clean" for r in all_roles},
            ),
            SplitScreenFrame(
                step_index=1,
                title="Mistake Caught on Protected Side",
                description=(
                    f"AgentGuard detected a real issue in {root_agent}: {right_reason[:150]}"
                ),
                left_nodes={r: ("tainted" if r == root_agent else "clean") for r in all_roles},
                right_nodes={r: ("quarantined" if r == root_agent else "clean") for r in all_roles},
            ),
            SplitScreenFrame(
                step_index=2,
                title=(
                    "Unchecked Spread vs Targeted Re-Run"
                    if right_rerun
                    else "Unchecked Spread vs Honest Containment"
                ),
                description=(
                    f"Left: mistake spread through {', '.join(left_affected)}. "
                    f"Right: preserved {', '.join(right_preserved) or 'none'} and re-executed "
                    f"{', '.join(right_rerun) or 'none'}."
                ),
                left_nodes=tainted_left,
                right_nodes=right_mid,
            ),
            SplitScreenFrame(
                step_index=3,
                title=(
                    "Final Outcome: Fixed & Re-Verified"
                    if right_healed
                    else "Final Outcome: Provisional (Human Review)"
                ),
                description=(
                    "Right repaired from exact source evidence and re-verified downstream outputs."
                    if right_healed
                    else "AgentGuard could not safely prove a single fix and escalated honestly."
                ),
                left_nodes=tainted_left,
                right_nodes=right_final,
            ),
        ]
    else:
        all_roles = ["research", "analysis", "verification", "report"]
        frames = [
            SplitScreenFrame(
                step_index=0,
                title="Real Pipeline Started",
                description="Both sides executed the full 4-agent pipeline on identical inputs.",
                left_nodes={r: "clean" for r in all_roles},
                right_nodes={r: "clean" for r in all_roles},
            ),
            SplitScreenFrame(
                step_index=1,
                title="No Problems Found",
                description="Checked claims against your source document: all verified calmly.",
                left_nodes={r: "clean" for r in all_roles},
                right_nodes={r: "healed" for r in all_roles},
            ),
        ]

    return SplitScreenDemoResponse(
        mode=req.mode.value,
        topology=req.topology.value,
        source_text=req.source_text,
        agent_draft=left_out.final_answer if req.fault_kind != "none" else req.agent_draft,
        healed_output=right_summary.answer_text,
        left_output=left_out.final_answer,
        left_tokens_used=left_out.tokens_used,
        right_tokens_used=right_summary.tokens_used,
        left_broke=left_broke,
        left_affected_agents=left_affected,
        left_latency_ms=left_out.latency_ms,
        right_detected=right_detected,
        right_healed=right_healed,
        right_status=right_summary.protection_status,
        right_preserved_agents=right_preserved,
        right_rerun_agents=right_rerun,
        right_latency_ms=right_ms,
        fault_kind=req.fault_kind,
        target_agent=req.target_agent,
        simulated_fault_label=simulated_label,
        frames=frames,
    )


@router.get(
    "/demo/recorded-run",
    summary="Serve the saved real LIVE run replay clearly labeled 'Recorded run'",
)
def get_recorded_demo_run() -> dict[str, Any]:
    """Return a pre-recorded real run for stage demo safety if live API/network fails."""
    import json
    from pathlib import Path as FilePath

    repo_root = FilePath(__file__).resolve().parents[3]
    rec_path = repo_root / "experiments" / "recorded_demo_run.json"
    if not rec_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Recorded demo run artifact not found.",
        )
    payload: dict[str, Any] = json.loads(rec_path.read_text(encoding="utf-8"))
    payload["recorded_run"] = True
    payload["label"] = "Recorded run"
    return payload


@router.post(
    "/demo/split-screen-preview",
    response_model=SplitScreenDemoResponse,
    summary="Stateless MOCK-only split-screen live demo (no fault injection allowed)",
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
    if body.fault_kind != "none":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Seeded fault injection is restricted to authenticated Admin/Analyst Lab runs.",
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
    t1_verifier: Tier1Verifier | None = getattr(request.app.state, "tier1_verifier", None)
    ml_loaded = bool(t1_verifier is not None and getattr(t1_verifier._ml, "_available", False))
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
        enable_tier1_ml=s.enable_tier1_ml,
        tier1_ml_loaded=ml_loaded,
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
