"""Shared helper for recalculating customer run claim totals and protection status."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import Claim, WorkflowExecution


def recompute_run_claim_totals(
    db: Session,
    org_id: str,
    execution_id: str,
    execution: WorkflowExecution,
    meta: dict[str, Any],
) -> tuple[int, int, int, str, str | None]:
    """Recalculate claim counts and protection status from persisted claims."""
    all_claims = (
        db.execute(
            select(Claim).where(
                Claim.org_id == org_id,
                Claim.workflow_execution_id == execution_id,
            )
        )
        .scalars()
        .all()
    )
    claims_total = len(all_claims)
    claims_verified = sum(1 for c in all_claims if c.verification_status == "verified")
    claims_flagged = claims_total - claims_verified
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
    return claims_total, claims_verified, claims_flagged, protection_status, calm_message
