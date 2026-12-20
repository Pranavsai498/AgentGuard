"""Tests for core Pydantic v2 domain models and security invariants."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.core.config import RuntimeMode
from app.schemas import (
    GENESIS_HASH,
    AuditEventType,
    AuditRecord,
    Claim,
    ClaimType,
    DefenseMode,
    Evidence,
    EvidenceSourceType,
    FaultSpec,
    FaultType,
    Message,
    NliLabel,
    NodeTrust,
    RunConfig,
    TopologyType,
    VerificationOutcome,
    VerificationResult,
    VerificationTier,
    compute_audit_hash,
)
from app.schemas.core import ScalarValue


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_evidence_and_message_normalize_nfkc_and_forbid_extra() -> None:
    fullwidth_revenue = "\uff32\uff45\uff56\uff45\uff4e\uff55\uff45"
    fullwidth_source = "\uff33\uff4f\uff55\uff52\uff43\uff45"
    evidence = Evidence(
        run_id="run-1",
        source_type=EvidenceSourceType.TOOL_OUTPUT,
        source_id="search_tool",
        snippet=f"{fullwidth_revenue} was $42M in Q3.",
        raw_payload_sha256=_sha256("raw"),
    )
    assert evidence.snippet == "Revenue was $42M in Q3."

    msg = Message(
        run_id="run-1",
        sender="researcher",
        recipient="analyst",
        hop_index=0,
        content=f"{fullwidth_source} says 42M.",
    )
    assert msg.content == "Source says 42M."
    assert msg.treat_as_untrusted_data

    with pytest.raises(ValidationError):
        Message(
            run_id="run-1",
            sender="researcher",
            recipient="analyst",
            hop_index=0,
            content="hi",
            unexpected="boom",  # type: ignore[call-arg]
        )


def test_claim_rejects_self_cycle_and_parent_downstream_overlap() -> None:
    claim = Claim(
        claim_id="c-1",
        run_id="run-1",
        origin_agent="researcher",
        statement="Revenue grew 12% YoY.",
        claim_type=ClaimType.NUMERIC,
        numeric_values=[12.0],
        evidence_ids=["e-1"],
    )
    assert claim.claim_id == "c-1"

    with pytest.raises(ValidationError, match="parent_claim_ids"):
        Claim(
            claim_id="c-1",
            run_id="run-1",
            origin_agent="researcher",
            statement="loop",
            parent_claim_ids=["c-1"],
        )

    with pytest.raises(ValidationError, match="both parent and downstream"):
        Claim(
            claim_id="c-1",
            run_id="run-1",
            origin_agent="researcher",
            statement="overlap",
            parent_claim_ids=["c-2"],
            downstream_claim_ids=["c-2"],
        )


def test_node_trust_requires_reason_when_quarantined() -> None:
    trust = NodeTrust(node_id="analyst", agent_role="analyst", trust_score=0.92)
    assert trust.quarantined is False

    with pytest.raises(ValidationError, match="quarantine_reason"):
        NodeTrust(
            node_id="analyst",
            agent_role="analyst",
            trust_score=0.1,
            quarantined=True,
        )


def test_fault_spec_and_run_config_invariants() -> None:
    fault = FaultSpec(
        fault_type=FaultType.NUMERIC_DRIFT,
        target_agent="analyst",
        target_hop=1,
        seed=42,
        intensity=0.8,
    )
    assert fault.simulated_only

    cfg = RunConfig(
        org_id="org-1",
        mode=RuntimeMode.MOCK,
        defense_mode=DefenseMode.AGENTGUARD,
        topology=TopologyType.MESH,
        seed=42,
        faults=[fault],
    )
    assert cfg.seed == 42

    with pytest.raises(ValidationError, match="local_only_mode"):
        RunConfig(org_id="org-1", mode=RuntimeMode.LIVE, local_only_mode=True, seed=1)

    with pytest.raises(ValidationError, match="different model or provider"):
        RunConfig(
            org_id="org-1",
            mode=RuntimeMode.LIVE,
            local_only_mode=False,
            defense_mode=DefenseMode.AGENTGUARD,
            llm_provider="gemini",
            llm_model="gemini/gemini-3.5-flash-lite",
            verifier_provider="gemini",
            verifier_model="gemini/gemini-3.5-flash-lite",
            seed=1,
        )


def test_verification_result_enforces_tier_invariants() -> None:
    t1 = VerificationResult(
        claim_id="c-1",
        run_id="run-1",
        tier=VerificationTier.TIER_1,
        status=VerificationOutcome.VERIFIED,
        nli_label=NliLabel.ENTAILMENT,
        nli_score=0.94,
        semantic_similarity=0.88,
        numeric_check_passed=True,
        evidence_anchored=True,
        latency_ms=18.2,
        tokens_used=0,
        rationale="Numeric and NLI checks aligned with raw evidence snippet.",
    )
    assert t1.tokens_used == 0

    with pytest.raises(ValidationError, match="zero LLM tokens"):
        VerificationResult(
            claim_id="c-1",
            run_id="run-1",
            tier=VerificationTier.TIER_1,
            status=VerificationOutcome.VERIFIED,
            latency_ms=12.0,
            tokens_used=50,
            rationale="Invalid token usage.",
        )

    with pytest.raises(ValidationError, match="verifier_model"):
        VerificationResult(
            claim_id="c-1",
            run_id="run-1",
            tier=VerificationTier.TIER_2,
            status=VerificationOutcome.NEEDS_REVIEW,
            latency_ms=420.0,
            tokens_used=180,
            rationale="Missing verifier model.",
        )


def test_audit_record_hash_chain_and_tamper_detection() -> None:
    ts = datetime(2026, 12, 20, 5, 30, 0, tzinfo=UTC)
    payload: dict[str, ScalarValue] = {"mode": "MOCK", "seed": 42}
    digest = compute_audit_hash(
        sequence_number=0,
        org_id="org-1",
        actor_id="system",
        actor_role="admin",
        event_type=AuditEventType.WORKFLOW_RUN_STARTED,
        resource_type="run",
        resource_id="run-1",
        payload=payload,
        prev_hash=GENESIS_HASH,
        created_at=ts,
    )
    record = AuditRecord(
        sequence_number=0,
        org_id="org-1",
        actor_id="system",
        actor_role="admin",
        event_type=AuditEventType.WORKFLOW_RUN_STARTED,
        resource_type="run",
        resource_id="run-1",
        payload=payload,
        prev_hash=GENESIS_HASH,
        record_hash=digest,
        created_at=ts,
    )
    assert record.record_hash == digest

    with pytest.raises(ValidationError, match="GENESIS_HASH"):
        AuditRecord(
            sequence_number=0,
            org_id="org-1",
            actor_id="system",
            actor_role="admin",
            event_type=AuditEventType.WORKFLOW_RUN_STARTED,
            resource_type="run",
            resource_id="run-1",
            payload=payload,
            prev_hash="a" * 64,
            record_hash=digest,
            created_at=ts,
        )

    with pytest.raises(ValidationError, match="canonical payload digest"):
        AuditRecord(
            sequence_number=0,
            org_id="org-1",
            actor_id="system",
            actor_role="admin",
            event_type=AuditEventType.WORKFLOW_RUN_STARTED,
            resource_type="run",
            resource_id="run-1",
            payload={"mode": "LIVE", "seed": 42},
            prev_hash=GENESIS_HASH,
            record_hash=digest,
            created_at=ts,
        )
