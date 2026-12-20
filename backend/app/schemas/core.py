"""Core domain Pydantic v2 schemas for AgentGuard.

All untrusted text fields derived from agents, tools, or users are NFKC-normalized
and bounded to mitigate homoglyph tricks and oversized payload abuse.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.core.config import RuntimeMode

SHA256_PATTERN = r"^[a-f0-9]{64}$"
GENESIS_HASH = "0" * 64
MAX_METADATA_ITEMS = 25
MAX_ID_LIST_ITEMS = 200


def _normalize_nfkc(value: str) -> str:
    return unicodedata.normalize("NFKC", value)


NormalizedStr = Annotated[str, AfterValidator(_normalize_nfkc)]
ScalarValue = str | int | float | bool | None


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid4())


def _validate_safe_metadata(value: dict[str, ScalarValue]) -> dict[str, ScalarValue]:
    if len(value) > MAX_METADATA_ITEMS:
        raise ValueError(f"metadata must contain at most {MAX_METADATA_ITEMS} entries.")
    for key, val in value.items():
        if len(key) > 64:
            raise ValueError("metadata keys must be at most 64 characters.")
        if isinstance(val, str) and len(val) > 512:
            raise ValueError("metadata string values must be at most 512 characters.")
    return value


class TopologyType(StrEnum):
    """Supported multi-agent communication topologies."""

    LINEAR = "linear"
    STAR = "star"
    MESH = "mesh"


class DefenseMode(StrEnum):
    """Execution defense strategy compared across identical seeds."""

    UNPROTECTED = "unprotected"
    MAJORITY_VOTE_3X = "majority_vote_3x"
    AGENTGUARD = "agentguard"


class FaultType(StrEnum):
    """Deterministic adversarial faults injected by the test harness."""

    NUMERIC_DRIFT = "numeric_drift"
    FACTUAL_DRIFT = "factual_drift"
    CONTRADICTORY_CLAIM = "contradictory_claim"
    MISSING_EVIDENCE = "missing_evidence"
    POISONED_TOOL_PAYLOAD = "poisoned_tool_payload"
    SYCOPHANTIC_BYZANTINE_PEER = "sycophantic_byzantine_peer"
    FORCED_CRITIQUE_DEADLOCK = "forced_critique_deadlock"
    INCONSISTENT_AGENT_OUTPUT = "inconsistent_agent_output"


class ClaimType(StrEnum):
    """Atomic claim category extracted from inter-agent messages."""

    FACTUAL = "factual"
    NUMERIC = "numeric"
    CAUSAL = "causal"
    RECOMMENDATION = "recommendation"
    CITATION = "citation"
    OTHER = "other"


class EvidenceSourceType(StrEnum):
    """Origin classification for an evidence pointer."""

    TOOL_OUTPUT = "tool_output"
    RETRIEVED_DOCUMENT = "retrieved_document"
    USER_INPUT = "user_input"
    VERIFIED_FACT = "verified_fact"


class VerificationStatus(StrEnum):
    """Outcome of verifying an atomic claim."""

    PENDING = "pending"
    VERIFIED = "verified"
    REJECTED = "rejected"
    NEEDS_REVIEW = "needs_review"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class VerificationOutcome(StrEnum):
    """Final decision produced by a verification tier."""

    VERIFIED = "verified"
    REJECTED = "rejected"
    NEEDS_REVIEW = "needs_review"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class VerificationTier(StrEnum):
    """Verification stage that produced a decision."""

    TIER_1 = "tier_1"
    TIER_2 = "tier_2"
    HUMAN_REVIEW = "human_review"


class NliLabel(StrEnum):
    """Natural language inference relation between evidence and claim."""

    ENTAILMENT = "entailment"
    NEUTRAL = "neutral"
    CONTRADICTION = "contradiction"


class AuditEventType(StrEnum):
    """Auditable security and platform lifecycle events."""

    AUTH_LOGIN = "auth_login"
    AUTH_FAILED = "auth_failed"
    WORKFLOW_RUN_STARTED = "workflow_run_started"
    WORKFLOW_RUN_COMPLETED = "workflow_run_completed"
    FAULT_INJECTED = "fault_injected"
    VERIFICATION_DECISION = "verification_decision"
    CIRCUIT_BREAKER_TRIGGERED = "circuit_breaker_triggered"
    RECOVERY_OPERATION = "recovery_operation"
    CONFIG_CHANGED = "config_changed"
    SECURITY_EVENT = "security_event"


class StrictModel(BaseModel):
    """Base schema rejecting unknown fields and validating assignments."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)


class Evidence(StrictModel):
    """Immutable pointer to raw evidence anchoring one or more claims."""

    evidence_id: str = Field(default_factory=_new_id, min_length=1, max_length=64)
    run_id: str = Field(min_length=1, max_length=64)
    source_type: EvidenceSourceType
    source_id: str = Field(min_length=1, max_length=128)
    uri: str | None = Field(default=None, max_length=512)
    snippet: NormalizedStr = Field(min_length=1, max_length=8000)
    raw_payload_sha256: str = Field(pattern=SHA256_PATTERN)
    captured_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, ScalarValue] = Field(default_factory=dict)

    @field_validator("metadata")
    @classmethod
    def check_metadata(cls, value: dict[str, ScalarValue]) -> dict[str, ScalarValue]:
        """Bound metadata size and entry lengths."""
        return _validate_safe_metadata(value)


class Claim(StrictModel):
    """Atomic claim tracked as a node in the Claim Provenance DAG."""

    claim_id: str = Field(default_factory=_new_id, min_length=1, max_length=64)
    run_id: str = Field(min_length=1, max_length=64)
    origin_agent: str = Field(min_length=1, max_length=64)
    statement: NormalizedStr = Field(min_length=1, max_length=2000)
    claim_type: ClaimType = ClaimType.FACTUAL
    numeric_values: list[float] = Field(default_factory=list, max_length=64)
    entities: list[NormalizedStr] = Field(default_factory=list, max_length=64)
    evidence_ids: list[str] = Field(default_factory=list, max_length=MAX_ID_LIST_ITEMS)
    parent_claim_ids: list[str] = Field(default_factory=list, max_length=MAX_ID_LIST_ITEMS)
    downstream_claim_ids: list[str] = Field(default_factory=list, max_length=MAX_ID_LIST_ITEMS)
    verification_status: VerificationStatus = VerificationStatus.PENDING
    extracted_at: datetime = Field(default_factory=_utcnow)

    @model_validator(mode="after")
    def reject_self_cycle(self) -> Claim:
        """Prevent a claim from referencing itself as parent or downstream dependent."""
        if self.claim_id in self.parent_claim_ids:
            raise ValueError("claim_id cannot appear in parent_claim_ids.")
        if self.claim_id in self.downstream_claim_ids:
            raise ValueError("claim_id cannot appear in downstream_claim_ids.")
        overlap = set(self.parent_claim_ids).intersection(self.downstream_claim_ids)
        if overlap:
            raise ValueError(
                f"Claim cannot list the same ID as both parent and downstream: {sorted(overlap)}"
            )
        return self


class Message(StrictModel):
    """Intercepted inter-agent message treated strictly as untrusted data."""

    message_id: str = Field(default_factory=_new_id, min_length=1, max_length=64)
    run_id: str = Field(min_length=1, max_length=64)
    sender: str = Field(min_length=1, max_length=64)
    recipient: str = Field(min_length=1, max_length=64)
    hop_index: int = Field(ge=0, le=100)
    content: NormalizedStr = Field(min_length=1, max_length=16_000)
    treat_as_untrusted_data: Literal[True] = True
    extracted_claim_ids: list[str] = Field(default_factory=list, max_length=MAX_ID_LIST_ITEMS)
    evidence_ids: list[str] = Field(default_factory=list, max_length=MAX_ID_LIST_ITEMS)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)
    created_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, ScalarValue] = Field(default_factory=dict)

    @field_validator("metadata")
    @classmethod
    def check_metadata(cls, value: dict[str, ScalarValue]) -> dict[str, ScalarValue]:
        """Bound metadata size and entry lengths."""
        return _validate_safe_metadata(value)


class NodeTrust(StrictModel):
    """Reputation and quarantine state for an agent node."""

    node_id: str = Field(min_length=1, max_length=64)
    agent_role: str = Field(min_length=1, max_length=64)
    trust_score: float = Field(ge=0.0, le=1.0)
    scoring_method: str = Field(
        default="beta_laplace_v1",
        min_length=1,
        max_length=64,
        description="Identifier of the documented formula used to compute trust_score.",
    )
    verified_claims_count: int = Field(default=0, ge=0)
    rejected_claims_count: int = Field(default=0, ge=0)
    needs_review_count: int = Field(default=0, ge=0)
    quarantined: bool = False
    quarantine_reason: NormalizedStr | None = Field(default=None, max_length=512)
    updated_at: datetime = Field(default_factory=_utcnow)

    @model_validator(mode="after")
    def require_quarantine_reason(self) -> NodeTrust:
        """Require a human-readable reason whenever a node is quarantined."""
        if self.quarantined and not self.quarantine_reason:
            raise ValueError("quarantine_reason is required when quarantined=True.")
        return self


class FaultSpec(StrictModel):
    """Configuration for a single simulated, isolated fault injection."""

    fault_id: str = Field(default_factory=_new_id, min_length=1, max_length=64)
    fault_type: FaultType
    target_agent: str = Field(min_length=1, max_length=64)
    target_hop: int | None = Field(default=None, ge=0, le=100)
    seed: int = Field(ge=0, le=2_147_483_647)
    intensity: float = Field(default=1.0, gt=0.0, le=1.0)
    simulated_only: Literal[True] = True
    parameters: dict[str, ScalarValue] = Field(default_factory=dict)

    @field_validator("parameters")
    @classmethod
    def check_parameters(cls, value: dict[str, ScalarValue]) -> dict[str, ScalarValue]:
        """Bound fault parameter entries."""
        return _validate_safe_metadata(value)


class RunConfig(StrictModel):
    """Deterministic configuration logged with every workflow or benchmark run."""

    run_id: str = Field(default_factory=_new_id, min_length=1, max_length=64)
    org_id: str = Field(min_length=1, max_length=64)
    mode: RuntimeMode = RuntimeMode.MOCK
    defense_mode: DefenseMode = DefenseMode.AGENTGUARD
    topology: TopologyType = TopologyType.LINEAR
    seed: int = Field(ge=0, le=2_147_483_647)
    llm_provider: str = Field(default="gemini", min_length=1, max_length=32)
    llm_model: str = Field(default="gemini/gemini-3.5-flash-lite", min_length=1, max_length=128)
    verifier_provider: str = Field(default="gemini", min_length=1, max_length=32)
    verifier_model: str = Field(
        default="gemini/gemini-3.1-flash-lite", min_length=1, max_length=128
    )
    local_only_mode: bool = True
    max_hops: int = Field(default=12, ge=1, le=100)
    max_retries: int = Field(default=2, ge=0, le=10)
    token_budget: int = Field(default=20_000, ge=100, le=500_000)
    time_limit_seconds: int = Field(default=120, ge=5, le=1800)
    faults: list[FaultSpec] = Field(default_factory=list, max_length=50)
    created_at: datetime = Field(default_factory=_utcnow)

    @model_validator(mode="after")
    def enforce_safety_constraints(self) -> RunConfig:
        """Enforce local-only privacy and independent Tier 2 verifier rules."""
        if self.local_only_mode and self.mode == RuntimeMode.LIVE:
            raise ValueError("LIVE mode is forbidden when local_only_mode=True.")
        if (
            self.mode == RuntimeMode.LIVE
            and self.defense_mode == DefenseMode.AGENTGUARD
            and self.llm_provider.lower() == self.verifier_provider.lower()
            and self.llm_model.lower() == self.verifier_model.lower()
        ):
            raise ValueError(
                "In LIVE AgentGuard mode, Tier 2 verifier must use a different "
                "model or provider than the producing agent."
            )
        return self


class VerificationResult(StrictModel):
    """Decision record produced by Tier 1, Tier 2, or human review.

    Note: model scores (nli_score, semantic_similarity) are signals only and are
    never presented as proof of truth.
    """

    verification_id: str = Field(default_factory=_new_id, min_length=1, max_length=64)
    claim_id: str = Field(min_length=1, max_length=64)
    run_id: str = Field(min_length=1, max_length=64)
    tier: VerificationTier
    status: VerificationOutcome
    verifier_model: str | None = Field(default=None, max_length=128)
    nli_label: NliLabel | None = None
    nli_score: float | None = Field(default=None, ge=0.0, le=1.0)
    semantic_similarity: float | None = Field(default=None, ge=0.0, le=1.0)
    numeric_check_passed: bool | None = None
    schema_check_passed: bool = True
    evidence_anchored: bool = False
    latency_ms: float = Field(ge=0.0, le=600_000.0)
    tokens_used: int = Field(default=0, ge=0, le=500_000)
    reason_codes: list[str] = Field(default_factory=list, max_length=25)
    rationale: NormalizedStr = Field(min_length=1, max_length=2000)
    checked_at: datetime = Field(default_factory=_utcnow)

    @model_validator(mode="after")
    def enforce_tier_invariants(self) -> VerificationResult:
        """Guarantee Tier 1 performs zero LLM calls and Tier 2 records its verifier model."""
        if self.tier == VerificationTier.TIER_1:
            if self.tokens_used != 0:
                raise ValueError("Tier 1 verification must use zero LLM tokens.")
            if self.verifier_model is not None:
                raise ValueError("Tier 1 verification must not set verifier_model.")
        if self.tier == VerificationTier.TIER_2 and not self.verifier_model:
            raise ValueError("Tier 2 verification must specify verifier_model.")
        return self


def compute_audit_hash(
    *,
    sequence_number: int,
    org_id: str,
    actor_id: str,
    actor_role: str,
    event_type: AuditEventType,
    resource_type: str,
    resource_id: str,
    payload: dict[str, Any],
    prev_hash: str,
    created_at: datetime,
) -> str:
    """Compute a deterministic SHA-256 hash over an audit record's canonical fields."""
    canonical = json.dumps(
        {
            "sequence_number": sequence_number,
            "org_id": org_id,
            "actor_id": actor_id,
            "actor_role": actor_role,
            "event_type": event_type.value,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "payload": payload,
            "prev_hash": prev_hash,
            "created_at": created_at.astimezone(UTC).isoformat(),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class AuditRecord(StrictModel):
    """Append-only, SHA-256 hash-chained audit log entry."""

    record_id: str = Field(default_factory=_new_id, min_length=1, max_length=64)
    sequence_number: int = Field(ge=0)
    org_id: str = Field(min_length=1, max_length=64)
    actor_id: str = Field(min_length=1, max_length=64)
    actor_role: str = Field(min_length=1, max_length=32)
    event_type: AuditEventType
    resource_type: str = Field(min_length=1, max_length=64)
    resource_id: str = Field(min_length=1, max_length=64)
    payload: dict[str, ScalarValue] = Field(default_factory=dict)
    prev_hash: str = Field(pattern=SHA256_PATTERN)
    record_hash: str = Field(pattern=SHA256_PATTERN)
    created_at: datetime = Field(default_factory=_utcnow)

    @field_validator("payload")
    @classmethod
    def check_payload(cls, value: dict[str, ScalarValue]) -> dict[str, ScalarValue]:
        """Bound audit payload size."""
        return _validate_safe_metadata(value)

    @model_validator(mode="after")
    def verify_record_hash(self) -> AuditRecord:
        """Verify that record_hash matches the canonical SHA-256 digest."""
        if self.sequence_number == 0 and self.prev_hash != GENESIS_HASH:
            raise ValueError("Genesis audit record (sequence_number=0) must use GENESIS_HASH.")
        expected = compute_audit_hash(
            sequence_number=self.sequence_number,
            org_id=self.org_id,
            actor_id=self.actor_id,
            actor_role=self.actor_role,
            event_type=self.event_type,
            resource_type=self.resource_type,
            resource_id=self.resource_id,
            payload=self.payload,
            prev_hash=self.prev_hash,
            created_at=self.created_at,
        )
        if self.record_hash != expected:
            raise ValueError("record_hash does not match canonical payload digest.")
        return self
