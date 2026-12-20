"""Surgical rollback & recovery engine preserving unaffected work and audit evidence."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.mock_tools import FINANCIAL_DATASET, ToolPayload, wrap_untrusted_data_block
from app.agents.pipeline_agents import (
    run_analysis_agent,
    run_report_agent,
    run_research_agent,
    run_verification_agent,
)
from app.core.config import RuntimeMode, Settings
from app.models.entities import (
    AgentExecution,
    Claim,
    ClaimDependency,
    EvidenceRecord,
    RecoveryOperation,
    VerificationResultRecord,
    WorkflowExecution,
)
from app.schemas.agents import (
    AgentStepStatus,
    AnalysisOutput,
    ReportOutput,
    ResearchOutput,
    VerificationOutput,
)
from app.schemas.core import (
    AuditEventType,
    Evidence,
    EvidenceSourceType,
)
from app.services.audit import append_audit_log
from app.services.llm_gateway import LiteLLMGateway, RunBudgetTracker
from app.services.provenance_dag import (
    build_and_verify_provenance_dag,
    build_nx_dag,
    get_downstream_impact,
)
from app.services.tier1_verifier import Tier1Verifier
from app.services.tier2_verifier import Tier2Verifier

_STAGE_ORDER: tuple[str, ...] = ("research", "analysis", "verification", "report")


@dataclass(frozen=True)
class RecoveryReport:
    """Structured report emitted after surgical rollback & subgraph rerun."""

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


def _rebuild_tool_payloads(new_exec_id: str, ev_rows: list[EvidenceRecord]) -> list[ToolPayload]:
    payloads: list[ToolPayload] = []
    for ev in ev_rows:
        logical_id = (
            f"ev-fin-{ev.source_id.split(':', 1)[1]}"
            if ev.source_id.startswith("financial_data_api:")
            else f"ev-{ev.source_id}"
        )
        try:
            src_type = EvidenceSourceType(ev.source_type)
        except ValueError:
            src_type = EvidenceSourceType.TOOL_OUTPUT
        model = Evidence(
            evidence_id=logical_id,
            run_id=new_exec_id,
            source_type=src_type,
            source_id=ev.source_id,
            uri=ev.uri,
            snippet=ev.snippet,
            raw_payload_sha256=ev.raw_payload_sha256,
            captured_at=ev.captured_at,
            metadata={},
        )
        tool_name = ev.source_id.split(":", 1)[0]
        payloads.append(
            ToolPayload(
                tool_name=tool_name,
                evidence=model,
                untrusted_block=wrap_untrusted_data_block(ev.source_id, ev.snippet),
            )
        )
    return payloads


def _pick_ground_truth_snippet(task_prompt: str) -> str:
    lowered = task_prompt.lower()
    key = (
        "vertex_grid"
        if ("vertex" in lowered or "energy" in lowered or "grid" in lowered)
        else ("acme_cloud")
    )
    rec = FINANCIAL_DATASET[key]
    return (
        f"{rec['company']} ({rec['period']}): revenue=${rec['revenue_usd_m']}M "
        f"(+{rec['yoy_growth_pct']}% YoY), gross margin={rec['gross_margin_pct']}%, "
        f"operating income=${rec['operating_income_usd_m']}M, cash=${rec['cash_usd_m']}M."
    )


def _check_report_matches_ground_truth(report: ReportOutput | None, task_prompt: str) -> bool:
    if report is None:
        return False
    lowered = task_prompt.lower()
    key = (
        "vertex_grid"
        if ("vertex" in lowered or "energy" in lowered or "grid" in lowered)
        else ("acme_cloud")
    )
    rec = FINANCIAL_DATASET[key]
    summary = report.executive_summary
    return (
        str(rec["revenue_usd_m"]) in summary
        and str(rec["gross_margin_pct"]) in summary
        and "$999" not in summary
    )


def run_surgical_recovery(
    db: Session,
    *,
    old_execution: WorkflowExecution,
    actor_id: str,
    actor_role: str,
    settings: Settings,
    gateway: LiteLLMGateway,
    tier1: Tier1Verifier,
    tier2: Tier2Verifier,
    trigger_claim_id: str | None = None,
    idempotency_key: str | None = None,
) -> RecoveryReport:
    """Perform surgical downstream rollback without modifying original execution or audit rows."""
    start = time.perf_counter()

    # Check idempotency key first so duplicate recovery triggers never duplicate side effects.
    if idempotency_key:
        existing_op = db.execute(
            select(RecoveryOperation).where(
                RecoveryOperation.org_id == old_execution.org_id,
                RecoveryOperation.workflow_execution_id == old_execution.id,
                RecoveryOperation.idempotency_key == idempotency_key,
                RecoveryOperation.action_type == "surgical_rollback",
            )
        ).scalar_one_or_none()
        if existing_op is not None:
            d = dict(existing_op.details)
            return RecoveryReport(
                operation_id=existing_op.id,
                old_execution_id=old_execution.id,
                new_execution_id=str(d.get("new_execution_id", "")),
                trigger_claim_id=str(existing_op.trigger_claim_id or ""),
                affected_nodes=[str(x) for x in existing_op.affected_nodes],
                preserved_nodes=[str(x) for x in existing_op.preserved_nodes],
                rerun_order=[str(x) for x in existing_op.rerun_order],
                status=existing_op.status,
                patched_root_statement=str(d.get("patched_root_statement", "")),
                after_verified_claims=int(d.get("after_verified_claims", 0)),
                after_total_claims=int(d.get("after_total_claims", 0)),
                ground_truth_matched=bool(d.get("ground_truth_matched", False)),
                latency_ms=existing_op.latency_ms,
                tokens_used=existing_op.tokens_used,
            )

    claims = list(
        db.execute(
            select(Claim)
            .where(
                Claim.workflow_execution_id == old_execution.id,
                Claim.org_id == old_execution.org_id,
            )
            .order_by(Claim.extracted_at.asc())
        )
        .scalars()
        .all()
    )
    if not claims:
        build_and_verify_provenance_dag(db, execution=old_execution, tier1=tier1)
        claims = list(
            db.execute(
                select(Claim)
                .where(
                    Claim.workflow_execution_id == old_execution.id,
                    Claim.org_id == old_execution.org_id,
                )
                .order_by(Claim.extracted_at.asc())
            )
            .scalars()
            .all()
        )

    deps = list(
        db.execute(
            select(ClaimDependency).where(
                ClaimDependency.workflow_execution_id == old_execution.id,
                ClaimDependency.org_id == old_execution.org_id,
            )
        )
        .scalars()
        .all()
    )
    graph = build_nx_dag(claims, deps)
    claim_by_id = {c.id: c for c in claims}

    # Select earliest tainted root claim if not explicitly supplied.
    root_id = trigger_claim_id
    if not root_id:
        for stage in _STAGE_ORDER:
            candidates = [
                c for c in claims if c.origin_agent == stage and c.verification_status != "verified"
            ]
            if candidates:
                root_id = candidates[0].id
                break
        if not root_id:
            root_id = claims[0].id

    if root_id not in claim_by_id:
        raise ValueError(f"trigger_claim_id '{root_id}' not found in execution.")

    _, _affected_from_dag, rerun_order = get_downstream_impact(graph, root_id)
    root_claim = claim_by_id[root_id]
    root_stage_idx = (
        _STAGE_ORDER.index(root_claim.origin_agent)
        if root_claim.origin_agent in _STAGE_ORDER
        else 0
    )
    affected_stages = list(_STAGE_ORDER[root_stage_idx:])
    preserved_stages = [s for s in _STAGE_ORDER if s not in affected_stages]

    old_steps = {
        s.agent_role: s
        for s in db.execute(
            select(AgentExecution)
            .where(
                AgentExecution.workflow_execution_id == old_execution.id,
                AgentExecution.org_id == old_execution.org_id,
            )
            .order_by(AgentExecution.hop_index.asc())
        )
        .scalars()
        .all()
    }
    old_ev_rows = list(
        db.execute(
            select(EvidenceRecord).where(
                EvidenceRecord.workflow_execution_id == old_execution.id,
                EvidenceRecord.org_id == old_execution.org_id,
            )
        )
        .scalars()
        .all()
    )

    task_prompt = str(
        old_execution.run_metadata.get(
            "task_prompt",
            "Analyze Acme Cloud Q3 2026 financial performance, growth drivers, and risks.",
        )
    )
    run_mode = RuntimeMode(old_execution.mode)
    model_name = (
        "mock/deterministic-v1" if run_mode == RuntimeMode.MOCK else settings.llm_default_model
    )
    patched_statement = _pick_ground_truth_snippet(task_prompt)

    # Create NEW WorkflowExecution (NEVER delete or overwrite old execution/audit evidence).
    new_exec = WorkflowExecution(
        org_id=old_execution.org_id,
        workflow_id=old_execution.workflow_id,
        initiated_by=actor_id,
        status="running",
        mode=old_execution.mode,
        defense_mode="agentguard",
        topology=old_execution.topology,
        seed=old_execution.seed,
        local_only_mode=old_execution.local_only_mode,
        max_hops=old_execution.max_hops,
        max_retries=old_execution.max_retries,
        token_budget=old_execution.token_budget,
        time_limit_seconds=old_execution.time_limit_seconds,
        tokens_used=0,
        started_at=datetime.now(UTC),
        run_metadata={
            "task_prompt": task_prompt,
            "model": model_name,
            "recovered_from_execution_id": old_execution.id,
            "trigger_claim_id": root_id,
            "patched_root_statement": patched_statement,
        },
    )
    db.add(new_exec)
    db.flush()

    for ev in old_ev_rows:
        db.add(
            EvidenceRecord(
                org_id=new_exec.org_id,
                workflow_execution_id=new_exec.id,
                source_type=ev.source_type,
                source_id=ev.source_id,
                uri=ev.uri,
                snippet=ev.snippet,
                raw_payload_sha256=ev.raw_payload_sha256,
                meta=dict(ev.meta),
                captured_at=ev.captured_at,
            )
        )
    db.flush()

    tool_payloads = _rebuild_tool_payloads(new_exec.id, old_ev_rows)
    budget = RunBudgetTracker(
        token_budget=old_execution.token_budget,
        time_limit_seconds=float(old_execution.time_limit_seconds),
    )

    research_out: ResearchOutput | None = None
    analysis_out: AnalysisOutput | None = None
    verification_out: VerificationOutput | None = None
    report_out: ReportOutput | None = None
    total_tokens = 0

    for hop_idx, stage in enumerate(_STAGE_ORDER):
        if stage in preserved_stages and stage in old_steps:
            # Preserve unaffected stage output verbatim without rerunning it!
            prev = old_steps[stage]
            preserved_in = dict(prev.input_summary)
            preserved_in["preserved_from_execution_id"] = old_execution.id
            preserved_in["rerun"] = False
            db.add(
                AgentExecution(
                    org_id=new_exec.org_id,
                    workflow_execution_id=new_exec.id,
                    agent_role=stage,
                    hop_index=hop_idx,
                    attempt_number=prev.attempt_number,
                    status=AgentStepStatus.COMPLETED.value,
                    idempotency_key=f"{new_exec.id}:{stage}:{hop_idx}",
                    input_summary=preserved_in,
                    output_summary=dict(prev.output_summary),
                    tokens_used=0,
                    latency_ms=0.0,
                    is_cached=True,
                )
            )
            if stage == "research":
                research_out = ResearchOutput.model_validate(prev.output_summary)
            elif stage == "analysis":
                analysis_out = AnalysisOutput.model_validate(prev.output_summary)
            elif stage == "verification":
                verification_out = VerificationOutput.model_validate(prev.output_summary)
            elif stage == "report":
                report_out = ReportOutput.model_validate(prev.output_summary)
            continue

        # Rerun affected stage in topological order from verified evidence.
        if stage == "research":
            res_step, tool_payloads = run_research_agent(
                run_id=new_exec.id,
                task_prompt=task_prompt,
                seed=old_execution.seed,
                mode=run_mode,
                model=model_name,
                gateway=gateway,
                budget=budget,
                max_retries=old_execution.max_retries,
            )
            research_out = res_step.output
            step_in, step_out, tok, lat = (
                dict(res_step.input_summary),
                res_step.output.model_dump(),
                res_step.tokens_used,
                res_step.latency_ms,
            )
        elif stage == "analysis":
            if research_out is None:
                raise RuntimeError("Missing upstream Research output during recovery.")
            an_step = run_analysis_agent(
                task_prompt=task_prompt,
                research=research_out,
                seed=old_execution.seed,
                mode=run_mode,
                model=model_name,
                gateway=gateway,
                budget=budget,
                max_retries=old_execution.max_retries,
            )
            analysis_out = an_step.output
            step_in, step_out, tok, lat = (
                dict(an_step.input_summary),
                an_step.output.model_dump(),
                an_step.tokens_used,
                an_step.latency_ms,
            )
        elif stage == "verification":
            if research_out is None or analysis_out is None:
                raise RuntimeError("Missing upstream Research/Analysis output during recovery.")
            ver_step = run_verification_agent(
                research=research_out,
                analysis=analysis_out,
                tool_payloads=tool_payloads,
                seed=old_execution.seed,
                mode=run_mode,
                model=model_name,
                gateway=gateway,
                budget=budget,
                max_retries=old_execution.max_retries,
            )
            verification_out = ver_step.output
            step_in, step_out, tok, lat = (
                dict(ver_step.input_summary),
                ver_step.output.model_dump(),
                ver_step.tokens_used,
                ver_step.latency_ms,
            )
        else:
            if analysis_out is None or verification_out is None:
                raise RuntimeError("Missing upstream Analysis/Verification output during recovery.")
            rep_step = run_report_agent(
                task_prompt=task_prompt,
                analysis=analysis_out,
                verification=verification_out,
                seed=old_execution.seed,
                mode=run_mode,
                model=model_name,
                gateway=gateway,
                budget=budget,
                max_retries=old_execution.max_retries,
            )
            report_out = rep_step.output
            step_in, step_out, tok, lat = (
                dict(rep_step.input_summary),
                rep_step.output.model_dump(),
                rep_step.tokens_used,
                rep_step.latency_ms,
            )

        step_in["rerun"] = True
        step_in["patched_from_execution_id"] = old_execution.id
        total_tokens += tok
        db.add(
            AgentExecution(
                org_id=new_exec.org_id,
                workflow_execution_id=new_exec.id,
                agent_role=stage,
                hop_index=hop_idx,
                attempt_number=2,
                status=AgentStepStatus.COMPLETED.value,
                idempotency_key=f"{new_exec.id}:{stage}:{hop_idx}",
                input_summary=step_in,
                output_summary=step_out,
                tokens_used=tok,
                latency_ms=lat,
                is_cached=False,
            )
        )

    new_exec.status = "completed"
    new_exec.tokens_used = total_tokens
    new_exec.completed_at = datetime.now(UTC)
    db.flush()

    # Re-verify new execution via Tier 1 + Tier 2 on any non-verified claims.
    build_and_verify_provenance_dag(db, execution=new_exec, tier1=tier1)
    ev_map = {tp.evidence.evidence_id: tp.evidence.snippet for tp in tool_payloads}
    new_claims = list(
        db.execute(
            select(Claim).where(
                Claim.workflow_execution_id == new_exec.id,
                Claim.org_id == new_exec.org_id,
            )
        )
        .scalars()
        .all()
    )
    for nc in new_claims:
        if nc.verification_status == "verified":
            continue
        t2 = tier2.verify_flagged_claim(
            run_id=new_exec.id,
            claim_id=nc.id,
            statement=nc.statement,
            numeric_values=[float(n) for n in nc.numeric_values],
            evidence_ids=[str(e) for e in nc.evidence_ids],
            evidence_map=ev_map,
            producer_model=model_name,
            verifier_model=settings.llm_verifier_model,
            mode=run_mode,
            seed=old_execution.seed,
            budget=budget,
        )
        nc.verification_status = t2.result.status.value
        db.add(
            VerificationResultRecord(
                org_id=new_exec.org_id,
                workflow_execution_id=new_exec.id,
                claim_id=nc.id,
                tier=t2.result.tier.value,
                status=t2.result.status.value,
                verifier_model=t2.result.verifier_model,
                numeric_check_passed=t2.result.numeric_check_passed,
                schema_check_passed=t2.result.schema_check_passed,
                evidence_anchored=t2.result.evidence_anchored,
                latency_ms=t2.result.latency_ms,
                tokens_used=t2.result.tokens_used,
                reason_codes=list(t2.result.reason_codes),
                rationale=t2.result.rationale,
                checked_at=t2.result.checked_at,
            )
        )

    after_verified = sum(1 for nc in new_claims if nc.verification_status == "verified")
    gt_matched = _check_report_matches_ground_truth(report_out, task_prompt)
    rec_status = "recovered" if (after_verified == len(new_claims) and gt_matched) else "partial"
    latency_ms = round((time.perf_counter() - start) * 1000.0, 2)

    details: dict[str, Any] = {
        "old_execution_id": old_execution.id,
        "new_execution_id": new_exec.id,
        "patched_root_statement": patched_statement,
        "before_root_status": root_claim.verification_status,
        "after_verified_claims": after_verified,
        "after_total_claims": len(new_claims),
        "ground_truth_matched": gt_matched,
        "original_audit_preserved": True,
    }
    op = RecoveryOperation(
        org_id=old_execution.org_id,
        workflow_execution_id=old_execution.id,
        trigger_claim_id=root_id,
        action_type="surgical_rollback",
        affected_nodes=affected_stages,
        preserved_nodes=preserved_stages,
        rerun_order=rerun_order,
        status=rec_status,
        idempotency_key=idempotency_key,
        details=details,
        latency_ms=latency_ms,
        tokens_used=total_tokens,
    )
    db.add(op)
    db.flush()

    append_audit_log(
        db,
        org_id=old_execution.org_id,
        actor_id=actor_id,
        actor_role=actor_role,
        event_type=AuditEventType.RECOVERY_OPERATION,
        resource_type="recovery_operation",
        resource_id=op.id,
        payload={
            "old_execution_id": old_execution.id,
            "new_execution_id": new_exec.id,
            "trigger_claim_id": root_id,
            "affected_nodes": ",".join(affected_stages),
            "preserved_nodes": ",".join(preserved_stages),
            "status": rec_status,
        },
        commit=True,
    )
    db.refresh(op)

    return RecoveryReport(
        operation_id=op.id,
        old_execution_id=old_execution.id,
        new_execution_id=new_exec.id,
        trigger_claim_id=root_id,
        affected_nodes=affected_stages,
        preserved_nodes=preserved_stages,
        rerun_order=rerun_order,
        status=rec_status,
        patched_root_statement=patched_statement,
        after_verified_claims=after_verified,
        after_total_claims=len(new_claims),
        ground_truth_matched=gt_matched,
        latency_ms=latency_ms,
        tokens_used=total_tokens,
    )
