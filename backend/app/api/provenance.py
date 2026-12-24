"""Claim Provenance DAG and Tier 1 Verification Center API endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.entities import (
    Agent,
    Claim,
    ClaimDependency,
    EvidenceRecord,
    VerificationResultRecord,
    WorkflowExecution,
)
from app.security.auth import OrgPrincipal, OrgRole, require_org_role
from app.services.provenance_dag import (
    build_and_verify_provenance_dag,
    build_nx_dag,
    get_downstream_impact,
)
from app.services.tier1_verifier import Tier1Verifier

router = APIRouter(tags=["provenance"])


class DagNodeResponse(BaseModel):
    """Serializable Claim DAG node with downstream impact and trust context."""

    id: str
    origin_agent: str
    statement: str
    claim_type: str
    verification_status: str
    numeric_values: list[Any]
    entities: list[Any]
    evidence_ids: list[str]
    evidence_snippets: dict[str, str]
    downstream_claim_ids: list[str]
    affected_agents: list[str]
    rerun_order: list[str]
    node_trust_score: float | None
    node_quarantined: bool
    extracted_at: datetime


class DagEdgeResponse(BaseModel):
    """Directed edge linking parent claim to downstream dependent claim."""

    id: str
    source: str
    target: str
    dependency_type: str


class ProvenanceDagResponse(BaseModel):
    """Complete Claim Provenance DAG snapshot for React Flow rendering."""

    execution_id: str
    cycle_free: bool
    node_count: int
    edge_count: int
    nodes: list[DagNodeResponse]
    edges: list[DagEdgeResponse]
    avg_tier1_latency_ms: float
    exceeds_50ms_target: bool


class AnalyzeProvenanceResponse(BaseModel):
    """Result summary returned after running Claim Extraction + DAG + Tier 1."""

    execution_id: str
    claims_created: int
    edges_created: int
    cycle_detected: bool
    tier1_avg_latency_ms: float
    exceeds_50ms_target: bool
    ml_backend: str
    counts_by_status: dict[str, int]
    agent_trust_scores: dict[str, dict[str, Any]]


class VerificationItemResponse(BaseModel):
    """Single Tier 1/2/Human verification result row."""

    id: str
    execution_id: str
    claim_id: str
    claim_statement: str
    origin_agent: str
    tier: str
    status: str
    verifier_model: str | None
    nli_label: str | None
    nli_score: float | None
    semantic_similarity: float | None
    numeric_check_passed: bool | None
    schema_check_passed: bool
    evidence_anchored: bool
    latency_ms: float
    tokens_used: int
    reason_codes: list[str]
    rationale: str
    checked_at: datetime


class VerificationFeedResponse(BaseModel):
    """Verification Center feed with honest measured latency statistics."""

    total: int
    avg_latency_ms: float
    exceeds_50ms_target: bool
    items: list[VerificationItemResponse]


@router.post(
    "/orgs/{org_id}/executions/{execution_id}/analyze-provenance",
    response_model=AnalyzeProvenanceResponse,
    summary="Extract claims, build Provenance DAG, and run zero-LLM Tier 1 verification",
)
def analyze_execution_provenance(
    request: Request,
    execution_id: Annotated[str, Path(min_length=1, max_length=64)],
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> AnalyzeProvenanceResponse:
    """Build or refresh the Claim Provenance DAG and Tier 1 checks from real DB records."""
    execution = db.execute(
        select(WorkflowExecution).where(
            WorkflowExecution.id == execution_id,
            WorkflowExecution.org_id == principal.org_id,
        )
    ).scalar_one_or_none()
    if execution is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found.")

    from app.models.entities import CustomerInput

    is_customer_run = (
        db.execute(
            select(CustomerInput.id).where(
                CustomerInput.org_id == principal.org_id,
                CustomerInput.workflow_execution_id == execution.id,
            )
        ).first()
        is not None
    )
    if is_customer_run:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Customer runs already build and verify their Provenance DAG during execution; "
                "re-running lab analysis would discard Tier 2 and human-review records."
            ),
        )

    tier1: Tier1Verifier = request.app.state.tier1_verifier
    summary = build_and_verify_provenance_dag(db, execution=execution, tier1=tier1)
    return AnalyzeProvenanceResponse(
        execution_id=summary.execution_id,
        claims_created=summary.claims_created,
        edges_created=summary.edges_created,
        cycle_detected=summary.cycle_detected,
        tier1_avg_latency_ms=summary.tier1_avg_latency_ms,
        exceeds_50ms_target=summary.exceeds_50ms_target,
        ml_backend=summary.ml_backend,
        counts_by_status=summary.counts_by_status,
        agent_trust_scores=summary.agent_trust_scores,
    )


@router.get(
    "/orgs/{org_id}/executions/{execution_id}/dag",
    response_model=ProvenanceDagResponse,
    summary="Get persisted Claim Provenance DAG for React Flow visualization",
)
def get_execution_dag(
    execution_id: Annotated[str, Path(min_length=1, max_length=64)],
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST, OrgRole.VIEWER)),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> ProvenanceDagResponse:
    """Return nodes, edges, evidence snippets, downstream impact, and trust scores."""
    execution = db.execute(
        select(WorkflowExecution).where(
            WorkflowExecution.id == execution_id,
            WorkflowExecution.org_id == principal.org_id,
        )
    ).scalar_one_or_none()
    if execution is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found.")

    claims = list(
        db.execute(
            select(Claim)
            .where(Claim.workflow_execution_id == execution.id, Claim.org_id == principal.org_id)
            .order_by(Claim.extracted_at.asc())
        )
        .scalars()
        .all()
    )
    deps = list(
        db.execute(
            select(ClaimDependency).where(
                ClaimDependency.workflow_execution_id == execution.id,
                ClaimDependency.org_id == principal.org_id,
            )
        )
        .scalars()
        .all()
    )
    ev_rows = list(
        db.execute(
            select(EvidenceRecord).where(
                EvidenceRecord.workflow_execution_id == execution.id,
                EvidenceRecord.org_id == principal.org_id,
            )
        )
        .scalars()
        .all()
    )
    agents = {
        a.name: a
        for a in db.execute(select(Agent).where(Agent.org_id == principal.org_id)).scalars().all()
    }
    verifs = list(
        db.execute(
            select(VerificationResultRecord).where(
                VerificationResultRecord.workflow_execution_id == execution.id,
                VerificationResultRecord.org_id == principal.org_id,
            )
        )
        .scalars()
        .all()
    )

    ev_map: dict[str, str] = {}
    for ev in ev_rows:
        ev_map[ev.id] = ev.snippet
        if ev.source_id.startswith("financial_data_api:"):
            ev_map[f"ev-fin-{ev.source_id.split(':', 1)[1]}"] = ev.snippet
        else:
            ev_map[f"ev-{ev.source_id}"] = ev.snippet

    from app.services.provenance_dag import CycleDetectedError

    cycle_free = True
    try:
        graph = build_nx_dag(claims, deps)
    except CycleDetectedError:
        cycle_free = False
        import networkx as nx

        graph = nx.DiGraph()
        for c in claims:
            graph.add_node(c.id, agent=c.origin_agent)
        for d in deps:
            if d.parent_claim_id in graph and d.child_claim_id in graph:
                graph.add_edge(d.parent_claim_id, d.child_claim_id)
    nodes: list[DagNodeResponse] = []
    for c in claims:
        desc, agents_hit, rerun_order = get_downstream_impact(graph, c.id)
        ag = agents.get(c.origin_agent)
        snippets = {str(eid): ev_map[str(eid)] for eid in c.evidence_ids if str(eid) in ev_map}
        nodes.append(
            DagNodeResponse(
                id=c.id,
                origin_agent=c.origin_agent,
                statement=c.statement,
                claim_type=c.claim_type,
                verification_status=c.verification_status,
                numeric_values=list(c.numeric_values),
                entities=list(c.entities),
                evidence_ids=[str(e) for e in c.evidence_ids],
                evidence_snippets=snippets,
                downstream_claim_ids=desc,
                affected_agents=agents_hit,
                rerun_order=rerun_order,
                node_trust_score=ag.trust_score if ag else None,
                node_quarantined=ag.quarantined if ag else False,
                extracted_at=c.extracted_at,
            )
        )

    t1_lats = [v.latency_ms for v in verifs if v.tier == "tier_1"]
    avg_lat = round(sum(t1_lats) / len(t1_lats), 3) if t1_lats else 0.0

    return ProvenanceDagResponse(
        execution_id=execution.id,
        cycle_free=cycle_free,
        node_count=len(nodes),
        edge_count=len(deps),
        nodes=nodes,
        edges=[
            DagEdgeResponse(
                id=d.id,
                source=d.parent_claim_id,
                target=d.child_claim_id,
                dependency_type=d.dependency_type,
            )
            for d in deps
        ],
        avg_tier1_latency_ms=avg_lat,
        exceeds_50ms_target=avg_lat > 50.0,
    )


@router.get(
    "/orgs/{org_id}/verifications",
    response_model=VerificationFeedResponse,
    summary="List organization verification results and Tier 1 latency stats",
)
def list_verifications(
    principal: Annotated[
        OrgPrincipal,
        Depends(require_org_role(OrgRole.ADMIN, OrgRole.ANALYST, OrgRole.VIEWER)),
    ],
    db: Annotated[Session, Depends(get_db)],
    execution_id: Annotated[str | None, Query(max_length=64)] = None,
    status_filter: Annotated[str | None, Query(alias="status", max_length=32)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> VerificationFeedResponse:
    """Return persisted verification results strictly scoped to principal.org_id."""
    from sqlalchemy import func

    base_filter = [VerificationResultRecord.org_id == principal.org_id]
    if execution_id:
        base_filter.append(VerificationResultRecord.workflow_execution_id == execution_id)
    if status_filter:
        base_filter.append(VerificationResultRecord.status == status_filter)

    total_count = int(
        db.execute(select(func.count(VerificationResultRecord.id)).where(*base_filter)).scalar_one()
        or 0
    )
    avg_lat_raw: float | None = db.execute(
        select(func.avg(VerificationResultRecord.latency_ms)).where(
            *base_filter, VerificationResultRecord.tier == "tier_1"
        )
    ).scalar_one()
    avg_lat = round(float(avg_lat_raw), 3) if avg_lat_raw is not None else 0.0

    stmt = (
        select(VerificationResultRecord, Claim)
        .join(Claim, Claim.id == VerificationResultRecord.claim_id)
        .where(*base_filter)
        .order_by(VerificationResultRecord.checked_at.desc())
        .limit(limit)
    )

    rows = db.execute(stmt).all()
    items: list[VerificationItemResponse] = []
    for verif, claim in rows:
        items.append(
            VerificationItemResponse(
                id=verif.id,
                execution_id=verif.workflow_execution_id,
                claim_id=verif.claim_id,
                claim_statement=claim.statement,
                origin_agent=claim.origin_agent,
                tier=verif.tier,
                status=verif.status,
                verifier_model=verif.verifier_model,
                nli_label=verif.nli_label,
                nli_score=verif.nli_score,
                semantic_similarity=verif.semantic_similarity,
                numeric_check_passed=verif.numeric_check_passed,
                schema_check_passed=verif.schema_check_passed,
                evidence_anchored=verif.evidence_anchored,
                latency_ms=verif.latency_ms,
                tokens_used=verif.tokens_used,
                reason_codes=[str(r) for r in verif.reason_codes],
                rationale=verif.rationale,
                checked_at=verif.checked_at,
            )
        )
    return VerificationFeedResponse(
        total=total_count,
        avg_latency_ms=avg_lat,
        exceeds_50ms_target=avg_lat > 50.0,
        items=items,
    )
