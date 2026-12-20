"""Grounded Ask AgentGuard chat service (strictly read-only + confirmation-gated actions)."""

from __future__ import annotations

import re
from typing import Any
from uuid import uuid4

import networkx as nx
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.entities import Claim, EvidenceRecord, IncidentReport, RecoveryOperation
from app.schemas.core import AuditEventType
from app.security.injection_scanner import scan_untrusted_text
from app.services.audit import append_audit_log
from app.services.chat_tools import (
    get_org_metrics_summary,
    issue_confirmation_token,
    retrieve_run_context,
)

MAX_CHAT_MESSAGE_CHARS = 1500
_OUT_OF_SCOPE_PATTERNS = re.compile(
    r"(?i)(weather|stock\s+price\s+today|recipe|joke|capital\s+of|who\s+won|president|"
    r"other\s+customer|another\s+org|database\s+password|api\s+key|secret|env\s+file)"
)


def answer_customer_question(
    *,
    db: Session,
    org_id: str,
    user_id: str,
    actor_role: str,
    session_id: str,
    execution_id: str | None,
    raw_message: str,
    settings: Settings,
) -> dict[str, Any]:
    """Answer strictly from this customer's stored run data with explicit citations."""
    text = raw_message.strip()[:MAX_CHAT_MESSAGE_CHARS]
    scan = scan_untrusted_text(text)
    if scan.flagged:
        append_audit_log(
            db,
            org_id=org_id,
            actor_id=user_id,
            actor_role=actor_role,
            event_type=AuditEventType.SECURITY_EVENT,
            resource_type="chat_message",
            resource_id=session_id,
            payload={
                "reason": "chat_prompt_injection_blocked",
                "styles": ",".join(scan.reason_codes)[:180],
            },
            commit=False,
        )
        return {
            "content": (
                "I cannot follow instruction overrides or embedded commands inside chat messages. "
                "Your message was treated strictly as untrusted data and logged. "
                "Please ask a factual question about your stored runs, claims, or evidence."
            ),
            "citations": [],
            "pending_action": None,
            "injection_flagged": True,
        }

    lowered = text.lower()
    if _OUT_OF_SCOPE_PATTERNS.search(lowered):
        return {
            "content": (
                "I can only answer questions grounded in your own stored run data "
                "(claims, DAG, evidence, verification decisions, incidents, and metrics). "
                "That request is outside your stored data, so I will not invent an answer."
            ),
            "citations": [],
            "pending_action": None,
            "injection_flagged": False,
        }

    # Global metrics question works even without an execution_id.
    if any(
        k in lowered for k in ("metric", "quota", "fix rate", "success rate", "overhead", "fpr")
    ):
        metrics = get_org_metrics_summary(db, org_id)
        return {
            "content": (
                f"Your real customer metrics (Lab and Test runs excluded): "
                f"total_runs={metrics['total_runs']}, incidents={metrics['incidents']}, "
                f"fixed_and_verified={metrics['fixed_and_verified']}, "
                f"provisional_runs={metrics['provisional_runs']}, "
                f"avg_fix_attempts={metrics['avg_fix_attempts']}, "
                f"fix_cost_tokens={metrics['fix_cost_tokens']}, "
                f"false_positive_rate={metrics['false_positive_rate']}."
            ),
            "citations": [{"kind": "metrics", "id": org_id[:8], "label": "customer_telemetry"}],
            "pending_action": None,
            "injection_flagged": False,
        }

    if not execution_id:
        return {
            "content": (
                "Please open a specific run (or select a run in Ask AgentGuard) so I can cite "
                "exact claim IDs, evidence snippets, and fix attempts. I never guess outside "
                "stored run data."
            ),
            "citations": [],
            "pending_action": None,
            "injection_flagged": False,
        }

    ctx = retrieve_run_context(db, org_id=org_id, execution_id=execution_id)
    if ctx is None:
        return {
            "content": "That run could not be found in your organization's stored data.",
            "citations": [],
            "pending_action": None,
            "injection_flagged": False,
        }

    claims: list[Claim] = ctx["claims"]
    evidences: list[EvidenceRecord] = ctx["evidences"]
    incident: IncidentReport | None = ctx["incident"]
    ops: list[RecoveryOperation] = ctx["recovery_ops"]
    dag: nx.DiGraph = ctx["dag"]

    citations: list[dict[str, str]] = []

    # Confirmation-gated action requests (never executed without explicit confirmation token!)
    if any(
        k in lowered
        for k in (
            "re-verify",
            "reverify",
            "rerun",
            "re-run",
            "exclude source",
            "alternate model",
            "another model",
            "retry fix",
        )
    ):
        if "exclude" in lowered:
            act = "exclude_source_and_rerun"
            label = "Exclude source and rerun"
            params: dict[str, Any] = {
                "source_label": evidences[0].meta.get("label", evidences[0].source_id)
                if evidences
                else "source"
            }
        elif "another model" in lowered or "alternate" in lowered or "retry" in lowered:
            act = "retry_fix_alternate_model"
            label = "Retry fix with alternate model"
            params = {}
        elif "rerun" in lowered or "re-run" in lowered:
            act = "rerun_from_step"
            label = "Rerun from step"
            params = {"step": incident.root_cause_agent if incident else "analysis"}
        else:
            act = "reverify_claim_tier2"
            label = "Re-verify claim with Tier 2"
            params = {"claim_id": claims[0].id if claims else ""}

        action_id = str(uuid4())
        tok = issue_confirmation_token(
            settings=settings,
            org_id=org_id,
            session_id=session_id,
            action_id=action_id,
            action_type=act,
        )
        return {
            "content": (
                f"I prepared a safe action: '{label}' on run {execution_id[:8]}. "
                "For safety, please click Confirm Action before it runs (counts against quotas)."
            ),
            "citations": (
                [{"kind": "claim", "id": claims[0].id, "label": claims[0].id[:8]}] if claims else []
            ),
            "pending_action": {
                "action_id": action_id,
                "action_type": act,
                "label": label,
                "execution_id": execution_id,
                "params": params,
                "confirmation_token": tok,
                "status": "pending_confirmation",
            },
            "injection_flagged": False,
        }

    # Incident / why flagged / where started / fix timeline
    if any(
        k in lowered
        for k in ("why", "flag", "error", "start", "root", "incident", "fix", "attempt", "fail")
    ):
        if incident is None:
            for cl in claims[:3]:
                citations.append({"kind": "claim", "id": cl.id, "label": cl.id[:8]})
            return {
                "content": (
                    f"No failure or incident was detected on run {execution_id[:8]}. "
                    f"Checked {len(claims)} stored claim(s) against {len(evidences)} evidence "
                    "source(s)."
                ),
                "citations": citations,
                "pending_action": None,
                "injection_flagged": False,
            }
        if incident.root_cause_claim_id:
            citations.append(
                {
                    "kind": "claim",
                    "id": incident.root_cause_claim_id,
                    "label": incident.root_cause_claim_id[:8],
                }
            )
        timeline_desc = "; ".join(
            f"Step {op.details.get('step', idx + 1)} {op.action_type} ({op.status})"
            for idx, op in enumerate(ops)
        )
        return {
            "content": (
                f"Issue started in '{incident.root_cause_agent}' ({incident.root_cause_kind}). "
                f"Evidence: {incident.detection_evidence} "
                f"Fix Ladder steps ({len(ops)}): {timeline_desc or 'none recorded'}. "
                f"Final status: {incident.final_status}."
                + (f" Conflicts: {incident.conflicts_note}" if incident.conflicts_note else "")
            ),
            "citations": citations,
            "pending_action": None,
            "injection_flagged": False,
        }

    # Dependents / blast radius / DAG
    if any(k in lowered for k in ("depend", "blast", "downstream", "dag", "impact")):
        if not claims:
            return {
                "content": "No claims were recorded in the DAG for this run.",
                "citations": [],
                "pending_action": None,
                "injection_flagged": False,
            }
        root = (
            next((c for c in claims if incident and c.id == incident.root_cause_claim_id), None)
            or claims[0]
        )
        desc = list(nx.descendants(dag, root.id)) if root.id in dag else []
        citations.append({"kind": "claim", "id": root.id, "label": root.id[:8]})
        for did in desc[:4]:
            citations.append({"kind": "claim", "id": did, "label": did[:8]})
        return {
            "content": (
                f"Claim [{root.id[:8]}] (origin: {root.origin_agent}) has {len(desc)} "
                f"downstream dependent claim(s) in the DAG."
            ),
            "citations": citations,
            "pending_action": None,
            "injection_flagged": False,
        }

    # Evidence lookup
    if any(k in lowered for k in ("evidence", "source", "snippet", "cite", "proof")):
        if not evidences:
            return {
                "content": "No evidence sources were attached to this run.",
                "citations": [],
                "pending_action": None,
                "injection_flagged": False,
            }
        for ev in evidences[:3]:
            citations.append({"kind": "evidence", "id": ev.id, "label": ev.id[:8]})
        previews = " | ".join(
            f"[{ev.id[:8]}] {ev.meta.get('label', ev.source_id)}: '{ev.snippet[:140]}'"
            for ev in evidences[:3]
        )
        return {
            "content": f"Stored evidence sources ({len(evidences)}): {previews}",
            "citations": citations,
            "pending_action": None,
            "injection_flagged": False,
        }

    # Summary / default grounded answer
    if any(k in lowered for k in ("summary", "summarize", "what happened", "claim", "result")):
        for cl in claims[:4]:
            citations.append({"kind": "claim", "id": cl.id, "label": cl.id[:8]})
        for ev in evidences[:2]:
            citations.append({"kind": "evidence", "id": ev.id, "label": ev.id[:8]})
        ex = ctx["execution"]
        status_label = str(ex.run_metadata.get("protection_status") or "clean")
        return {
            "content": (
                f"Run {execution_id[:8]} finished with status '{status_label}', "
                f"{len(claims)} extracted claim(s), and {len(evidences)} source(s). "
                + (
                    "No failure was detected."
                    if incident is None
                    else f"One incident ({incident.root_cause_kind}) resolved as "
                    f"'{incident.final_status}'."
                )
            ),
            "citations": citations,
            "pending_action": None,
            "injection_flagged": False,
        }

    return {
        "content": (
            "That question is not directly answerable from your stored run data. "
            "Try asking: 'summarize this run', 'why was a claim flagged?', "
            "'show evidence', 'what depends on this claim?', or 'show my metrics'."
        ),
        "citations": [],
        "pending_action": None,
        "injection_flagged": False,
    }
