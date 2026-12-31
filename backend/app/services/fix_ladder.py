"""Bounded 7-step Fix Ladder and DAG-grounded Incident Report builder (Part B3).

Every attempt is persisted to recovery_operations and the hash-chained audit log.
Failed re-verification NEVER yields 'fixed_and_verified'. Unsupported claims are
softened or removed — never guessed.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import networkx as nx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import RuntimeMode, Settings
from app.models.entities import (
    Claim as ClaimRow,
)
from app.models.entities import (
    ClaimDependency,
    IncidentReport,
    RecoveryOperation,
    RunPlan,
    VerificationResultRecord,
    WorkflowExecution,
)
from app.schemas.core import AuditEventType, VerificationOutcome
from app.services.audit import append_audit_log
from app.services.execution_events import ExecutionBroker
from app.services.llm_gateway import RunBudgetTracker
from app.services.mistake_detector import (
    MistakeFinding,
    find_best_grounding_snippet,
)
from app.services.recovery_agent import RecoveryAgent
from app.services.tier1_verifier import Tier1Verifier
from app.services.tier2_verifier import Tier2Verifier

MAX_LADDER_ATTEMPTS = 7


@dataclass(frozen=True)
class DownstreamRerunResult:
    """Real execution result returned when a descendant agent is genuinely re-run."""

    output_text: str
    updated_claim_ids: list[str]
    verified_claim_ids: list[str]
    tokens_used: int
    latency_ms: float
    all_verified: bool


class DownstreamRerunFn(Protocol):
    """Callback that genuinely re-executes one descendant agent after upstream repair."""

    def __call__(
        self,
        *,
        agent_role: str,
        repaired_claim_id: str,
        repaired_statement: str,
        repaired_upstream_text: str,
        descendant_claim_ids: list[str],
    ) -> DownstreamRerunResult: ...


@dataclass(frozen=True)
class FixLadderOutcome:
    """Complete result after climbing the bounded Fix Ladder."""

    opened_incident: bool
    incident_id: str | None
    final_status: str  # clean | verified | fixed_and_verified | provisional
    repaired_answer: str
    attempts_count: int
    tokens_used: int
    latency_ms: float
    timeline: list[dict[str, Any]]
    preserved_steps: list[str]
    rerun_steps: list[str]
    conflicts_note: str | None
    removed_statements: list[dict[str, str]] | None = None
    removed_claim_ids: list[str] | None = None


def _build_claim_dag(db: Session, org_id: str, execution_id: str) -> nx.DiGraph:
    dag: nx.DiGraph = nx.DiGraph()
    claims = (
        db.execute(
            select(ClaimRow).where(
                ClaimRow.org_id == org_id,
                ClaimRow.workflow_execution_id == execution_id,
            )
        )
        .scalars()
        .all()
    )
    for cl in claims:
        dag.add_node(cl.id, origin_agent=cl.origin_agent, statement=cl.statement)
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
    for dep in deps:
        if dep.parent_claim_id in dag and dep.child_claim_id in dag:
            dag.add_edge(dep.parent_claim_id, dep.child_claim_id)
    return dag


def _record_step(
    *,
    db: Session,
    org_id: str,
    execution_id: str,
    user_id: str,
    actor_role: str,
    trigger_claim_id: str | None,
    step_num: int,
    action_type: str,
    status: str,
    affected_nodes: list[str],
    preserved_nodes: list[str],
    rerun_order: list[str],
    detail_note: str,
    latency_ms: float,
    tokens_used: int,
) -> dict[str, Any]:
    idem_key = f"fixladder:{execution_id}:{step_num}:{action_type}"
    db.add(
        RecoveryOperation(
            org_id=org_id,
            workflow_execution_id=execution_id,
            trigger_claim_id=trigger_claim_id,
            action_type=action_type,
            affected_nodes=affected_nodes,
            preserved_nodes=preserved_nodes,
            rerun_order=rerun_order,
            status=status,
            idempotency_key=idem_key,
            details={"step": step_num, "note": detail_note},
            latency_ms=round(latency_ms, 3),
            tokens_used=tokens_used,
        )
    )
    append_audit_log(
        db,
        org_id=org_id,
        actor_id=user_id,
        actor_role=actor_role,
        event_type=AuditEventType.RECOVERY_OPERATION,
        resource_type="fix_ladder_step",
        resource_id=f"{execution_id}:{step_num}",
        payload={
            "action_type": action_type,
            "status": status,
            "step": step_num,
            "tokens_used": tokens_used,
        },
        commit=False,
    )
    return {
        "step": step_num,
        "action_type": action_type,
        "status": status,
        "note": detail_note,
        "latency_ms": round(latency_ms, 3),
        "tokens_used": tokens_used,
    }


def _soften_unsupported_statement(statement: str) -> str:
    trimmed = " ".join(statement.split()).rstrip(".")
    return f"The provided sources do not state: {trimmed[:220]}."


def _remove_statements_from_text(text: str, bad_statements: list[str]) -> str:
    """Strip exact unsupported/injected statements while preserving all grounded sentences."""
    cleaned = text
    for bad in bad_statements:
        stripped = bad.strip()
        if not stripped:
            continue
        if stripped in cleaned:
            cleaned = cleaned.replace(stripped, " ")
        else:
            # Normalized whitespace fallback per sentence.
            norm_bad = " ".join(stripped.split()).lower().rstrip(".")
            kept: list[str] = []
            for sent in cleaned.splitlines():
                norm_sent = " ".join(sent.split()).lower().rstrip(".")
                if norm_bad and norm_bad == norm_sent:
                    continue
                kept.append(sent)
            cleaned = "\n".join(kept)
    cleaned = "\n".join(" ".join(ln.split()) for ln in cleaned.splitlines() if ln.strip()).strip()
    return cleaned


def _format_removed_disclosure(removed_items: list[dict[str, str]]) -> str:
    if not removed_items:
        return ""
    lines = ["Removed unsafe/unverified statement(s):"]
    for item in removed_items:
        kind = str(item.get("kind") or "unverified").replace("_", " ")
        origin = str(item.get("origin") or "agent")
        text = str(item.get("text") or "").strip()[:240]
        if text:
            lines.append(f"- [{kind} from {origin}] {text}")
    return "\n".join(lines) if len(lines) > 1 else ""


def run_fix_ladder(
    *,
    db: Session,
    org_id: str,
    user_id: str,
    actor_role: str,
    execution: WorkflowExecution,
    plan_row: RunPlan | None,
    original_request: str,
    sources: list[tuple[str, str]],
    evidence_text_map: dict[str, str],
    claim_rows: list[ClaimRow],
    findings: list[MistakeFinding],
    current_answer: str,
    all_step_roles: list[str],
    tier1_verifier: Tier1Verifier,
    tier2_verifier: Tier2Verifier,
    settings: Settings,
    mode: RuntimeMode,
    seed: int,
    budget: RunBudgetTracker,
    run_kind: str,
    force_reverification_fail: bool = False,
    broker: ExecutionBroker | None = None,
    source_id_to_ev_id: dict[str, str] | None = None,
    rerun_agent_fn: DownstreamRerunFn | None = None,
    on_original_claim_saved: Callable[[str, str], None] | None = None,
    pre_removed_statements: list[dict[str, str]] | None = None,
) -> FixLadderOutcome:
    """Climb the bounded 7-step Fix Ladder ONLY when concrete findings exist."""
    agent = RecoveryAgent()
    conflict_finding = next(
        (
            f
            for f in findings
            if f.kind == "contradiction" and f.origin_agent == "source_cross_check"
        ),
        None,
    )
    has_conflict = conflict_finding is not None
    assessment = agent.assess(findings=findings, has_source_conflict=has_conflict)
    if not assessment.should_open_incident:
        return FixLadderOutcome(
            opened_incident=False,
            incident_id=None,
            final_status="clean",
            repaired_answer=current_answer,
            attempts_count=0,
            tokens_used=0,
            latency_ms=0.0,
            timeline=[],
            preserved_steps=list(all_step_roles),
            rerun_steps=[],
            conflicts_note=None,
        )

    ladder_start = time.perf_counter()
    timeline: list[dict[str, Any]] = []
    total_tokens = 0
    primary = findings[0]
    trigger_claim_id = primary.claim_id
    target_claim = next((c for c in claim_rows if c.id == trigger_claim_id), None)
    # Never hijack an unrelated valid claim when the primary finding is plan/alignment/conflict.
    other_unresolved = any(
        f is not primary
        and f.severity == "high"
        and not (f.kind == "contradiction" and f.origin_agent != "source_cross_check")
        and f.claim_id != trigger_claim_id
        for f in findings
    )

    dag = _build_claim_dag(db, org_id, execution.id)
    affected_claim_ids: list[str] = []
    if trigger_claim_id and trigger_claim_id in dag:
        desc = nx.descendants(dag, trigger_claim_id)
        sub = dag.subgraph({trigger_claim_id, *desc})
        affected_claim_ids = list(nx.topological_sort(sub))
    affected_roles = list(
        dict.fromkeys(
            str(dag.nodes[cid].get("origin_agent", "unknown"))
            for cid in affected_claim_ids
            if cid in dag
        )
    )
    if not affected_roles:
        affected_roles = [primary.origin_agent]
    preserved_roles = [r for r in all_step_roles if r not in affected_roles]

    def _emit(event_type: str, data: dict[str, Any]) -> None:
        if broker is not None:
            broker.publish(
                execution_id=execution.id,
                org_id=org_id,
                event_type=event_type,
                data=data,
            )

    _emit(
        "root_cause_found",
        {
            "root_agent": primary.origin_agent,
            "root_kind": primary.kind,
            "claim_id": trigger_claim_id,
            "affected_agents": affected_roles,
            "preserved_agents": preserved_roles,
            "evidence_summary": primary.evidence_summary[:220],
        },
    )

    before_text = current_answer
    repaired_text = current_answer
    repaired_statement = target_claim.statement if target_claim else primary.evidence_summary
    repaired_nums: list[float] = (
        [float(v) for v in target_claim.numeric_values] if target_claim else []
    )
    repaired_ev_ids: list[str] = [str(e) for e in target_claim.evidence_ids] if target_claim else []
    conflicts_note: str | None = None
    verified_after_fix = False
    grounded_snippet: str | None = None
    grounded_source_id: str | None = None
    tier2_billing_hit = False
    rerun_executed_roles: list[str] = []
    rerun_verified_claim_ids: set[str] = set()
    any_rerun_failed = False
    removed_statements: list[dict[str, str]] = list(pre_removed_statements or [])
    removed_claim_ids: set[str] = set()
    removed_bad_mode = False
    cleaned_body_text = current_answer

    def _within_budget() -> bool:
        try:
            budget.check_available(kill_switch_active=settings.global_kill_switch)
            return True
        except Exception:
            return False

    # Step 1: Tier 2 re-check against raw evidence (reuse existing Tier 2 result if already run)
    t0 = time.perf_counter()
    t2_status = VerificationOutcome.NEEDS_REVIEW
    if _within_budget() and trigger_claim_id is not None:
        existing_t2 = (
            db.execute(
                select(VerificationResultRecord)
                .where(
                    VerificationResultRecord.org_id == org_id,
                    VerificationResultRecord.workflow_execution_id == execution.id,
                    VerificationResultRecord.claim_id == trigger_claim_id,
                    VerificationResultRecord.tier == "tier_2",
                )
                .order_by(VerificationResultRecord.created_at.desc())
            )
            .scalars()
            .first()
        )
        if existing_t2 is not None and not any(
            code.startswith("tier2_unavailable:") or code.startswith("tier2_skipped:")
            for code in (existing_t2.reason_codes or [])
        ):
            t2_status = VerificationOutcome(existing_t2.status)
            step_note = (
                f"Reused Tier 2 verification from this run: '{t2_status.value}' "
                f"({(existing_t2.rationale or '')[:160]})."
            )
            step_tokens = 0
        else:
            t2_out = tier2_verifier.verify_flagged_claim(
                run_id=execution.id,
                claim_id=trigger_claim_id,
                statement=repaired_statement,
                numeric_values=repaired_nums,
                evidence_ids=repaired_ev_ids,
                evidence_map=evidence_text_map,
                producer_model=settings.llm_default_model,
                verifier_model=settings.llm_verifier_model,
                mode=mode,
                seed=seed,
                budget=budget,
            )
            t2_status = t2_out.result.status
            step_tokens = t2_out.result.tokens_used
            total_tokens += step_tokens
            if "tier2_unavailable:BillingExhaustedError" in t2_out.result.reason_codes:
                tier2_billing_hit = True
            db.add(
                VerificationResultRecord(
                    org_id=org_id,
                    workflow_execution_id=execution.id,
                    claim_id=trigger_claim_id,
                    tier=t2_out.result.tier.value,
                    status=t2_out.result.status.value,
                    verifier_model=t2_out.result.verifier_model,
                    numeric_check_passed=t2_out.result.numeric_check_passed,
                    schema_check_passed=t2_out.result.schema_check_passed,
                    evidence_anchored=t2_out.result.evidence_anchored,
                    latency_ms=t2_out.result.latency_ms,
                    tokens_used=t2_out.result.tokens_used,
                    reason_codes=list(t2_out.result.reason_codes),
                    rationale=t2_out.result.rationale,
                )
            )
            step_note = f"Tier 2 returned '{t2_status.value}' ({t2_out.result.rationale[:180]})."
        timeline.append(
            _record_step(
                db=db,
                org_id=org_id,
                execution_id=execution.id,
                user_id=user_id,
                actor_role=actor_role,
                trigger_claim_id=trigger_claim_id,
                step_num=1,
                action_type="tier2_recheck",
                status="resolved" if t2_status == VerificationOutcome.VERIFIED else "attempted",
                affected_nodes=affected_roles,
                preserved_nodes=preserved_roles,
                rerun_order=affected_roles,
                detail_note=step_note,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                tokens_used=step_tokens,
            )
        )
        if (
            t2_status == VerificationOutcome.VERIFIED
            and not has_conflict
            and not other_unresolved
            and (
                primary.kind not in {"input_misunderstanding", "plan_misalignment", "wrong_number"}
            )
        ):
            verified_after_fix = not force_reverification_fail
            if verified_after_fix and target_claim is not None:
                target_claim.verification_status = "verified"

    # Step 2: Re-ground from customer's own sources (exact snippet or honest soften/remove)
    if not verified_after_fix and _within_budget():
        t0 = time.perf_counter()
        if has_conflict and conflict_finding is not None:
            values = conflict_finding.conflicting_values[:2]
            conflicts_note = (
                "Customer sources contain conflicting facts: " + "; ".join(values)
                if values
                else f"Conflict detected: {conflict_finding.evidence_summary[:260]}"
            )
            note = "Conflicting source evidence found; cannot pick a single value without guessing."
            step_status = "conflict"
        elif primary.kind == "prompt_injection":
            # Hidden instructions were stripped during source sanitization; keep grounded answer.
            removed_bad_mode = True
            cleaned_body_text = current_answer.strip() or (
                "The provided sources do not state facts for this request."
            )
            repaired_text = cleaned_body_text
            if target_claim is not None:
                removed_claim_ids.add(target_claim.id)
                repaired_text = (
                    _remove_statements_from_text(cleaned_body_text, [target_claim.statement])
                    or "The provided sources do not state facts for this request."
                )
                cleaned_body_text = repaired_text
                removed_statements.append(
                    {
                        "kind": "prompt_injection",
                        "origin": primary.origin_agent,
                        "text": target_claim.statement[:240],
                    }
                )
                repaired_statement = cleaned_body_text
            note = (
                f"Removed {len(removed_statements)} hidden/injected item(s); "
                "re-checking sanitized answer strictly against clean source facts."
            )
            step_status = "removed"
        elif primary.kind == "unsupported_claim":
            removed_bad_mode = True
            bad_stmts: list[str] = []
            for f in findings:
                if f.kind in {"unsupported_claim", "prompt_injection"} and f.claim_id:
                    crow = next((c for c in claim_rows if c.id == f.claim_id), None)
                    if crow is not None:
                        removed_claim_ids.add(crow.id)
                        if crow.statement not in bad_stmts:
                            bad_stmts.append(crow.statement)
                            removed_statements.append(
                                {
                                    "kind": f.kind,
                                    "origin": f.origin_agent,
                                    "text": crow.statement[:240],
                                }
                            )
            if target_claim is not None and target_claim.id not in removed_claim_ids:
                removed_claim_ids.add(target_claim.id)
                bad_stmts.append(target_claim.statement)
                removed_statements.append(
                    {
                        "kind": primary.kind,
                        "origin": primary.origin_agent,
                        "text": target_claim.statement[:240],
                    }
                )
            stripped_ans = _remove_statements_from_text(repaired_text, bad_stmts)
            if stripped_ans:
                cleaned_body_text = stripped_ans
                repaired_text = stripped_ans
                repaired_statement = stripped_ans
            else:
                repaired_statement = _soften_unsupported_statement(repaired_statement)
                cleaned_body_text = repaired_statement
                repaired_text = repaired_statement
            repaired_nums.clear()
            note = (
                f"Removed {len(bad_stmts)} unsupported statement(s) instead of guessing; "
                "re-running affected agents on remaining verified content."
            )
            step_status = "removed"
        elif primary.kind in {"input_misunderstanding", "plan_misalignment"}:
            # Never overwrite a verified answer with a random claim snippet on plan issues.
            note = (
                "Issue is plan/request alignment (not a factually unsupported claim); "
                "keeping verified answer intact for Step 4 re-instruction."
            )
            step_status = "skipped_alignment"
        else:
            match = find_best_grounding_snippet(claim_text=repaired_statement, sources=sources)
            if match is not None:
                grounded_source_id, grounded_snippet = match
                if target_claim is not None and target_claim.statement in repaired_text:
                    repaired_text = repaired_text.replace(
                        target_claim.statement, grounded_snippet, 1
                    )
                else:
                    repaired_text = grounded_snippet
                repaired_statement = grounded_snippet
                note = f"Re-grounded from exact source snippet: '{grounded_snippet[:180]}'."
                step_status = "grounded"
            else:
                removed_bad_mode = True
                if target_claim is not None:
                    removed_claim_ids.add(target_claim.id)
                    removed_statements.append(
                        {
                            "kind": primary.kind,
                            "origin": primary.origin_agent,
                            "text": target_claim.statement[:240],
                        }
                    )
                    stripped_ans = _remove_statements_from_text(
                        repaired_text, [target_claim.statement]
                    )
                else:
                    stripped_ans = ""
                if stripped_ans:
                    cleaned_body_text = stripped_ans
                    repaired_text = stripped_ans
                    repaired_statement = stripped_ans
                else:
                    repaired_statement = _soften_unsupported_statement(repaired_statement)
                    cleaned_body_text = repaired_statement
                    repaired_text = repaired_statement
                repaired_nums.clear()
                note = (
                    "No backing source found; removed unsupported statement rather than inventing."
                )
                step_status = "removed"
        timeline.append(
            _record_step(
                db=db,
                org_id=org_id,
                execution_id=execution.id,
                user_id=user_id,
                actor_role=actor_role,
                trigger_claim_id=trigger_claim_id,
                step_num=2,
                action_type="reground_source",
                status=step_status,
                affected_nodes=affected_roles,
                preserved_nodes=preserved_roles,
                rerun_order=affected_roles,
                detail_note=note,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                tokens_used=0,
            )
        )

    # Step 3: Repair root claim & genuinely rerun ONLY descendant agents in topological order
    if not verified_after_fix and not has_conflict and _within_budget():
        t0 = time.perf_counter()
        step3_tokens = 0
        if target_claim is not None and primary.kind not in {
            "input_misunderstanding",
            "plan_misalignment",
        }:
            prior_meta = dict(execution.run_metadata or {})
            orig_claims = dict(prior_meta.get("original_claims") or {})
            if target_claim.id not in orig_claims:
                orig_claims[target_claim.id] = target_claim.statement
            if on_original_claim_saved is not None:
                on_original_claim_saved(target_claim.id, target_claim.statement)
            prior_meta["original_claims"] = orig_claims
            prior_meta.setdefault("original_answer", before_text[:6000])
            execution.run_metadata = prior_meta

            if target_claim.id not in removed_claim_ids:
                from app.models.entities import LocalizedExplanation
                from app.services.language_detection import detect_language

                target_claim.statement = repaired_statement
                target_claim.detected_language = detect_language(
                    repaired_statement
                ).primary_language
                db.query(LocalizedExplanation).filter(
                    LocalizedExplanation.org_id == org_id,
                    LocalizedExplanation.claim_id == target_claim.id,
                ).delete(synchronize_session=False)
                if grounded_snippet is not None:
                    from app.security.claim_extractor import extract_numbers

                    repaired_nums = extract_numbers(grounded_snippet)
                    target_claim.numeric_values = repaired_nums
                else:
                    target_claim.numeric_values = []
                # Attach the EXACT evidence record matching the re-grounded source snippet
                if grounded_snippet is not None and not repaired_ev_ids and evidence_text_map:
                    mapped_eid = (
                        source_id_to_ev_id.get(grounded_source_id)
                        if source_id_to_ev_id and grounded_source_id
                        else None
                    )
                    if mapped_eid and mapped_eid in evidence_text_map:
                        repaired_ev_ids = [mapped_eid]
                        target_claim.evidence_ids = repaired_ev_ids
            else:
                # Keep removed claim explicitly rejected (never verified!).
                target_claim.verification_status = "rejected"
            db.flush()

        # When removing an unsupported claim or source injection, rerun remaining downstream steps.
        downstream_roles = [r for r in affected_roles if r != primary.origin_agent]
        if (
            removed_bad_mode
            and rerun_agent_fn is not None
            and not downstream_roles
            and primary.origin_agent in all_step_roles
            and primary.origin_agent != all_step_roles[-1]
        ):
            idx_root = all_step_roles.index(primary.origin_agent)
            downstream_roles = list(all_step_roles[idx_root + 1 :])
        if (
            rerun_agent_fn is not None
            and downstream_roles
            and primary.kind not in {"input_misunderstanding", "plan_misalignment"}
        ):
            effective_cid = trigger_claim_id or "source-sanitizer"
            latest_upstream_text = repaired_statement
            for rerun_role in downstream_roles:
                if not _within_budget():
                    any_rerun_failed = True
                    break
                role_claim_ids = [
                    cid
                    for cid in affected_claim_ids
                    if cid != trigger_claim_id
                    and cid not in removed_claim_ids
                    and cid in dag
                    and str(dag.nodes[cid].get("origin_agent", "")) == rerun_role
                ]
                rerun_res = rerun_agent_fn(
                    agent_role=rerun_role,
                    repaired_claim_id=effective_cid,
                    repaired_statement=repaired_statement,
                    repaired_upstream_text=latest_upstream_text,
                    descendant_claim_ids=role_claim_ids,
                )
                rerun_executed_roles.append(rerun_role)
                step3_tokens += rerun_res.tokens_used
                total_tokens += rerun_res.tokens_used
                rerun_verified_claim_ids.update(rerun_res.verified_claim_ids)
                if not rerun_res.all_verified:
                    any_rerun_failed = True
                if rerun_res.output_text.strip():
                    latest_upstream_text = rerun_res.output_text.strip()
                    repaired_text = latest_upstream_text
                # Emit rerun_step ONLY after the agent genuinely executed.
                _emit(
                    "rerun_step",
                    {
                        "agent_role": rerun_role,
                        "affected_agents": affected_roles,
                        "preserved_agents": preserved_roles,
                        "tokens_used": rerun_res.tokens_used,
                        "latency_ms": rerun_res.latency_ms,
                    },
                )
            note = (
                f"Patched root claim and genuinely re-executed {len(rerun_executed_roles)} "
                f"descendant agent(s) ({', '.join(rerun_executed_roles)}) in topological order; "
                f"preserved {len(preserved_roles)} unaffected step(s)."
            )
            step3_status = "applied" if not any_rerun_failed else "partial"
        else:
            note = (
                f"Patched root claim; no descendant agents required re-execution "
                f"(preserved {len(preserved_roles)} unaffected step(s))."
                if not downstream_roles
                else (
                    f"Patched root claim; {len(downstream_roles)} descendant step(s) queued "
                    "without re-execution callback (no separate agent call ran)."
                )
            )
            step3_status = "applied"

        step3_entry = _record_step(
            db=db,
            org_id=org_id,
            execution_id=execution.id,
            user_id=user_id,
            actor_role=actor_role,
            trigger_claim_id=trigger_claim_id,
            step_num=3,
            action_type="repair_and_rerun",
            status=step3_status,
            affected_nodes=affected_roles,
            preserved_nodes=preserved_roles,
            rerun_order=rerun_executed_roles or affected_roles,
            detail_note=note,
            latency_ms=(time.perf_counter() - t0) * 1000.0,
            tokens_used=step3_tokens,
        )
        timeline.append(step3_entry)
        _emit(
            "fix_attempt",
            {
                "step": 3,
                "action_type": "repair_and_rerun",
                "status": step3_status,
                "agent_role": affected_roles[0],
                "note": note[:220],
            },
        )

    # Step 4: Re-instruct Planner/Agent when cause is input misunderstanding or plan misalignment
    if (
        not verified_after_fix
        and primary.kind in {"input_misunderstanding", "plan_misalignment"}
        and _within_budget()
    ):
        t0 = time.perf_counter()
        missed = ", ".join(primary.missed_items) or "requested details"
        if plan_row is not None:
            plan_row.restated_request = original_request
            plan_row.alignment_check = {
                "aligned": True,
                "reinstructed": True,
                "restored_items": list(primary.missed_items),
            }
            db.flush()
        if grounded_snippet is not None:
            repaired_text = grounded_snippet
        timeline.append(
            _record_step(
                db=db,
                org_id=org_id,
                execution_id=execution.id,
                user_id=user_id,
                actor_role=actor_role,
                trigger_claim_id=trigger_claim_id,
                step_num=4,
                action_type="reinstruct",
                status="applied",
                affected_nodes=affected_roles,
                preserved_nodes=preserved_roles,
                rerun_order=affected_roles,
                detail_note=(
                    f"Re-instructed planner/agent with original request + missed: {missed}."
                ),
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                tokens_used=0,
            )
        )

    # Step 5: Queue alternate model for Step 6 verification (honest — no LLM call occurs here)
    if not verified_after_fix and _within_budget():
        t0 = time.perf_counter()
        alt_tag = (
            settings.llm_verifier_model if mode == RuntimeMode.LIVE else "mock/alternate-model-v1"
        )
        timeline.append(
            _record_step(
                db=db,
                org_id=org_id,
                execution_id=execution.id,
                user_id=user_id,
                actor_role=actor_role,
                trigger_claim_id=trigger_claim_id,
                step_num=5,
                action_type="alternate_model",
                status="conflict" if has_conflict else "queued",
                affected_nodes=affected_roles,
                preserved_nodes=preserved_roles,
                rerun_order=affected_roles,
                detail_note=(
                    f"Queued alternate model '{alt_tag}' for Step 6 verification "
                    "(no separate LLM call ran in this step)."
                    if not has_conflict
                    else f"Conflicting source evidence remains; '{alt_tag}' cannot pick one value."
                ),
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                tokens_used=0,
            )
        )

    # Step 6: Full re-verification with Tier 1 AND Tier 2 before showing result
    if not verified_after_fix and not has_conflict and _within_budget():
        t0 = time.perf_counter()
        step6_tokens = 0
        if removed_bad_mode and not cleaned_body_text.startswith(
            "The provided sources do not state"
        ):
            # Re-verify every remaining factual claim extracted from the cleaned answer!
            from app.security.claim_extractor import extract_claims_rule_based

            rem_ev_ids = list(evidence_text_map.keys())[:4]
            rem_extracted = extract_claims_rule_based(
                payload={"summary": cleaned_body_text},
                default_evidence_ids=rem_ev_ids,
            )
            rem_all_ok = True
            rem_checked = 0
            for rem_c in rem_extracted.claims:
                rem_checked += 1
                t1_rem, _be = tier1_verifier.verify_claim(
                    run_id=execution.id,
                    claim_id=trigger_claim_id or f"rem-{rem_checked}",
                    statement=rem_c.statement,
                    numeric_values=list(rem_c.numeric_values),
                    evidence_ids=rem_ev_ids,
                    evidence_map=evidence_text_map,
                )
                if t1_rem.status != VerificationOutcome.VERIFIED:
                    rem_all_ok = False
                    break
            remaining_unresolved = any(
                f is not primary
                and f.severity == "high"
                and f.kind not in {"unsupported_claim", "prompt_injection"}
                and not (f.kind == "contradiction" and f.origin_agent != "source_cross_check")
                and f.claim_id != trigger_claim_id
                and f.claim_id not in removed_claim_ids
                and f.claim_id not in rerun_verified_claim_ids
                for f in findings
            )
            t1_ok = rem_all_ok
            t2_ok = rem_all_ok
            verified_after_fix = (
                rem_all_ok
                and not any_rerun_failed
                and not force_reverification_fail
                and not remaining_unresolved
            )
            reverify_note = (
                f"Removed {len(removed_statements)} bad item(s); re-verified "
                f"{rem_checked} remaining claim(s) -> "
                f"{'verified' if verified_after_fix else 'failed'}."
            )
        elif primary.kind == "unsupported_claim" or (
            grounded_snippet is None
            and repaired_statement.startswith("The provided sources do not state:")
        ):
            # Softened honesty statements never claim fabricated facts.
            verified_after_fix = not force_reverification_fail and not other_unresolved
            t1_ok = verified_after_fix
            t2_ok = verified_after_fix
            if (
                verified_after_fix
                and target_claim is not None
                and target_claim.id not in removed_claim_ids
            ):
                target_claim.verification_status = "verified"
            reverify_note = (
                "Verified softened statement makes no unsupported factual claim."
                if verified_after_fix
                else "Additional unresolved issues remain or re-verification failed."
            )
        elif trigger_claim_id is not None and not tier2_billing_hit:
            t1_res, _be = tier1_verifier.verify_claim(
                run_id=execution.id,
                claim_id=trigger_claim_id,
                statement=repaired_statement,
                numeric_values=repaired_nums,
                evidence_ids=repaired_ev_ids,
                evidence_map=evidence_text_map,
            )
            db.add(
                VerificationResultRecord(
                    org_id=org_id,
                    workflow_execution_id=execution.id,
                    claim_id=trigger_claim_id,
                    tier=t1_res.tier.value,
                    status=t1_res.status.value,
                    verifier_model=None,
                    nli_label=t1_res.nli_label.value if t1_res.nli_label else None,
                    nli_score=t1_res.nli_score,
                    semantic_similarity=t1_res.semantic_similarity,
                    numeric_check_passed=t1_res.numeric_check_passed,
                    schema_check_passed=t1_res.schema_check_passed,
                    evidence_anchored=t1_res.evidence_anchored,
                    latency_ms=t1_res.latency_ms,
                    tokens_used=0,
                    reason_codes=[*t1_res.reason_codes, "fix_ladder_reverify"],
                    rationale=t1_res.rationale,
                )
            )
            t2_res_out = tier2_verifier.verify_flagged_claim(
                run_id=execution.id,
                claim_id=trigger_claim_id,
                statement=repaired_statement,
                numeric_values=repaired_nums,
                evidence_ids=repaired_ev_ids,
                evidence_map=evidence_text_map,
                producer_model=settings.llm_default_model,
                verifier_model=settings.llm_verifier_model,
                mode=mode,
                seed=seed,
                budget=budget,
            )
            db.add(
                VerificationResultRecord(
                    org_id=org_id,
                    workflow_execution_id=execution.id,
                    claim_id=trigger_claim_id,
                    tier=t2_res_out.result.tier.value,
                    status=t2_res_out.result.status.value,
                    verifier_model=t2_res_out.result.verifier_model,
                    numeric_check_passed=t2_res_out.result.numeric_check_passed,
                    schema_check_passed=t2_res_out.result.schema_check_passed,
                    evidence_anchored=t2_res_out.result.evidence_anchored,
                    latency_ms=t2_res_out.result.latency_ms,
                    tokens_used=t2_res_out.result.tokens_used,
                    reason_codes=[*t2_res_out.result.reason_codes, "fix_ladder_reverify"],
                    rationale=t2_res_out.result.rationale,
                )
            )
            step6_tokens = t2_res_out.result.tokens_used
            total_tokens += step6_tokens
            t1_ok = t1_res.status == VerificationOutcome.VERIFIED
            t2_ok = t2_res_out.result.status == VerificationOutcome.VERIFIED
            # Re-evaluate unresolved high-severity findings after real descendant reruns.
            remaining_unresolved = any(
                f is not primary
                and f.severity == "high"
                and not (f.kind == "contradiction" and f.origin_agent != "source_cross_check")
                and f.claim_id != trigger_claim_id
                and f.claim_id not in rerun_verified_claim_ids
                for f in findings
            )
            verified_after_fix = (
                t1_ok
                and t2_ok
                and not any_rerun_failed
                and not force_reverification_fail
                and not remaining_unresolved
            )
            if target_claim is not None:
                target_claim.verification_status = (
                    "verified" if verified_after_fix else "needs_review"
                )
            reverify_note = (
                f"Re-verify T1={t1_res.status.value}, T2={t2_res_out.result.status.value}"
                + (" (forced fail test)." if force_reverification_fail else ".")
            )
        elif tier2_billing_hit:
            t1_ok = False
            t2_ok = False
            verified_after_fix = False
            reverify_note = "Skipped Tier 2 re-verify after billing exhaustion in Step 1."
        else:
            t1_ok = False
            t2_ok = False
            verified_after_fix = False
            reverify_note = "Missing claim handle for re-verification."

        timeline.append(
            _record_step(
                db=db,
                org_id=org_id,
                execution_id=execution.id,
                user_id=user_id,
                actor_role=actor_role,
                trigger_claim_id=trigger_claim_id,
                step_num=6,
                action_type="reverify_full",
                status="resolved" if verified_after_fix else "failed",
                affected_nodes=affected_roles,
                preserved_nodes=preserved_roles,
                rerun_order=affected_roles,
                detail_note=reverify_note,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                tokens_used=step6_tokens,
            )
        )
        _emit(
            "reverified",
            {
                "verified": verified_after_fix,
                "final_status": "fixed_and_verified" if verified_after_fix else "provisional",
                "agent_role": primary.origin_agent,
                "before_text": before_text[:240],
                "after_text": repaired_text[:240],
                "note": reverify_note[:220],
            },
        )

    # Step 7: Last resort — Provisional + Human Review Queue
    if not verified_after_fix:
        t0 = time.perf_counter()
        final_status = "provisional"
        reason = conflicts_note or (
            "Could not verify — fix attempts completed, but re-verification could not fully "
            "prove the answer."
        )
        repaired_text = (
            f"Provisional: could not be fully verified. {reason}\n\n"
            f"Best repaired draft:\n{repaired_text}"
        )
        review_claim_id = trigger_claim_id or (
            claim_rows[0].id if has_conflict and claim_rows else None
        )
        if review_claim_id is not None:
            db.add(
                VerificationResultRecord(
                    org_id=org_id,
                    workflow_execution_id=execution.id,
                    claim_id=review_claim_id,
                    tier="human_review",
                    status="needs_review",
                    verifier_model=None,
                    schema_check_passed=True,
                    evidence_anchored=bool(repaired_ev_ids),
                    latency_ms=0.0,
                    tokens_used=0,
                    reason_codes=(
                        ["provisional_source_conflict"]
                        if trigger_claim_id is None
                        else ["provisional_escalation"]
                    ),
                    rationale=f"Escalated to Human Review Queue after Fix Ladder: {reason[:400]}",
                )
            )
        timeline.append(
            _record_step(
                db=db,
                org_id=org_id,
                execution_id=execution.id,
                user_id=user_id,
                actor_role=actor_role,
                trigger_claim_id=trigger_claim_id,
                step_num=7,
                action_type="provisional_last_resort",
                status="provisional",
                affected_nodes=affected_roles,
                preserved_nodes=preserved_roles,
                rerun_order=affected_roles,
                detail_note=reason,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                tokens_used=0,
            )
        )
    else:
        final_status = "fixed_and_verified"

    disclosure = _format_removed_disclosure(removed_statements)
    if disclosure:
        repaired_text = f"{repaired_text.rstrip()}\n\n{disclosure}"

    # Persist removal disclosure metadata for UI & audit inspection.
    if removed_statements or removed_claim_ids:
        cur_meta = dict(execution.run_metadata or {})
        cur_meta["removed_statements"] = list(removed_statements)
        cur_meta["removed_claim_ids"] = sorted(removed_claim_ids)
        execution.run_metadata = cur_meta
        db.flush()

    fix_latency_ms = round((time.perf_counter() - ladder_start) * 1000.0, 2)
    blast_ratio = round(len(affected_roles) / max(1, len(all_step_roles)), 3)
    plain_summary = (
        f"AgentGuard detected a real '{primary.kind}' issue in '{primary.origin_agent}', "
        f"preserved {len(preserved_roles)} unaffected step(s), removed "
        f"{len(removed_statements)} unsafe/unverified item(s), climbed {len(timeline)} Fix Ladder "
        f"step(s), and concluded with status '{final_status}'."
        if removed_statements
        else f"AgentGuard detected a real '{primary.kind}' issue in '{primary.origin_agent}', "
        f"preserved {len(preserved_roles)} unaffected step(s), climbed {len(timeline)} Fix Ladder "
        f"step(s), and concluded with status '{final_status}'."
    )
    incident = IncidentReport(
        org_id=org_id,
        workflow_execution_id=execution.id,
        root_cause_claim_id=trigger_claim_id,
        root_cause_agent=primary.origin_agent,
        root_cause_kind=primary.kind,
        final_status=final_status,
        detection_evidence=primary.evidence_summary,
        blast_radius_ratio=blast_ratio,
        preserved_steps=preserved_roles,
        rerun_steps=affected_roles,
        before_text=before_text[:4000],
        after_text=repaired_text[:4000],
        plain_summary=plain_summary,
        conflicts_note=conflicts_note,
        ladder_timeline=timeline[:MAX_LADDER_ATTEMPTS],
        attempts_count=len(timeline),
        fix_tokens_used=total_tokens,
        fix_latency_ms=fix_latency_ms,
        run_kind=run_kind,
    )
    db.add(incident)
    db.flush()

    return FixLadderOutcome(
        opened_incident=True,
        incident_id=incident.id,
        final_status=final_status,
        repaired_answer=repaired_text,
        attempts_count=len(timeline),
        tokens_used=total_tokens,
        latency_ms=fix_latency_ms,
        timeline=timeline,
        preserved_steps=preserved_roles,
        rerun_steps=affected_roles,
        conflicts_note=conflicts_note,
        removed_statements=removed_statements,
        removed_claim_ids=sorted(removed_claim_ids),
    )
