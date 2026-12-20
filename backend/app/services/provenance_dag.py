"""Claim Provenance DAG (NetworkX + PostgreSQL) and Node Trust Score computation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import networkx as nx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import RuntimeMode
from app.models.entities import (
    Agent,
    AgentExecution,
    Claim,
    ClaimDependency,
    EvidenceRecord,
    VerificationResultRecord,
    WorkflowExecution,
)
from app.schemas.core import VerificationOutcome
from app.security.claim_extractor import extract_claims
from app.services.tier1_verifier import Tier1Verifier

# Documented Node Trust Score parameters (see docs/metrics.md).
TRUST_ALPHA_0 = 3.0
TRUST_BETA_0 = 1.0
TRUST_W_REJECTED = 2.5
TRUST_W_UNCERTAIN = 0.75
TRUST_W_INJECTION = 3.0
QUARANTINE_TRUST_THRESHOLD = 0.45


def compute_node_trust_score(
    *,
    verified_count: int,
    rejected_count: int,
    uncertain_count: int,
    injection_count: int,
) -> tuple[float, bool, str | None]:
    """Compute Beta-Laplace smoothed Node Trust Score (`beta_laplace_v1`)."""
    num = TRUST_ALPHA_0 + max(0, verified_count)
    den = (
        TRUST_ALPHA_0
        + TRUST_BETA_0
        + max(0, verified_count)
        + (TRUST_W_REJECTED * max(0, rejected_count))
        + (TRUST_W_UNCERTAIN * max(0, uncertain_count))
        + (TRUST_W_INJECTION * max(0, injection_count))
    )
    score = max(0.0, min(1.0, num / den))
    reasons: list[str] = []
    if injection_count >= 1:
        reasons.append(f"{injection_count} prompt-injection finding(s)")
    if rejected_count >= 2:
        reasons.append(f"{rejected_count} rejected claims")
    if score < QUARANTINE_TRUST_THRESHOLD:
        reasons.append(f"trust score {score:.2f} below {QUARANTINE_TRUST_THRESHOLD:.2f}")
    quarantined = bool(reasons)
    return round(score, 4), quarantined, ("; ".join(reasons) if reasons else None)


class CycleDetectedError(ValueError):
    """Raised when adding a dependency edge would create a cycle in the Claim DAG."""


def build_nx_dag(
    claims: list[Claim],
    dependencies: list[ClaimDependency],
) -> nx.DiGraph[str]:
    """Construct a NetworkX DiGraph from persisted Claim and ClaimDependency rows."""
    graph: nx.DiGraph[str] = nx.DiGraph()
    for claim in claims:
        graph.add_node(
            claim.id,
            origin_agent=claim.origin_agent,
            statement=claim.statement,
            claim_type=claim.claim_type,
            status=claim.verification_status,
            evidence_ids=list(claim.evidence_ids),
            extracted_at=claim.extracted_at.isoformat(),
        )
    for dep in dependencies:
        if dep.parent_claim_id == dep.child_claim_id:
            raise CycleDetectedError(f"Self-cycle detected on claim '{dep.parent_claim_id}'.")
        graph.add_edge(
            dep.parent_claim_id,
            dep.child_claim_id,
            dependency_type=dep.dependency_type,
        )
    if not nx.is_directed_acyclic_graph(graph):
        cycle = nx.find_cycle(graph, orientation="original")
        raise CycleDetectedError(f"Cycle detected in Claim Provenance DAG: {cycle}")
    return graph


def safe_add_edge(graph: nx.DiGraph[str], parent_id: str, child_id: str) -> None:
    """Add parent -> child edge only if it preserves the DAG acyclicity invariant."""
    if parent_id == child_id:
        raise CycleDetectedError(f"Self-cycle blocked on '{parent_id}'.")
    graph.add_edge(parent_id, child_id)
    if not nx.is_directed_acyclic_graph(graph):
        graph.remove_edge(parent_id, child_id)
        raise CycleDetectedError(f"Edge '{parent_id}->{child_id}' would introduce a cycle.")


def get_downstream_impact(
    graph: nx.DiGraph[str],
    root_claim_id: str,
) -> tuple[list[str], list[str], list[str]]:
    """Return (descendant_claim_ids, affected_agents, safe_topological_rerun_order)."""
    if root_claim_id not in graph:
        return [], [], []
    descendants = sorted(nx.descendants(graph, root_claim_id))
    affected_set = {root_claim_id, *descendants}
    subgraph = graph.subgraph(affected_set)
    topo_order = list(nx.topological_sort(subgraph))
    affected_agents: list[str] = []
    for cid in topo_order:
        agent = str(graph.nodes[cid].get("origin_agent", ""))
        if agent and agent not in affected_agents:
            affected_agents.append(agent)
    return descendants, affected_agents, topo_order


@dataclass(frozen=True)
class ProvenanceAnalysisSummary:
    """Summary returned after extracting claims, building DAG, and running Tier 1."""

    execution_id: str
    claims_created: int
    edges_created: int
    cycle_detected: bool
    tier1_avg_latency_ms: float
    exceeds_50ms_target: bool
    ml_backend: str
    counts_by_status: dict[str, int]
    agent_trust_scores: dict[str, dict[str, Any]]


def _upsert_agent_trust(
    db: Session,
    *,
    org_id: str,
    agent_name: str,
    score: float,
    quarantined: bool,
    quarantine_reason: str | None,
) -> None:
    agent = db.execute(
        select(Agent).where(Agent.org_id == org_id, Agent.name == agent_name)
    ).scalar_one_or_none()
    if agent is None:
        agent = Agent(
            org_id=org_id,
            name=agent_name,
            role=agent_name,
            trust_score=score,
            scoring_method="beta_laplace_v1",
            quarantined=quarantined,
            quarantine_reason=quarantine_reason,
        )
        db.add(agent)
    else:
        agent.trust_score = score
        agent.scoring_method = "beta_laplace_v1"
        agent.quarantined = quarantined
        agent.quarantine_reason = quarantine_reason


def build_and_verify_provenance_dag(
    db: Session,
    *,
    execution: WorkflowExecution,
    tier1: Tier1Verifier,
) -> ProvenanceAnalysisSummary:
    """Extract atomic claims from real execution steps, persist DAG, and run Tier 1."""
    # Clear prior derived analysis rows for idempotent re-analysis of the same execution.
    old_verifs = (
        db.execute(
            select(VerificationResultRecord).where(
                VerificationResultRecord.workflow_execution_id == execution.id,
                VerificationResultRecord.org_id == execution.org_id,
            )
        )
        .scalars()
        .all()
    )
    for ov in old_verifs:
        db.delete(ov)
    old_deps = (
        db.execute(
            select(ClaimDependency).where(
                ClaimDependency.workflow_execution_id == execution.id,
                ClaimDependency.org_id == execution.org_id,
            )
        )
        .scalars()
        .all()
    )
    for od in old_deps:
        db.delete(od)
    old_claims = (
        db.execute(
            select(Claim).where(
                Claim.workflow_execution_id == execution.id,
                Claim.org_id == execution.org_id,
            )
        )
        .scalars()
        .all()
    )
    for oc in old_claims:
        db.delete(oc)
    db.flush()

    evidence_rows = list(
        db.execute(
            select(EvidenceRecord).where(
                EvidenceRecord.workflow_execution_id == execution.id,
                EvidenceRecord.org_id == execution.org_id,
            )
        )
        .scalars()
        .all()
    )
    # Index evidence snippets by logical ev-* IDs derived from source_id AND DB row ID.
    evidence_map: dict[str, str] = {}
    for ev in evidence_rows:
        evidence_map[ev.id] = ev.snippet
        if ev.source_id.startswith("financial_data_api:"):
            entity_key = ev.source_id.split(":", 1)[1]
            evidence_map[f"ev-fin-{entity_key}"] = ev.snippet
        else:
            evidence_map[f"ev-{ev.source_id}"] = ev.snippet

    steps = list(
        db.execute(
            select(AgentExecution)
            .where(
                AgentExecution.workflow_execution_id == execution.id,
                AgentExecution.org_id == execution.org_id,
            )
            .order_by(AgentExecution.hop_index.asc())
        )
        .scalars()
        .all()
    )

    graph: nx.DiGraph[str] = nx.DiGraph()
    created_claims: list[Claim] = []
    created_deps: list[ClaimDependency] = []
    claims_by_agent: dict[str, list[Claim]] = {}
    latencies: list[float] = []
    counts_by_status: dict[str, int] = {o.value: 0 for o in VerificationOutcome}
    agent_stats: dict[str, dict[str, int]] = {}
    ml_backend_seen = "rules"

    for step in steps:
        default_evs: list[str] = []
        if step.agent_role == "report":
            default_evs = [str(e) for e in step.output_summary.get("cited_evidence_ids", [])]
        elif step.agent_role == "verification":
            checked_raw = step.output_summary.get("checked_claims", [])
            if isinstance(checked_raw, list):
                union_evs: set[str] = set()
                for item in checked_raw:
                    if isinstance(item, dict):
                        union_evs.update(str(e) for e in item.get("evidence_ids", []))
                default_evs = sorted(union_evs)
            # Re-verify substantive factual claims only; skip meta-count sentences.
            if not step.output_summary.get("claims") and isinstance(checked_raw, list):
                claims_payload: dict[str, Any] = {
                    "claims": [
                        {
                            "statement": str(item.get("claim_statement", "")),
                            "claim_type": "factual",
                            "numeric_values": [],
                            "entities": [],
                            "evidence_ids": [str(e) for e in item.get("evidence_ids", [])],
                        }
                        for item in checked_raw
                        if isinstance(item, dict) and str(item.get("claim_statement", "")).strip()
                    ]
                }
                extraction = extract_claims(
                    payload=claims_payload,
                    origin_agent=step.agent_role,
                    seed=execution.seed,
                    mode=RuntimeMode.MOCK,
                    model="mock/rule-extractor",
                    default_evidence_ids=default_evs,
                )
            else:
                extraction = extract_claims(
                    payload=dict(step.output_summary),
                    origin_agent=step.agent_role,
                    seed=execution.seed,
                    mode=RuntimeMode.MOCK,
                    model="mock/rule-extractor",
                    default_evidence_ids=default_evs,
                )
        else:
            extraction = extract_claims(
                payload=dict(step.output_summary),
                origin_agent=step.agent_role,
                seed=execution.seed,
                mode=RuntimeMode.MOCK,  # Claim extraction inside Tier 1 analysis stays zero-LLM
                model="mock/rule-extractor",
                default_evidence_ids=default_evs,
            )
        step_claims: list[Claim] = []

        # Incorporate report executive_summary sentences anchored to cited_evidence_ids.
        items = list(extraction.claims)
        if not items and step.agent_role == "report":
            summary_text = str(step.output_summary.get("executive_summary", ""))
            if summary_text:
                items_fallback = extract_claims(
                    payload={"summary": summary_text},
                    origin_agent=step.agent_role,
                    seed=execution.seed,
                    mode=RuntimeMode.MOCK,
                    model="mock/rule-extractor",
                    default_evidence_ids=default_evs,
                )
                items.extend(items_fallback.claims)

        for item in items:
            claim_row = Claim(
                org_id=execution.org_id,
                workflow_execution_id=execution.id,
                agent_execution_id=step.id,
                origin_agent=step.agent_role,
                statement=item.statement,
                claim_type=item.claim_type.value,
                numeric_values=list(item.numeric_values),
                entities=list(item.entities),
                evidence_ids=list(item.evidence_ids),
                verification_status="pending",
                extracted_at=datetime.now(UTC),
            )
            db.add(claim_row)
            db.flush()
            graph.add_node(claim_row.id, origin_agent=claim_row.origin_agent)

            verif, backend_used = tier1.verify_claim(
                run_id=execution.id,
                claim_id=claim_row.id,
                statement=claim_row.statement,
                numeric_values=[float(n) for n in claim_row.numeric_values],
                evidence_ids=[str(e) for e in claim_row.evidence_ids],
                evidence_map=evidence_map,
            )
            if backend_used == "hf_cpu":
                ml_backend_seen = "hf_cpu"
            elif ml_backend_seen != "hf_cpu":
                ml_backend_seen = backend_used

            claim_row.verification_status = verif.status.value
            counts_by_status[verif.status.value] = counts_by_status.get(verif.status.value, 0) + 1
            latencies.append(verif.latency_ms)

            db.add(
                VerificationResultRecord(
                    org_id=execution.org_id,
                    workflow_execution_id=execution.id,
                    claim_id=claim_row.id,
                    tier=verif.tier.value,
                    status=verif.status.value,
                    verifier_model=None,
                    nli_label=verif.nli_label.value if verif.nli_label else None,
                    nli_score=verif.nli_score,
                    semantic_similarity=verif.semantic_similarity,
                    numeric_check_passed=verif.numeric_check_passed,
                    schema_check_passed=verif.schema_check_passed,
                    evidence_anchored=verif.evidence_anchored,
                    latency_ms=verif.latency_ms,
                    tokens_used=0,
                    reason_codes=list(verif.reason_codes),
                    rationale=verif.rationale,
                    checked_at=verif.checked_at,
                )
            )

            stats = agent_stats.setdefault(step.agent_role, {"v": 0, "r": 0, "u": 0, "s": 0})
            if verif.status == VerificationOutcome.VERIFIED:
                stats["v"] += 1
            elif verif.status == VerificationOutcome.REJECTED:
                stats["r"] += 1
            else:
                stats["u"] += 1
            if any(code.startswith("injection:") for code in verif.reason_codes):
                stats["s"] += 1

            step_claims.append(claim_row)
            created_claims.append(claim_row)

        claims_by_agent[step.agent_role] = step_claims

    # Link parent -> child provenance edges across pipeline stages via shared evidence IDs
    # (or stage lineage when downstream summarizes upstream findings).
    stage_pairs = (
        ("research", "analysis"),
        ("analysis", "verification"),
        ("verification", "report"),
    )
    for parent_role, child_role in stage_pairs:
        parents = claims_by_agent.get(parent_role, [])
        children = claims_by_agent.get(child_role, [])
        for child in children:
            child_evs = set(child.evidence_ids)
            linked = False
            for parent in parents:
                if child_evs and child_evs.intersection(parent.evidence_ids):
                    safe_add_edge(graph, parent.id, child.id)
                    dep = ClaimDependency(
                        org_id=execution.org_id,
                        workflow_execution_id=execution.id,
                        parent_claim_id=parent.id,
                        child_claim_id=child.id,
                        dependency_type="evidence_lineage",
                    )
                    db.add(dep)
                    created_deps.append(dep)
                    linked = True
            if not linked and parents:
                safe_add_edge(graph, parents[0].id, child.id)
                dep = ClaimDependency(
                    org_id=execution.org_id,
                    workflow_execution_id=execution.id,
                    parent_claim_id=parents[0].id,
                    child_claim_id=child.id,
                    dependency_type="stage_lineage",
                )
                db.add(dep)
                created_deps.append(dep)

    trust_summary: dict[str, dict[str, Any]] = {}
    for role_name, st in agent_stats.items():
        score, quarantined, reason = compute_node_trust_score(
            verified_count=st["v"],
            rejected_count=st["r"],
            uncertain_count=st["u"],
            injection_count=st["s"],
        )
        _upsert_agent_trust(
            db,
            org_id=execution.org_id,
            agent_name=role_name,
            score=score,
            quarantined=quarantined,
            quarantine_reason=reason,
        )
        trust_summary[role_name] = {
            "trust_score": score,
            "quarantined": quarantined,
            "quarantine_reason": reason,
            "verified": st["v"],
            "rejected": st["r"],
            "uncertain": st["u"],
            "injections": st["s"],
        }

    db.commit()
    avg_latency = round(sum(latencies) / len(latencies), 3) if latencies else 0.0
    return ProvenanceAnalysisSummary(
        execution_id=execution.id,
        claims_created=len(created_claims),
        edges_created=len(created_deps),
        cycle_detected=not nx.is_directed_acyclic_graph(graph),
        tier1_avg_latency_ms=avg_latency,
        exceeds_50ms_target=avg_latency > 50.0,
        ml_backend=ml_backend_seen,
        counts_by_status=counts_by_status,
        agent_trust_scores=trust_summary,
    )
