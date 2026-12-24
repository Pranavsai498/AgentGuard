"""Customer telemetry strictly separated by run_kind ('customer' vs 'test' vs 'lab')."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import CustomerInput, IncidentReport, WorkflowExecution


def compute_customer_telemetry(
    db: Session,
    org_id: str,
    *,
    run_kind: str = "customer",
) -> dict[str, object]:
    """Compute honest Fix Success, Attempts, Time, Cost, Provisional, FPR, and Overhead."""
    rows = db.execute(
        select(CustomerInput, WorkflowExecution)
        .join(WorkflowExecution, WorkflowExecution.id == CustomerInput.workflow_execution_id)
        .where(
            CustomerInput.org_id == org_id,
            CustomerInput.run_kind == run_kind,
            CustomerInput.deleted_by_customer.is_(False),
        )
    ).all()
    incidents = (
        db.execute(
            select(IncidentReport)
            .join(
                CustomerInput,
                CustomerInput.workflow_execution_id == IncidentReport.workflow_execution_id,
            )
            .where(
                IncidentReport.org_id == org_id,
                IncidentReport.run_kind == run_kind,
                CustomerInput.deleted_by_customer.is_(False),
            )
        )
        .scalars()
        .all()
    )

    total_runs = len(rows)
    incident_count = len(incidents)
    fixed_verified = sum(1 for i in incidents if i.final_status == "fixed_and_verified")
    provisional_count = sum(1 for i in incidents if i.final_status == "provisional")

    fix_success_rate = round(fixed_verified / incident_count, 4) if incident_count else None
    avg_fix_attempts = (
        round(sum(i.attempts_count for i in incidents) / incident_count, 2)
        if incident_count
        else 0.0
    )
    avg_time_to_fix_ms = (
        round(sum(i.fix_latency_ms for i in incidents) / incident_count, 2)
        if incident_count
        else 0.0
    )
    total_fix_tokens = sum(i.fix_tokens_used for i in incidents)
    provisional_runs = len(
        {i.workflow_execution_id for i in incidents if i.final_status == "provisional"}
    )
    provisional_rate = round(provisional_runs / total_runs, 4) if total_runs else 0.0

    # Defense overhead from real stored runs (fix latency / total latency)
    total_lat = sum(float(ex.run_metadata.get("latency_ms") or 0.0) for _ci, ex in rows)
    defense_overhead_ratio = (
        round(sum(i.fix_latency_ms for i in incidents) / total_lat, 4) if total_lat > 0 else 0.0
    )

    # Clean runs flagged then cleared as false positives (measured honestly from DB metadata)
    clean_total = sum(
        1
        for _ci, ex in rows
        if str(ex.run_metadata.get("protection_status") or "clean") in {"clean", "verified"}
    )
    fp_flagged = sum(
        1 for _ci, ex in rows if bool(ex.run_metadata.get("false_positive_incident", False))
    )
    fpr = round(fp_flagged / clean_total, 4) if clean_total > 0 else 0.0

    return {
        "run_kind": run_kind,
        "total_runs": total_runs,
        "incidents": incident_count,
        "fixed_and_verified": fixed_verified,
        "provisional_runs": provisional_count,
        "fix_success_rate": fix_success_rate,
        "avg_fix_attempts": avg_fix_attempts,
        "avg_time_to_fix_ms": avg_time_to_fix_ms,
        "fix_cost_tokens": total_fix_tokens,
        "provisional_rate": provisional_rate,
        "false_positive_rate": fpr,
        "defense_overhead_ratio": defense_overhead_ratio,
    }
