"""Commit Barrier blocking external write-tools until upstream claims are verified."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import Claim, RecoveryOperation
from app.schemas.core import AuditEventType
from app.services.audit import append_audit_log


@dataclass(frozen=True)
class CommitBarrierResult:
    """Outcome of attempting a gated external write-tool action."""

    allowed: bool
    deduplicated: bool
    idempotency_key: str
    tool_name: str
    blocking_claim_ids: list[str]
    message: str
    operation_id: str | None = None


def attempt_commit_write(
    db: Session,
    *,
    org_id: str,
    execution_id: str,
    actor_id: str,
    actor_role: str,
    tool_name: str,
    idempotency_key: str,
    payload: dict[str, Any],
) -> CommitBarrierResult:
    """Gate simulated external write-tools behind verified upstream claims + idempotency key."""
    import hashlib
    import json

    payload_sha = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()

    # Idempotency replay check first: never execute duplicate side effects or spoof payload.
    existing = db.execute(
        select(RecoveryOperation).where(
            RecoveryOperation.org_id == org_id,
            RecoveryOperation.workflow_execution_id == execution_id,
            RecoveryOperation.idempotency_key == idempotency_key,
            RecoveryOperation.action_type == "commit_barrier_write",
            RecoveryOperation.status == "committed",
        )
    ).scalar_one_or_none()
    if existing is not None:
        prev_tool = str(existing.details.get("tool_name") or "")
        prev_sha = str(existing.details.get("payload_sha256") or "")
        if prev_tool != tool_name or (prev_sha and prev_sha != payload_sha):
            return CommitBarrierResult(
                allowed=False,
                deduplicated=False,
                idempotency_key=idempotency_key,
                tool_name=tool_name,
                blocking_claim_ids=[],
                message=(
                    "Idempotency key conflict: key was already committed for a different "
                    "tool or payload."
                ),
            )
        return CommitBarrierResult(
            allowed=True,
            deduplicated=True,
            idempotency_key=idempotency_key,
            tool_name=tool_name,
            blocking_claim_ids=[],
            message="Idempotent replay: external write was already committed once.",
            operation_id=existing.id,
        )

    claims = list(
        db.execute(
            select(Claim).where(
                Claim.org_id == org_id,
                Claim.workflow_execution_id == execution_id,
            )
        )
        .scalars()
        .all()
    )

    if not claims:
        append_audit_log(
            db,
            org_id=org_id,
            actor_id=actor_id,
            actor_role=actor_role,
            event_type=AuditEventType.SECURITY_EVENT,
            resource_type="commit_barrier",
            resource_id=execution_id,
            payload={
                "action": "write_blocked_no_claims",
                "tool_name": tool_name,
                "idempotency_key": idempotency_key,
            },
            commit=True,
        )
        return CommitBarrierResult(
            allowed=False,
            deduplicated=False,
            idempotency_key=idempotency_key,
            tool_name=tool_name,
            blocking_claim_ids=[],
            message="Blocked by Commit Barrier: no verified upstream claims exist for this run.",
        )

    blocking = [c.id for c in claims if c.verification_status != "verified"]
    if blocking:
        append_audit_log(
            db,
            org_id=org_id,
            actor_id=actor_id,
            actor_role=actor_role,
            event_type=AuditEventType.SECURITY_EVENT,
            resource_type="commit_barrier",
            resource_id=execution_id,
            payload={
                "action": "write_blocked_unverified_claims",
                "tool_name": tool_name,
                "blocking_count": len(blocking),
                "idempotency_key": idempotency_key,
            },
            commit=True,
        )
        return CommitBarrierResult(
            allowed=False,
            deduplicated=False,
            idempotency_key=idempotency_key,
            tool_name=tool_name,
            blocking_claim_ids=blocking,
            message=(
                f"Blocked by Commit Barrier: {len(blocking)} upstream claim(s) are not verified."
            ),
        )

    op = RecoveryOperation(
        org_id=org_id,
        workflow_execution_id=execution_id,
        action_type="commit_barrier_write",
        affected_nodes=[],
        preserved_nodes=[],
        rerun_order=[],
        status="committed",
        idempotency_key=idempotency_key,
        details={
            "tool_name": tool_name,
            "simulated_external_write": True,
            "payload_keys": sorted(payload.keys()),
            "payload_sha256": payload_sha,
            "verified_claims_count": len(claims),
        },
        latency_ms=0.0,
        tokens_used=0,
    )
    db.add(op)
    db.flush()
    append_audit_log(
        db,
        org_id=org_id,
        actor_id=actor_id,
        actor_role=actor_role,
        event_type=AuditEventType.RECOVERY_OPERATION,
        resource_type="commit_barrier",
        resource_id=execution_id,
        payload={
            "action": "write_committed",
            "tool_name": tool_name,
            "idempotency_key": idempotency_key,
            "verified_claims_count": len(claims),
        },
        commit=True,
    )
    db.refresh(op)
    return CommitBarrierResult(
        allowed=True,
        deduplicated=False,
        idempotency_key=idempotency_key,
        tool_name=tool_name,
        blocking_claim_ids=[],
        message=f"All {len(claims)} upstream claim(s) verified. External write committed.",
        operation_id=op.id,
    )
