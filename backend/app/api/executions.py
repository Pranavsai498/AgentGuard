"""Workflow execution lifecycle API and authenticated SSE event streaming."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, exists, select
from sqlalchemy.orm import Session, sessionmaker

from app.agents.orchestrator import run_topology_pipeline
from app.core.config import RuntimeMode, Settings
from app.core.logging import redact_text
from app.database.session import get_db
from app.models.entities import (
    AgentExecution,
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
    Workflow,
    WorkflowExecution,
)
from app.schemas.agents import (
    AgentExecutionResponse,
    AgentStepStatus,
    EvidenceRecordResponse,
    ExecutionCreateRequest,
    ExecutionDetailResponse,
    ExecutionSummaryResponse,
    StreamTokenResponse,
)
from app.schemas.core import AuditEventType
from app.security.auth import OrgPrincipal, OrgRole, require_org_role
from app.security.stream_tokens import (
    STREAM_TOKEN_TTL_SECONDS,
    StreamTokenError,
    StreamTokenService,
)
from app.services.audit import append_audit_log
from app.services.execution_events import ExecutionBroker
from app.services.llm_gateway import (
    BudgetExceededError,
    KillSwitchActiveError,
    LiteLLMGateway,
    LLMGatewayError,
    LocalOnlyModeError,
    MissingCredentialsError,
    RateLimitExhaustedError,
    RunBudgetTracker,
    RunStoppedError,
    RunTimeoutError,
    SchemaValidationError,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["executions"])


def _summary_from_row(row: WorkflowExecution) -> ExecutionSummaryResponse:
    meta = dict(row.run_metadata)
    err = meta.get("error_message")
    raw_prompt = str(meta.get("task_prompt") or "").strip()
    return ExecutionSummaryResponse(
        id=row.id,
        org_id=row.org_id,
        workflow_id=row.workflow_id,
        status=row.status,
        mode=row.mode,
        defense_mode=row.defense_mode,
        topology=row.topology,
        seed=row.seed,
        tokens_used=row.tokens_used,
        token_budget=row.token_budget,
        time_limit_seconds=row.time_limit_seconds,
        started_at=row.started_at,
        completed_at=row.completed_at,
        error_message=str(err) if err else None,
        task_preview=raw_prompt[:140] if raw_prompt else None,
        created_at=row.created_at,
    )


def _execute_in_background(
    *,
    execution_id: str,
    org_id: str,
    actor_id: str,
    actor_role: str,
    req: ExecutionCreateRequest,
    model_name: str,
    session_factory: sessionmaker[Session],
    settings: Settings,
    gateway: LiteLLMGateway,
    broker: ExecutionBroker,
    stop_event: threading.Event,
) -> None:
    budget = RunBudgetTracker(
        token_budget=req.token_budget,
        time_limit_seconds=float(req.time_limit_seconds),
        stop_event=stop_event,
    )

    def emit(event_type: str, data: dict[str, Any]) -> None:
        broker.publish(
            execution_id=execution_id,
            org_id=org_id,
            event_type=event_type,
            data=data,
        )

    final_status = "failed"
    error_message: str | None = None
    tokens_used = 0
    secrets = settings.secret_values()

    try:
        with session_factory() as db:
            row = db.get(WorkflowExecution, execution_id)
            if row is None:
                return
            row.status = "running"
            row.started_at = datetime.now(UTC)
            db.commit()

        emit(
            "run_started",
            {
                "mode": req.mode.value,
                "model": model_name,
                "seed": req.seed,
                "topology": req.topology.value,
                "defense_mode": req.defense_mode.value,
                "token_budget": req.token_budget,
                "time_limit_seconds": req.time_limit_seconds,
            },
        )

        result = run_topology_pipeline(
            run_id=execution_id,
            task_prompt=req.task_prompt,
            seed=req.seed,
            mode=req.mode,
            topology=req.topology,
            model=model_name,
            max_hops=req.max_hops,
            max_retries=req.max_retries,
            settings=settings,
            gateway=gateway,
            budget=budget,
            on_event=emit,
        )
        tokens_used = result.tokens_used

        with session_factory() as db:
            for tp in result.tool_payloads:
                db.add(
                    EvidenceRecord(
                        org_id=org_id,
                        workflow_execution_id=execution_id,
                        source_type=tp.evidence.source_type.value,
                        source_id=tp.evidence.source_id,
                        uri=tp.evidence.uri,
                        snippet=tp.evidence.snippet,
                        raw_payload_sha256=tp.evidence.raw_payload_sha256,
                        meta=dict(tp.evidence.metadata),
                        captured_at=tp.evidence.captured_at,
                    )
                )
            for idx, step in enumerate(result.steps):
                db.add(
                    AgentExecution(
                        org_id=org_id,
                        workflow_execution_id=execution_id,
                        agent_role=step.role.value,
                        hop_index=idx,
                        attempt_number=1,
                        status=AgentStepStatus.COMPLETED.value,
                        idempotency_key=f"{execution_id}:{step.role.value}:{idx}",
                        input_summary=step.input_summary,
                        output_summary=step.output.model_dump(),
                        tokens_used=step.tokens_used,
                        latency_ms=step.latency_ms,
                        is_cached=step.is_cached,
                    )
                )
            row = db.get(WorkflowExecution, execution_id)
            if row is not None:
                row.status = "completed"
                row.tokens_used = tokens_used
                row.completed_at = datetime.now(UTC)
                meta = dict(row.run_metadata)
                meta["interceptions"] = result.interceptions
                row.run_metadata = meta
            append_audit_log(
                db,
                org_id=org_id,
                actor_id=actor_id,
                actor_role=actor_role,
                event_type=AuditEventType.WORKFLOW_RUN_COMPLETED,
                resource_type="workflow_execution",
                resource_id=execution_id,
                payload={
                    "status": "completed",
                    "mode": req.mode.value,
                    "seed": req.seed,
                    "tokens_used": tokens_used,
                },
                commit=True,
            )

        final_status = "completed"
        emit(
            "run_completed",
            {
                "status": "completed",
                "tokens_used": tokens_used,
                "steps_completed": len(result.steps),
            },
        )
    except RunStoppedError as exc:
        final_status = "aborted"
        error_message = redact_text(str(exc), secrets)
        tokens_used = budget.tokens_used
        emit("run_stopped", {"status": "aborted", "message": error_message})
    except (
        MissingCredentialsError,
        LocalOnlyModeError,
        KillSwitchActiveError,
        BudgetExceededError,
        RunTimeoutError,
        RateLimitExhaustedError,
        SchemaValidationError,
        LLMGatewayError,
    ) as exc:
        final_status = "failed"
        error_message = redact_text(str(exc), secrets)
        tokens_used = budget.tokens_used
        emit(
            "run_failed",
            {"status": "failed", "error_type": type(exc).__name__, "message": error_message},
        )
    except Exception:
        final_status = "failed"
        error_message = "Execution failed due to an unexpected internal error."
        tokens_used = budget.tokens_used
        logger.exception(
            "Unhandled execution failure",
            extra={"execution_id": execution_id, "org_id": org_id},
        )
        emit(
            "run_failed",
            {"status": "failed", "error_type": "InternalError", "message": error_message},
        )
    finally:
        if final_status != "completed":
            try:
                with session_factory() as db:
                    row = db.get(WorkflowExecution, execution_id)
                    if row is not None:
                        row.status = final_status
                        row.tokens_used = tokens_used
                        row.completed_at = datetime.now(UTC)
                        meta = dict(row.run_metadata)
                        meta["error_message"] = error_message
                        row.run_metadata = meta
                    append_audit_log(
                        db,
                        org_id=org_id,
                        actor_id=actor_id,
                        actor_role=actor_role,
                        event_type=AuditEventType.WORKFLOW_RUN_COMPLETED,
                        resource_type="workflow_execution",
                        resource_id=execution_id,
                        payload={
                            "status": final_status,
                            "mode": req.mode.value,
                            "seed": req.seed,
                            "tokens_used": tokens_used,
                        },
                        commit=True,
                    )
            except Exception:
                logger.exception(
                    "Failed persisting terminal execution state",
                    extra={"execution_id": execution_id},
                )
        broker.mark_done(execution_id)


@router.post(
    "/orgs/{org_id}/workflows/{workflow_id}/executions",
    response_model=ExecutionSummaryResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Create and start a 4-agent workflow execution",
)
def start_execution(
    request: Request,
    workflow_id: Annotated[str, Path(min_length=1, max_length=64)],
    body: ExecutionCreateRequest,
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> ExecutionSummaryResponse:
    """Start a deterministic Linear pipeline run (MOCK or LIVE) and audit-log it."""
    settings: Settings = request.app.state.settings
    if settings.global_kill_switch:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Execution blocked: GLOBAL_KILL_SWITCH is active.",
        )

    wf = db.execute(
        select(Workflow).where(Workflow.id == workflow_id, Workflow.org_id == principal.org_id)
    ).scalar_one_or_none()
    if wf is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found.")

    model_name = (
        body.model
        if body.model
        else (
            "mock/deterministic-v1" if body.mode == RuntimeMode.MOCK else settings.llm_default_model
        )
    )

    execution = WorkflowExecution(
        org_id=principal.org_id,
        workflow_id=wf.id,
        initiated_by=principal.user.user_id,
        status="pending",
        mode=body.mode.value,
        defense_mode=body.defense_mode.value,
        topology=body.topology.value,
        seed=body.seed,
        local_only_mode=settings.local_only_mode,
        max_hops=body.max_hops,
        max_retries=body.max_retries,
        token_budget=body.token_budget,
        time_limit_seconds=body.time_limit_seconds,
        tokens_used=0,
        run_metadata={"task_prompt": body.task_prompt, "model": model_name},
    )
    db.add(execution)
    db.flush()

    append_audit_log(
        db,
        org_id=principal.org_id,
        actor_id=principal.user.user_id,
        actor_role=principal.role.value,
        event_type=AuditEventType.WORKFLOW_RUN_STARTED,
        resource_type="workflow_execution",
        resource_id=execution.id,
        payload={
            "workflow_id": wf.id,
            "mode": body.mode.value,
            "seed": body.seed,
            "token_budget": body.token_budget,
        },
        commit=True,
    )
    db.refresh(execution)

    broker: ExecutionBroker = request.app.state.execution_broker
    stop_event = broker.register_run(execution.id)
    session_factory: sessionmaker[Session] = request.app.state.session_factory
    gateway: LiteLLMGateway = request.app.state.llm_gateway

    worker = threading.Thread(
        target=_execute_in_background,
        kwargs={
            "execution_id": execution.id,
            "org_id": principal.org_id,
            "actor_id": principal.user.user_id,
            "actor_role": principal.role.value,
            "req": body,
            "model_name": model_name,
            "session_factory": session_factory,
            "settings": settings,
            "gateway": gateway,
            "broker": broker,
            "stop_event": stop_event,
        },
        daemon=True,
        name=f"agentguard-run-{execution.id[:8]}",
    )
    worker.start()

    return _summary_from_row(execution)


@router.get(
    "/orgs/{org_id}/executions",
    response_model=list[ExecutionSummaryResponse],
    summary="List workflow execution history for organization",
)
def list_executions(
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST, OrgRole.VIEWER)),
    ],
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    lab_only: Annotated[bool, Query()] = False,
) -> list[ExecutionSummaryResponse]:
    """Return execution history strictly belonging to principal.org_id."""
    stmt = select(WorkflowExecution).where(WorkflowExecution.org_id == principal.org_id)
    if lab_only:
        has_customer_input = exists().where(
            CustomerInput.workflow_execution_id == WorkflowExecution.id
        )
        stmt = stmt.where(~has_customer_input)
    stmt = stmt.order_by(WorkflowExecution.created_at.desc()).limit(limit).offset(offset)
    return [_summary_from_row(row) for row in db.execute(stmt).scalars().all()]


@router.delete(
    "/orgs/{org_id}/executions/{execution_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a lab-only execution and linked operational records (audit log kept)",
)
def delete_lab_execution(
    execution_id: Annotated[str, Path(min_length=1, max_length=64)],
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Cascade-delete a lab-only run and its linked records; audit_logs stays append-only."""
    row = db.execute(
        select(WorkflowExecution).where(
            WorkflowExecution.id == execution_id,
            WorkflowExecution.org_id == principal.org_id,
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found.")

    linked_customer = (
        db.execute(
            select(CustomerInput.id).where(CustomerInput.workflow_execution_id == execution_id)
        )
        .scalars()
        .first()
    )
    if linked_customer is not None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Lab execution not found (delete customer runs from Customer Past Runs).",
        )
    if row.status in {"pending", "running"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete an active execution while it is still running.",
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
        resource_type="workflow_execution",
        resource_id=execution_id,
        payload={"action": "lab_run_deleted", "execution_id": execution_id},
        commit=True,
    )


@router.get(
    "/orgs/{org_id}/executions/{execution_id}",
    response_model=ExecutionDetailResponse,
    summary="Get full execution details including agent steps and evidence",
)
def get_execution_detail(
    execution_id: Annotated[str, Path(min_length=1, max_length=64)],
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST, OrgRole.VIEWER)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> ExecutionDetailResponse:
    """Return run metadata, per-agent step outputs, and captured evidence."""
    row = db.execute(
        select(WorkflowExecution).where(
            WorkflowExecution.id == execution_id,
            WorkflowExecution.org_id == principal.org_id,
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found.")

    steps = (
        db.execute(
            select(AgentExecution)
            .where(
                AgentExecution.workflow_execution_id == row.id,
                AgentExecution.org_id == principal.org_id,
            )
            .order_by(AgentExecution.hop_index.asc())
        )
        .scalars()
        .all()
    )
    evidence = (
        db.execute(
            select(EvidenceRecord)
            .where(
                EvidenceRecord.workflow_execution_id == row.id,
                EvidenceRecord.org_id == principal.org_id,
            )
            .order_by(EvidenceRecord.created_at.asc())
        )
        .scalars()
        .all()
    )

    summary = _summary_from_row(row)
    return ExecutionDetailResponse(
        **summary.model_dump(),
        task_prompt=str(row.run_metadata.get("task_prompt", "")),
        steps=[
            AgentExecutionResponse(
                id=s.id,
                agent_role=s.agent_role,
                hop_index=s.hop_index,
                attempt_number=s.attempt_number,
                status=s.status,
                input_summary=dict(s.input_summary),
                output_summary=dict(s.output_summary),
                tokens_used=s.tokens_used,
                latency_ms=s.latency_ms,
                is_cached=s.is_cached,
                created_at=s.created_at,
                updated_at=s.updated_at,
            )
            for s in steps
        ],
        evidence=[
            EvidenceRecordResponse(
                id=e.id,
                source_type=e.source_type,
                source_id=e.source_id,
                uri=e.uri,
                snippet=e.snippet,
                raw_payload_sha256=e.raw_payload_sha256,
                captured_at=e.captured_at,
            )
            for e in evidence
        ],
    )


@router.post(
    "/orgs/{org_id}/executions/{execution_id}/stop",
    response_model=ExecutionSummaryResponse,
    summary="Request cooperative stop of a running execution",
)
def stop_execution(
    request: Request,
    execution_id: Annotated[str, Path(min_length=1, max_length=64)],
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> ExecutionSummaryResponse:
    """Signal cooperative cancellation for an execution within principal.org_id."""
    row = db.execute(
        select(WorkflowExecution).where(
            WorkflowExecution.id == execution_id,
            WorkflowExecution.org_id == principal.org_id,
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found.")

    broker: ExecutionBroker = request.app.state.execution_broker
    signaled = broker.request_stop(execution_id)
    append_audit_log(
        db,
        org_id=principal.org_id,
        actor_id=principal.user.user_id,
        actor_role=principal.role.value,
        event_type=AuditEventType.CIRCUIT_BREAKER_TRIGGERED,
        resource_type="workflow_execution",
        resource_id=execution_id,
        payload={"action": "stop_requested", "active_run_signaled": signaled},
        commit=True,
    )
    db.refresh(row)
    return _summary_from_row(row)


@router.post(
    "/orgs/{org_id}/executions/{execution_id}/stream-token",
    response_model=StreamTokenResponse,
    summary="Issue short-lived authenticated token for SSE event stream",
)
def issue_stream_token(
    request: Request,
    execution_id: Annotated[str, Path(min_length=1, max_length=64)],
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST, OrgRole.VIEWER, OrgRole.CUSTOMER)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> StreamTokenResponse:
    """Mint a 60-second signed SSE stream token scoped to (org_id, user_id, execution_id)."""
    row = db.execute(
        select(WorkflowExecution).where(
            WorkflowExecution.id == execution_id,
            WorkflowExecution.org_id == principal.org_id,
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found.")
    if principal.role == OrgRole.CUSTOMER:
        ci_id = db.execute(
            select(CustomerInput.id).where(
                CustomerInput.org_id == principal.org_id,
                CustomerInput.workflow_execution_id == execution_id,
                CustomerInput.deleted_by_customer.is_(False),
            )
        ).scalar_one_or_none()
        if ci_id is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found."
            )

    token_svc: StreamTokenService = request.app.state.stream_tokens
    token, ttl = token_svc.issue(
        org_id=principal.org_id,
        user_id=principal.user.user_id,
        execution_id=execution_id,
        ttl_seconds=STREAM_TOKEN_TTL_SECONDS,
    )
    return StreamTokenResponse(
        stream_token=token,
        expires_in_seconds=ttl,
        stream_path=f"/stream/executions/{execution_id}",
    )


@router.get(
    "/stream/executions/{execution_id}",
    summary="Stream real execution lifecycle events over SSE",
)
async def stream_execution_events(
    request: Request,
    execution_id: Annotated[str, Path(min_length=1, max_length=64)],
    stream_token: Annotated[str, Query(min_length=10, max_length=1024)],
) -> StreamingResponse:
    """Authenticate short-lived token and stream genuine backend events over SSE."""
    token_svc: StreamTokenService = request.app.state.stream_tokens
    try:
        stream_claims = token_svc.verify(stream_token, expected_execution_id=execution_id)
    except StreamTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired stream token.",
        ) from exc

    broker: ExecutionBroker = request.app.state.execution_broker
    shutdown_event: threading.Event | None = getattr(request.app.state, "shutdown_event", None)

    async def event_generator() -> AsyncIterator[str]:
        cursor = 0
        idle_ticks = 0
        max_idle_ticks = 600  # 60s max idle stream safeguard
        while idle_ticks < max_idle_ticks:
            if (shutdown_event is not None and shutdown_event.is_set()) or (
                await request.is_disconnected()
            ):
                break
            events, done = broker.read_since(execution_id, cursor)
            if events:
                idle_ticks = 0
                for ev in events:
                    if ev.org_id != stream_claims.org_id:
                        continue
                    payload = json.dumps(
                        {
                            "seq": ev.seq,
                            "event_type": ev.event_type,
                            "execution_id": ev.execution_id,
                            "timestamp": ev.timestamp,
                            "data": ev.data,
                        },
                        ensure_ascii=True,
                    )
                    yield f"event: {ev.event_type}\ndata: {payload}\n\n"
                    cursor += 1
            if done:
                yield "event: stream_end\ndata: {}\n\n"
                break
            idle_ticks += 1
            await asyncio.sleep(0.1)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
        },
    )
