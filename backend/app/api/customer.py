"""Customer-mode API endpoints (strictly tenant-isolated, zero forced faults by default)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Path,
    Query,
    Request,
    UploadFile,
    status,
)
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import RuntimeMode, Settings
from app.database.session import get_db
from app.models.entities import (
    AgentExecution,
    ChatMessage,
    ChatSession,
    Claim,
    ClaimDependency,
    CustomerInput,
    EvidenceRecord,
    IncidentReport,
    InjectedFault,
    RecoveryOperation,
    RunPlan,
    TelemetryMetric,
    VerificationResultRecord,
    WorkflowExecution,
)
from app.schemas.core import AuditEventType, NormalizedStr
from app.security.auth import OrgPrincipal, OrgRole, require_org_role
from app.security.file_ingestion import FileValidationError, validate_and_ingest_file
from app.security.injection_scanner import scan_untrusted_text
from app.security.ssrf_guard import SsrfBlockedError, UrlFetchError, fetch_url_safely
from app.services.audit import append_audit_log
from app.services.customer_runner import execute_customer_run
from app.services.customer_telemetry import compute_customer_telemetry
from app.services.execution_events import ExecutionBroker
from app.services.llm_gateway import LiteLLMGateway, LLMGatewayError
from app.services.quotas import (
    UNLIMITED_RUNS_THRESHOLD,
    QuotaExceededError,
    consume_run_quota,
    consume_url_fetch_quota,
    get_or_create_quota,
)
from app.services.tier1_verifier import Tier1Verifier
from app.services.tier2_verifier import Tier2Verifier

router = APIRouter(prefix="/orgs/{org_id}/customer", tags=["customer"])

_CUSTOMER_ROLES = (OrgRole.CUSTOMER, OrgRole.ADMIN, OrgRole.ANALYST)


class PastedSourceInput(BaseModel):
    """Customer-supplied pasted text source treated as untrusted data."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    label: NormalizedStr = Field(default="Pasted source", min_length=1, max_length=128)
    text: NormalizedStr = Field(min_length=1, max_length=24_000)


class UrlFetchRequest(BaseModel):
    """Request to safely fetch a public http(s) URL as a customer source."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    url: str = Field(min_length=8, max_length=2048)


class UrlFetchResponse(BaseModel):
    """Sanitized remote URL source payload."""

    final_url: str
    content_type: str
    byte_length: int
    raw_sha256: str
    extracted_text: str
    injection_flagged: bool
    injection_styles: list[str]
    injection_reasons: list[str]


class UploadedFileResponse(BaseModel):
    """Metadata and safe extraction result for an uploaded customer document."""

    file_id: str
    safe_filename: str
    detected_type: str
    byte_length: int
    page_count: int | None
    raw_sha256: str
    extracted_text: str
    injection_flagged: bool
    injection_styles: list[str]
    injection_reasons: list[str]
    storage_backend: str
    storage_path: str | None


class CustomerRunCreateRequest(BaseModel):
    """Request payload to start a protected customer run."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    task_text: NormalizedStr = Field(min_length=5, max_length=16_000)
    protection_level: Literal["standard", "strict"] = "standard"
    sources: list[PastedSourceInput] = Field(default_factory=list, max_length=50)
    fetched_sources: list[UrlFetchResponse] = Field(default_factory=list, max_length=50)
    uploaded_files: list[UploadedFileResponse] = Field(default_factory=list, max_length=50)
    mode: RuntimeMode | None = None
    seed: int = Field(default=42, ge=0, le=2_147_483_647)


class QuotaResponse(BaseModel):
    """Organization quota limits and remaining daily usage."""

    runs_per_day: int
    runs_unlimited: bool = False
    runs_used_today: int
    runs_remaining_today: int
    tokens_per_run: int
    max_file_bytes: int
    max_url_fetches_per_day: int
    url_fetches_used_today: int
    rate_limit_per_minute: int
    tokens_used_total: int
    usage_date: str


class CustomerRunListItem(BaseModel):
    """Compact summary row for the customer's Past Runs history list."""

    execution_id: str
    customer_input_id: str
    task_preview: str
    run_kind: str
    status: str
    protection_status: str
    protection_level: str
    complexity: str
    topology: str
    mode: str
    claims_total: int
    claims_verified: int
    claims_flagged: int
    calm_message: str | None
    tokens_used: int
    created_at: datetime
    incident_id: str | None = None


class CustomerClaimReviewRequest(BaseModel):
    """Decision submitted by a customer/admin directly from a run's output page."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["verified", "rejected"]
    rationale: NormalizedStr | None = Field(default=None, max_length=1000)


class CustomerClaimReviewResponse(BaseModel):
    """Updated claim and run verification summary after a human review decision."""

    verification_id: str
    claim_id: str
    decision: str
    reviewed_by: str
    claims_total: int
    claims_verified: int
    claims_flagged: int
    protection_status: str
    calm_message: str | None


class CustomerRunDetailResponse(BaseModel):
    """Complete read model for a single customer run."""

    execution_id: str
    customer_input_id: str
    task_text: str
    run_kind: str
    status: str
    protection_status: str
    protection_level: str
    mode: str
    complexity: str
    topology: str
    calm_message: str | None
    answer_text: str
    claims_total: int
    claims_verified: int
    claims_flagged: int
    tokens_used: int
    latency_ms: float
    injection_findings: list[dict[str, Any]]
    plan: dict[str, Any] | None
    steps: list[dict[str, Any]]
    sources: list[dict[str, Any]]
    claims: list[dict[str, Any]]
    verifications: list[dict[str, Any]]
    incident: dict[str, Any] | None = None
    created_at: datetime


@router.get(
    "/usage", response_model=QuotaResponse, summary="Get customer quota and remaining usage"
)
def get_customer_usage(
    principal: Annotated[OrgPrincipal, Depends(require_org_role(*_CUSTOMER_ROLES))],
    db: Annotated[Session, Depends(get_db)],
) -> QuotaResponse:
    """Return server-enforced daily and per-run limits for the caller's organization."""
    q = get_or_create_quota(db, principal.org_id)
    db.commit()
    return QuotaResponse(
        runs_per_day=q.runs_per_day,
        runs_unlimited=q.runs_per_day >= UNLIMITED_RUNS_THRESHOLD,
        runs_used_today=q.runs_used_today,
        runs_remaining_today=max(0, q.runs_per_day - q.runs_used_today),
        tokens_per_run=q.tokens_per_run,
        max_file_bytes=q.max_file_bytes,
        max_url_fetches_per_day=q.max_url_fetches_per_day,
        url_fetches_used_today=q.url_fetches_used_today,
        rate_limit_per_minute=q.rate_limit_per_minute,
        tokens_used_total=q.tokens_used_total,
        usage_date=q.usage_date,
    )


@router.post(
    "/sources/upload",
    response_model=UploadedFileResponse,
    summary="Upload and safely extract a txt, csv, pdf, or docx file",
)
async def upload_customer_file(
    request: Request,
    principal: Annotated[OrgPrincipal, Depends(require_org_role(*_CUSTOMER_ROLES))],
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File()],
) -> UploadedFileResponse:
    """Validate file content/magic bytes, extract text safely, and scan for prompt injection."""
    quota = get_or_create_quota(db, principal.org_id)
    raw = await file.read(quota.max_file_bytes + 1)
    settings: Settings = request.app.state.settings
    try:
        result = validate_and_ingest_file(
            filename=file.filename or "upload.txt",
            raw_bytes=raw,
            org_id=principal.org_id,
            max_file_bytes=quota.max_file_bytes,
            settings=settings,
        )
    except FileValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    if result.injection_flagged:
        append_audit_log(
            db,
            org_id=principal.org_id,
            actor_id=principal.user.user_id,
            actor_role=principal.role.value,
            event_type=AuditEventType.SECURITY_EVENT,
            resource_type="customer_file_upload",
            resource_id=result.file_id,
            payload={
                "reason": "file_prompt_injection_detected",
                "file_type": result.detected_type,
                "styles": ",".join(result.injection_styles)[:200],
            },
            commit=True,
        )
    else:
        db.commit()

    return UploadedFileResponse(
        file_id=result.file_id,
        safe_filename=result.safe_filename,
        detected_type=result.detected_type,
        byte_length=result.byte_length,
        page_count=result.page_count,
        raw_sha256=result.raw_sha256,
        extracted_text=result.extracted_text,
        injection_flagged=result.injection_flagged,
        injection_styles=result.injection_styles,
        injection_reasons=result.injection_reasons,
        storage_backend=result.storage_backend,
        storage_path=result.storage_path,
    )


@router.post(
    "/sources/fetch-url",
    response_model=UrlFetchResponse,
    summary="Safely fetch a public http(s) URL as untrusted text evidence",
)
def fetch_customer_url_source(
    body: UrlFetchRequest,
    principal: Annotated[OrgPrincipal, Depends(require_org_role(*_CUSTOMER_ROLES))],
    db: Annotated[Session, Depends(get_db)],
) -> UrlFetchResponse:
    """Block SSRF targets (localhost, RFC1918, metadata IPs) and scan fetched content."""
    try:
        consume_url_fetch_quota(db, principal.org_id)
    except QuotaExceededError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc

    try:
        fetched = fetch_url_safely(body.url)
    except SsrfBlockedError as exc:
        append_audit_log(
            db,
            org_id=principal.org_id,
            actor_id=principal.user.user_id,
            actor_role=principal.role.value,
            event_type=AuditEventType.SECURITY_EVENT,
            resource_type="customer_url_fetch",
            resource_id="ssrf_blocked",
            payload={"reason": "ssrf_target_blocked", "detail": str(exc)[:200]},
            commit=True,
        )
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except UrlFetchError as exc:
        db.commit()
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    if fetched.injection_flagged:
        append_audit_log(
            db,
            org_id=principal.org_id,
            actor_id=principal.user.user_id,
            actor_role=principal.role.value,
            event_type=AuditEventType.SECURITY_EVENT,
            resource_type="customer_url_fetch",
            resource_id=fetched.raw_sha256[:16],
            payload={
                "reason": "url_prompt_injection_detected",
                "styles": ",".join(fetched.injection_styles)[:200],
            },
            commit=True,
        )
    else:
        db.commit()

    return UrlFetchResponse(
        final_url=fetched.final_url,
        content_type=fetched.content_type,
        byte_length=fetched.byte_length,
        raw_sha256=fetched.raw_sha256,
        extracted_text=fetched.extracted_text,
        injection_flagged=fetched.injection_flagged,
        injection_styles=fetched.injection_styles,
        injection_reasons=fetched.injection_reasons,
    )


@router.post(
    "/runs",
    response_model=CustomerRunDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create and execute a protected customer run (zero forced faults by default)",
)
def start_customer_run(
    body: CustomerRunCreateRequest,
    request: Request,
    principal: Annotated[OrgPrincipal, Depends(require_org_role(*_CUSTOMER_ROLES))],
    db: Annotated[Session, Depends(get_db)],
) -> CustomerRunDetailResponse:
    """Validate quotas, scan untrusted sources, plan dynamically, and run cleanly."""
    try:
        quota = consume_run_quota(db, principal.org_id)
    except QuotaExceededError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc

    settings: Settings = request.app.state.settings
    run_mode = body.mode or settings.app_mode
    if run_mode == RuntimeMode.LIVE and settings.local_only_mode:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="LIVE mode is blocked while LOCAL_ONLY_MODE=true.",
        )

    injection_findings: list[dict[str, Any]] = []
    task_scan = scan_untrusted_text(body.task_text)
    if task_scan.flagged:
        injection_findings.append(
            {
                "origin": "task",
                "styles": list(task_scan.reason_codes),
                "reasons": [f.description for f in task_scan.findings],
            }
        )

    serialized_sources: list[dict[str, Any]] = []
    for idx, src in enumerate(body.sources):
        scan = scan_untrusted_text(src.text)
        if scan.flagged:
            injection_findings.append(
                {
                    "origin": f"pasted:{src.label}",
                    "styles": list(scan.reason_codes),
                    "reasons": [f.description for f in scan.findings],
                }
            )
        serialized_sources.append(
            {
                "source_id": f"pasted-{idx + 1}",
                "source_type": "user_input",
                "label": src.label,
                "text": src.text,
                "uri": None,
            }
        )
    for idx, fsrc in enumerate(body.fetched_sources):
        if fsrc.injection_flagged:
            injection_findings.append(
                {
                    "origin": f"url:{fsrc.final_url}",
                    "styles": list(fsrc.injection_styles),
                    "reasons": list(fsrc.injection_reasons),
                }
            )
        serialized_sources.append(
            {
                "source_id": f"url-{idx + 1}",
                "source_type": "retrieved_document",
                "label": fsrc.final_url[:120],
                "text": fsrc.extracted_text,
                "uri": fsrc.final_url,
                "raw_sha256": fsrc.raw_sha256,
            }
        )

    serialized_files = [f.model_dump() for f in body.uploaded_files]
    for f in body.uploaded_files:
        if f.injection_flagged:
            injection_findings.append(
                {
                    "origin": f"file:{f.safe_filename}",
                    "styles": list(f.injection_styles),
                    "reasons": list(f.injection_reasons),
                }
            )

    run_kind = "customer"
    customer_input = CustomerInput(
        org_id=principal.org_id,
        created_by=principal.user.user_id,
        run_kind=run_kind,
        task_text=body.task_text,
        protection_level=body.protection_level,
        sources=serialized_sources,
        file_metadata=serialized_files,
        storage_paths=[f.storage_path for f in body.uploaded_files if f.storage_path],
        injection_findings=injection_findings,
        deleted_by_customer=False,
    )
    db.add(customer_input)
    db.flush()

    tier1: Tier1Verifier = request.app.state.tier1_verifier
    tier2: Tier2Verifier = request.app.state.tier2_verifier
    gateway: LiteLLMGateway = request.app.state.llm_gateway
    broker: ExecutionBroker = request.app.state.execution_broker
    try:
        summary = execute_customer_run(
            db=db,
            org_id=principal.org_id,
            user_id=principal.user.user_id,
            actor_role=principal.role.value,
            customer_input=customer_input,
            settings=settings,
            mode=run_mode,
            seed=body.seed,
            token_budget=max(quota.tokens_per_run, 10_000_000),
            time_limit_seconds=max(settings.default_max_time_seconds, 300),
            tier1_verifier=tier1,
            tier2_verifier=tier2,
            gateway=gateway,
            broker=broker,
            run_kind=run_kind,
        )
    except LLMGatewayError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"LLM execution failed: {exc}",
        ) from exc

    return _build_run_detail(db, principal.org_id, summary.execution_id)


@router.get("/runs", response_model=list[CustomerRunListItem], summary="List customer runs")
def list_customer_runs(
    principal: Annotated[OrgPrincipal, Depends(require_org_role(*_CUSTOMER_ROLES))],
    db: Annotated[Session, Depends(get_db)],
    include_test_runs: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> list[CustomerRunListItem]:
    """Return non-deleted runs owned by this organization (test runs excluded by default)."""
    stmt = (
        select(CustomerInput, WorkflowExecution)
        .join(WorkflowExecution, WorkflowExecution.id == CustomerInput.workflow_execution_id)
        .where(
            CustomerInput.org_id == principal.org_id,
            CustomerInput.deleted_by_customer.is_(False),
        )
        .order_by(CustomerInput.created_at.desc())
        .limit(limit)
    )
    if not include_test_runs:
        stmt = stmt.where(CustomerInput.run_kind == "customer")

    rows = db.execute(stmt).all()
    items: list[CustomerRunListItem] = []
    for ci, ex in rows:
        meta = dict(ex.run_metadata)
        items.append(
            CustomerRunListItem(
                execution_id=ex.id,
                customer_input_id=ci.id,
                task_preview=ci.task_text[:140],
                run_kind=ci.run_kind,
                status=ex.status,
                protection_status=str(meta.get("protection_status") or "clean"),
                protection_level=ci.protection_level,
                complexity=str(meta.get("complexity") or "standard"),
                topology=ex.topology,
                mode=ex.mode,
                claims_total=int(meta.get("claims_total") or 0),
                claims_verified=int(meta.get("claims_verified") or 0),
                claims_flagged=int(meta.get("claims_flagged") or 0),
                calm_message=meta.get("calm_message"),
                tokens_used=ex.tokens_used,
                created_at=ci.created_at,
                incident_id=(str(meta["incident_id"]) if meta.get("incident_id") else None),
            )
        )
    return items


@router.get(
    "/runs/{execution_id}",
    response_model=CustomerRunDetailResponse,
    summary="Get full customer run detail scoped to organization",
)
def get_customer_run_detail(
    execution_id: Annotated[str, Path(min_length=1, max_length=64)],
    principal: Annotated[OrgPrincipal, Depends(require_org_role(*_CUSTOMER_ROLES))],
    db: Annotated[Session, Depends(get_db)],
) -> CustomerRunDetailResponse:
    """Fetch a single customer run enforcing strict org isolation."""
    return _build_run_detail(db, principal.org_id, execution_id)


@router.delete(
    "/runs/{execution_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a customer run and all linked records (security audit log kept)",
)
def delete_customer_run(
    execution_id: Annotated[str, Path(min_length=1, max_length=64)],
    principal: Annotated[OrgPrincipal, Depends(require_org_role(*_CUSTOMER_ROLES))],
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Cascade-delete a run and all linked operational records; audit_logs stays append-only."""
    ci = db.execute(
        select(CustomerInput).where(
            CustomerInput.org_id == principal.org_id,
            CustomerInput.workflow_execution_id == execution_id,
        )
    ).scalar_one_or_none()
    if ci is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")

    ci_id = ci.id
    session_ids = (
        db.execute(
            select(ChatSession.id).where(
                ChatSession.org_id == principal.org_id,
                ChatSession.workflow_execution_id == execution_id,
            )
        )
        .scalars()
        .all()
    )
    if session_ids:
        db.execute(
            delete(ChatMessage).where(
                ChatMessage.org_id == principal.org_id,
                ChatMessage.session_id.in_(session_ids),
            )
        )
        db.execute(
            delete(ChatSession).where(
                ChatSession.org_id == principal.org_id,
                ChatSession.id.in_(session_ids),
            )
        )

    for model in (
        IncidentReport,
        RunPlan,
        RecoveryOperation,
        VerificationResultRecord,
        ClaimDependency,
        Claim,
        EvidenceRecord,
        AgentExecution,
        InjectedFault,
        TelemetryMetric,
    ):
        db.execute(
            delete(model).where(
                model.org_id == principal.org_id,
                model.workflow_execution_id == execution_id,
            )
        )
    db.execute(
        delete(CustomerInput).where(
            CustomerInput.org_id == principal.org_id,
            CustomerInput.id == ci_id,
        )
    )
    db.execute(
        delete(WorkflowExecution).where(
            WorkflowExecution.org_id == principal.org_id,
            WorkflowExecution.id == execution_id,
        )
    )
    append_audit_log(
        db,
        org_id=principal.org_id,
        actor_id=principal.user.user_id,
        actor_role=principal.role.value,
        event_type=AuditEventType.CONFIG_CHANGED,
        resource_type="customer_input",
        resource_id=ci_id,
        payload={"action": "customer_run_deleted", "execution_id": execution_id},
        commit=True,
    )


def _build_run_detail(db: Session, org_id: str, execution_id: str) -> CustomerRunDetailResponse:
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
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
    ci, ex = row[0], row[1]
    meta = dict(ex.run_metadata)

    plan_row = db.execute(
        select(RunPlan).where(
            RunPlan.org_id == org_id,
            RunPlan.workflow_execution_id == execution_id,
        )
    ).scalar_one_or_none()
    steps = (
        db.execute(
            select(AgentExecution)
            .where(
                AgentExecution.org_id == org_id,
                AgentExecution.workflow_execution_id == execution_id,
            )
            .order_by(AgentExecution.hop_index.asc(), AgentExecution.attempt_number.asc())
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
    verifs = (
        db.execute(
            select(VerificationResultRecord)
            .where(
                VerificationResultRecord.org_id == org_id,
                VerificationResultRecord.workflow_execution_id == execution_id,
            )
            .order_by(VerificationResultRecord.checked_at.asc())
        )
        .scalars()
        .all()
    )

    inc = db.execute(
        select(IncidentReport).where(
            IncidentReport.org_id == org_id,
            IncidentReport.workflow_execution_id == execution_id,
        )
    ).scalar_one_or_none()

    return CustomerRunDetailResponse(
        execution_id=ex.id,
        customer_input_id=ci.id,
        task_text=ci.task_text,
        run_kind=ci.run_kind,
        status=ex.status,
        protection_status=str(meta.get("protection_status") or "clean"),
        protection_level=ci.protection_level,
        mode=ex.mode,
        complexity=str(meta.get("complexity") or "standard"),
        topology=ex.topology,
        calm_message=meta.get("calm_message"),
        answer_text=str(meta.get("final_answer") or ""),
        claims_total=int(meta.get("claims_total") or len(claims)),
        claims_verified=int(meta.get("claims_verified") or 0),
        claims_flagged=int(meta.get("claims_flagged") or 0),
        tokens_used=ex.tokens_used,
        latency_ms=float(meta.get("latency_ms") or 0.0),
        injection_findings=list(ci.injection_findings),
        plan=(
            {
                "complexity": plan_row.complexity,
                "topology": plan_row.topology,
                "restated_request": plan_row.restated_request,
                "requested_output": plan_row.requested_output,
                "agents": list(plan_row.agents),
                "alignment_check": dict(plan_row.alignment_check),
                "planner_model": plan_row.planner_model,
            }
            if plan_row is not None
            else None
        ),
        steps=[
            {
                "id": st.id,
                "agent_role": st.agent_role,
                "hop_index": st.hop_index,
                "attempt_number": st.attempt_number,
                "status": st.status,
                "preview": str(st.output_summary.get("preview") or ""),
                "text": str(st.output_summary.get("text") or ""),
                "tokens_used": st.tokens_used,
                "latency_ms": st.latency_ms,
                "is_cached": st.is_cached,
            }
            for st in steps
        ],
        sources=[
            {
                "id": ev.id,
                "source_id": ev.source_id,
                "source_type": ev.source_type,
                "label": str(ev.meta.get("label") or ev.source_id),
                "uri": ev.uri,
                "snippet": ev.snippet,
                "raw_payload_sha256": ev.raw_payload_sha256,
            }
            for ev in evidences
        ],
        claims=[
            {
                "id": cl.id,
                "origin_agent": cl.origin_agent,
                "statement": cl.statement,
                "numeric_values": list(cl.numeric_values),
                "evidence_ids": list(cl.evidence_ids),
                "verification_status": cl.verification_status,
            }
            for cl in claims
        ],
        verifications=[
            {
                "id": vr.id,
                "claim_id": vr.claim_id,
                "tier": vr.tier,
                "status": vr.status,
                "verifier_model": vr.verifier_model,
                "numeric_check_passed": vr.numeric_check_passed,
                "evidence_anchored": vr.evidence_anchored,
                "latency_ms": vr.latency_ms,
                "reason_codes": list(vr.reason_codes),
                "rationale": vr.rationale,
                "reviewed_by": vr.reviewed_by,
                "checked_at": vr.checked_at.isoformat(),
            }
            for vr in verifs
        ],
        incident=(_incident_to_dict(inc) if inc is not None else None),
        created_at=ci.created_at,
    )


@router.post(
    "/runs/{execution_id}/claims/{claim_id}/review",
    response_model=CustomerClaimReviewResponse,
    summary="Approve or reject a flagged claim directly from the customer run output",
)
def review_customer_claim(
    execution_id: Annotated[str, Path(min_length=1, max_length=64)],
    claim_id: Annotated[str, Path(min_length=1, max_length=64)],
    body: CustomerClaimReviewRequest,
    principal: Annotated[OrgPrincipal, Depends(require_org_role(*_CUSTOMER_ROLES))],
    db: Annotated[Session, Depends(get_db)],
) -> CustomerClaimReviewResponse:
    """Append a human_review verdict on a customer run claim without deleting prior checks."""
    row = db.execute(
        select(CustomerInput, WorkflowExecution)
        .join(WorkflowExecution, WorkflowExecution.id == CustomerInput.workflow_execution_id)
        .where(
            CustomerInput.org_id == principal.org_id,
            CustomerInput.workflow_execution_id == execution_id,
            CustomerInput.deleted_by_customer.is_(False),
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
    execution: WorkflowExecution = row[1]

    claim = db.execute(
        select(Claim).where(
            Claim.id == claim_id,
            Claim.workflow_execution_id == execution_id,
            Claim.org_id == principal.org_id,
        )
    ).scalar_one_or_none()
    if claim is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Claim not found.")

    claim.verification_status = body.decision
    rationale = body.rationale or (
        "Approved by user directly on the run output page."
        if body.decision == "verified"
        else "Rejected by user directly on the run output page."
    )
    review_row = VerificationResultRecord(
        org_id=principal.org_id,
        workflow_execution_id=execution_id,
        claim_id=claim.id,
        tier="human_review",
        status=body.decision,
        verifier_model=None,
        numeric_check_passed=None,
        schema_check_passed=True,
        evidence_anchored=bool(claim.evidence_ids),
        latency_ms=0.0,
        tokens_used=0,
        reason_codes=["human_review_decision"],
        rationale=rationale,
        reviewed_by=principal.user.user_id,
    )
    db.add(review_row)
    db.flush()

    all_claims = (
        db.execute(
            select(Claim).where(
                Claim.org_id == principal.org_id,
                Claim.workflow_execution_id == execution_id,
            )
        )
        .scalars()
        .all()
    )
    claims_total = len(all_claims)
    claims_verified = sum(1 for c in all_claims if c.verification_status == "verified")
    claims_flagged = claims_total - claims_verified
    meta = dict(execution.run_metadata)
    if claims_flagged == 0 and claims_total > 0:
        protection_status = "verified"
        calm_message: str | None = f"All {claims_total} claims reviewed and verified."
    else:
        prior_status = str(meta.get("protection_status") or "needs_attention")
        protection_status = "provisional" if prior_status == "provisional" else "needs_attention"
        calm_message = None
    execution.run_metadata = {
        **meta,
        "claims_total": claims_total,
        "claims_verified": claims_verified,
        "claims_flagged": claims_flagged,
        "protection_status": protection_status,
        "calm_message": calm_message,
    }

    append_audit_log(
        db,
        org_id=principal.org_id,
        actor_id=principal.user.user_id,
        actor_role=principal.role.value,
        event_type=AuditEventType.VERIFICATION_DECISION,
        resource_type="claim",
        resource_id=claim.id,
        payload={
            "tier": "human_review",
            "decision": body.decision,
            "execution_id": execution_id,
            "source": "customer_run_output",
        },
        commit=True,
    )
    db.refresh(review_row)
    return CustomerClaimReviewResponse(
        verification_id=review_row.id,
        claim_id=claim.id,
        decision=body.decision,
        reviewed_by=principal.user.user_id,
        claims_total=claims_total,
        claims_verified=claims_verified,
        claims_flagged=claims_flagged,
        protection_status=protection_status,
        calm_message=calm_message,
    )


def _incident_to_dict(inc: IncidentReport) -> dict[str, Any]:
    return {
        "id": inc.id,
        "execution_id": inc.workflow_execution_id,
        "root_cause_claim_id": inc.root_cause_claim_id,
        "root_cause_agent": inc.root_cause_agent,
        "root_cause_kind": inc.root_cause_kind,
        "final_status": inc.final_status,
        "detection_evidence": inc.detection_evidence,
        "blast_radius_ratio": inc.blast_radius_ratio,
        "preserved_steps": list(inc.preserved_steps),
        "rerun_steps": list(inc.rerun_steps),
        "before_text": inc.before_text,
        "after_text": inc.after_text,
        "plain_summary": inc.plain_summary,
        "conflicts_note": inc.conflicts_note,
        "ladder_timeline": list(inc.ladder_timeline),
        "attempts_count": inc.attempts_count,
        "fix_tokens_used": inc.fix_tokens_used,
        "fix_latency_ms": inc.fix_latency_ms,
        "run_kind": inc.run_kind,
        "created_at": inc.created_at.isoformat(),
    }


@router.get(
    "/incidents",
    summary="List incident reports (appears only after real detected issues)",
)
def list_customer_incidents(
    principal: Annotated[OrgPrincipal, Depends(require_org_role(*_CUSTOMER_ROLES))],
    db: Annotated[Session, Depends(get_db)],
    include_test_runs: Annotated[bool, Query()] = False,
) -> list[dict[str, Any]]:
    """Return DAG-grounded incident reports strictly scoped to principal.org_id."""
    stmt = (
        select(IncidentReport)
        .outerjoin(
            CustomerInput,
            CustomerInput.workflow_execution_id == IncidentReport.workflow_execution_id,
        )
        .where(
            IncidentReport.org_id == principal.org_id,
            (CustomerInput.id.is_(None)) | (CustomerInput.deleted_by_customer.is_(False)),
        )
        .order_by(IncidentReport.created_at.desc())
    )
    if not include_test_runs:
        stmt = stmt.where(IncidentReport.run_kind == "customer")
    rows = db.execute(stmt).scalars().all()
    return [_incident_to_dict(r) for r in rows]


@router.get(
    "/incidents/{incident_id}",
    summary="Get single incident report scoped to organization",
)
def get_customer_incident(
    incident_id: Annotated[str, Path(min_length=1, max_length=64)],
    principal: Annotated[OrgPrincipal, Depends(require_org_role(*_CUSTOMER_ROLES))],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Fetch one incident report verifying strict org_id ownership."""
    inc = db.execute(
        select(IncidentReport).where(
            IncidentReport.id == incident_id,
            IncidentReport.org_id == principal.org_id,
        )
    ).scalar_one_or_none()
    if inc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")
    return _incident_to_dict(inc)


@router.get(
    "/telemetry",
    summary="Get honest customer telemetry separated from Lab/test runs",
)
def get_customer_telemetry(
    principal: Annotated[OrgPrincipal, Depends(require_org_role(*_CUSTOMER_ROLES))],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Return customer vs test telemetry separately (Lab runs never mixed in)."""
    return {
        "customer": compute_customer_telemetry(db, principal.org_id, run_kind="customer"),
        "test": compute_customer_telemetry(db, principal.org_id, run_kind="test"),
    }
