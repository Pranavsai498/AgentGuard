"""SQLAlchemy 2.x ORM entities for AgentGuard's 15 core tables."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, JSONType, TimestampMixin, new_id, utcnow


class Organization(Base, TimestampMixin):
    """Top-level tenant boundary."""

    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    slug: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    plan: Mapped[str] = mapped_column(String(32), default="hackathon", nullable=False)
    settings: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)


class UserProfile(Base, TimestampMixin):
    """Application profile keyed by Supabase Auth user UUID."""

    __tablename__ = "user_profiles"
    __table_args__ = (
        CheckConstraint(
            "preferred_language IN ('en','te','hi','ta')",
            name="preferred_language_valid",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    preferred_language: Mapped[str] = mapped_column(
        String(8), default="en", server_default="en", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class OrganizationMember(Base, TimestampMixin):
    """Authoritative server-side RBAC membership mapping users to organizations."""

    __tablename__ = "organization_members"
    __table_args__ = (
        UniqueConstraint("org_id", "user_id", name="uq_org_members_org_user"),
        CheckConstraint("role IN ('admin','analyst','viewer','customer')", name="role_valid"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("user_profiles.id", ondelete="CASCADE"), index=True, nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)


class Agent(Base, TimestampMixin):
    """Configured agent node and its tracked trust/quarantine state."""

    __tablename__ = "agents"
    __table_args__ = (
        UniqueConstraint("org_id", "name", name="uq_agents_org_name"),
        CheckConstraint("trust_score >= 0.0 AND trust_score <= 1.0", name="trust_range"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    role: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    trust_score: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    scoring_method: Mapped[str] = mapped_column(
        String(64), default="beta_laplace_v1", nullable=False
    )
    quarantined: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    quarantine_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)


class Workflow(Base, TimestampMixin):
    """Multi-agent pipeline definition scoped to an organization."""

    __tablename__ = "workflows"
    __table_args__ = (
        UniqueConstraint("org_id", "name", name="uq_workflows_org_name"),
        CheckConstraint("topology IN ('linear','star','mesh')", name="topology_valid"),
        Index("ix_workflows_org_created", "org_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    topology: Mapped[str] = mapped_column(String(16), default="linear", nullable=False)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    created_by: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("user_profiles.id", ondelete="SET NULL"), nullable=True
    )


class WorkflowExecution(Base, TimestampMixin):
    """Single deterministic workflow run with explicit seed and budget controls."""

    __tablename__ = "workflow_executions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','running','completed','failed','aborted','quarantined')",
            name="status_valid",
        ),
        CheckConstraint("mode IN ('MOCK','LIVE')", name="mode_valid"),
        CheckConstraint(
            "defense_mode IN ('unprotected','majority_vote_3x','agentguard')",
            name="defense_mode_valid",
        ),
        CheckConstraint("topology IN ('linear','star','mesh')", name="topology_valid"),
        CheckConstraint("seed >= 0", name="seed_non_negative"),
        CheckConstraint("tokens_used >= 0", name="tokens_non_negative"),
        Index("ix_wf_exec_org_seed_mode", "org_id", "seed", "defense_mode"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workflow_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("workflows.id", ondelete="CASCADE"), index=True, nullable=False
    )
    initiated_by: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("user_profiles.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    mode: Mapped[str] = mapped_column(String(8), default="MOCK", nullable=False)
    defense_mode: Mapped[str] = mapped_column(String(24), default="agentguard", nullable=False)
    topology: Mapped[str] = mapped_column(String(16), default="linear", nullable=False)
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    local_only_mode: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    max_hops: Mapped[int] = mapped_column(Integer, default=12, nullable=False)
    max_retries: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    token_budget: Mapped[int] = mapped_column(Integer, default=20_000, nullable=False)
    time_limit_seconds: Mapped[int] = mapped_column(Integer, default=120, nullable=False)
    tokens_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    run_metadata: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)


class AgentExecution(Base, TimestampMixin):
    """Per-hop agent step execution with idempotency tracking."""

    __tablename__ = "agent_executions"
    __table_args__ = (
        UniqueConstraint("workflow_execution_id", "idempotency_key", name="uq_agent_exec_idem"),
        CheckConstraint("hop_index >= 0", name="hop_non_negative"),
        CheckConstraint("attempt_number >= 1", name="attempt_positive"),
        CheckConstraint("tokens_used >= 0", name="tokens_non_negative"),
        CheckConstraint("latency_ms >= 0.0", name="latency_non_negative"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workflow_execution_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("workflow_executions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    agent_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("agents.id", ondelete="SET NULL"), index=True, nullable=True
    )
    agent_role: Mapped[str] = mapped_column(String(64), nullable=False)
    hop_index: Mapped[int] = mapped_column(Integer, nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    input_summary: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    output_summary: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    tokens_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    is_cached: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class EvidenceRecord(Base):
    """Immutable raw evidence pointer anchored by SHA-256 payload digest."""

    __tablename__ = "evidence_records"
    __table_args__ = (Index("ix_evidence_exec_sha", "workflow_execution_id", "raw_payload_sha256"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workflow_execution_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("workflow_executions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_id: Mapped[str] = mapped_column(String(128), nullable=False)
    uri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    snippet: Mapped[str] = mapped_column(Text, nullable=False)
    raw_payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", JSONType, default=dict, nullable=False)
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class Claim(Base, TimestampMixin):
    """Atomic claim node inside the persisted Claim Provenance DAG."""

    __tablename__ = "claims"
    __table_args__ = (
        CheckConstraint(
            "verification_status IN "
            "('pending','verified','rejected','needs_review','insufficient_evidence')",
            name="status_valid",
        ),
        Index("ix_claims_exec_status", "workflow_execution_id", "verification_status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workflow_execution_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("workflow_executions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    agent_execution_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("agent_executions.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    origin_agent: Mapped[str] = mapped_column(String(64), nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    detected_language: Mapped[str] = mapped_column(
        String(8), default="en", server_default="en", nullable=False
    )
    claim_type: Mapped[str] = mapped_column(String(24), default="factual", nullable=False)
    numeric_values: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    entities: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    evidence_ids: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    extracted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class ClaimDependency(Base):
    """Directed edge in the Claim Provenance DAG with DB-level self-cycle block."""

    __tablename__ = "claim_dependencies"
    __table_args__ = (
        UniqueConstraint("parent_claim_id", "child_claim_id", name="uq_claim_dep_edge"),
        CheckConstraint("parent_claim_id <> child_claim_id", name="no_self_cycle"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workflow_execution_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("workflow_executions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    parent_claim_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("claims.id", ondelete="CASCADE"), index=True, nullable=False
    )
    child_claim_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("claims.id", ondelete="CASCADE"), index=True, nullable=False
    )
    dependency_type: Mapped[str] = mapped_column(String(32), default="derived_from", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class VerificationResultRecord(Base):
    """Persisted Tier 1, Tier 2, or human-review verification decision."""

    __tablename__ = "verification_results"
    __table_args__ = (
        CheckConstraint("tier IN ('tier_1','tier_2','human_review')", name="tier_valid"),
        CheckConstraint(
            "status IN ('verified','rejected','needs_review','insufficient_evidence')",
            name="status_valid",
        ),
        CheckConstraint("latency_ms >= 0.0", name="latency_non_negative"),
        CheckConstraint("tokens_used >= 0", name="tokens_non_negative"),
        CheckConstraint(
            "tier <> 'tier_1' OR (tokens_used = 0 AND verifier_model IS NULL)",
            name="tier1_zero_llm",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workflow_execution_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("workflow_executions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    claim_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("claims.id", ondelete="CASCADE"), index=True, nullable=False
    )
    tier: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    verifier_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    nli_label: Mapped[str | None] = mapped_column(String(24), nullable=True)
    nli_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    semantic_similarity: Mapped[float | None] = mapped_column(Float, nullable=True)
    numeric_check_passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    schema_check_passed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    evidence_anchored: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    latency_ms: Mapped[float] = mapped_column(Float, nullable=False)
    tokens_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reason_codes: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("user_profiles.id", ondelete="SET NULL"), nullable=True
    )
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class InjectedFault(Base):
    """Simulated, isolated adversarial fault scheduled or applied in a run."""

    __tablename__ = "injected_faults"
    __table_args__ = (
        CheckConstraint("intensity > 0.0 AND intensity <= 1.0", name="intensity_range"),
        CheckConstraint("simulated_only = true", name="simulated_only"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workflow_execution_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("workflow_executions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    fault_type: Mapped[str] = mapped_column(String(48), nullable=False)
    target_agent: Mapped[str] = mapped_column(String(64), nullable=False)
    target_hop: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    intensity: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    simulated_only: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    applied: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class RecoveryOperation(Base, TimestampMixin):
    """Surgical rollback, quarantine, or circuit-breaker recovery history record."""

    __tablename__ = "recovery_operations"
    __table_args__ = (
        UniqueConstraint("workflow_execution_id", "idempotency_key", name="uq_recovery_idem"),
        CheckConstraint("latency_ms >= 0.0", name="latency_non_negative"),
        CheckConstraint("tokens_used >= 0", name="tokens_non_negative"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workflow_execution_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("workflow_executions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    trigger_claim_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("claims.id", ondelete="SET NULL"), index=True, nullable=True
    )
    action_type: Mapped[str] = mapped_column(String(32), nullable=False)
    affected_nodes: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    preserved_nodes: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    rerun_order: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    tokens_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class TelemetryMetric(Base):
    """Measured telemetry sample tied to a real stored workflow execution."""

    __tablename__ = "telemetry_metrics"
    __table_args__ = (
        Index("ix_telemetry_org_metric_mode", "org_id", "metric_name", "defense_mode"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workflow_execution_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("workflow_executions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    metric_name: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_value: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    defense_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    dimensions: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class AuditLog(Base):
    """Append-only, SHA-256 hash-chained audit record scoped per organization."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        UniqueConstraint("org_id", "sequence_number", name="uq_audit_org_seq"),
        CheckConstraint("sequence_number >= 0", name="seq_non_negative"),
        Index("ix_audit_org_event_time", "org_id", "event_type", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    record_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class CustomerInput(Base, TimestampMixin):
    """Untrusted customer task, pasted sources, URL fetches, and uploaded file metadata."""

    __tablename__ = "customer_inputs"
    __table_args__ = (
        CheckConstraint("protection_level IN ('standard','strict')", name="protection_valid"),
        CheckConstraint("run_kind IN ('customer','test')", name="run_kind_valid"),
        Index("ix_customer_inputs_org_created", "org_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workflow_execution_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("workflow_executions.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    created_by: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("user_profiles.id", ondelete="SET NULL"), nullable=True
    )
    run_kind: Mapped[str] = mapped_column(String(16), default="customer", nullable=False)
    task_text: Mapped[str] = mapped_column(Text, nullable=False)
    protection_level: Mapped[str] = mapped_column(String(16), default="standard", nullable=False)
    sources: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    file_metadata: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    storage_paths: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    injection_findings: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    deleted_by_customer: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class StoredSource(Base, TimestampMixin):
    """Server-side persisted uploaded file or fetched URL source scoped to an organization."""

    __tablename__ = "stored_sources"
    __table_args__ = (
        CheckConstraint("source_type IN ('file','url')", name="source_type_valid"),
        CheckConstraint("byte_length >= 0", name="byte_length_non_negative"),
        Index("ix_stored_sources_org_type_created", "org_id", "source_type", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    created_by: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("user_profiles.id", ondelete="SET NULL"), nullable=True
    )
    workflow_execution_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("workflow_executions.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    label: Mapped[str] = mapped_column(String(256), nullable=False)
    uri: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    detected_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    byte_length: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    raw_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    extracted_text: Mapped[str] = mapped_column(Text, nullable=False)
    detected_language: Mapped[str] = mapped_column(
        String(8), default="en", server_default="en", nullable=False
    )
    injection_flagged: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    injection_styles: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    injection_reasons: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    storage_backend: Mapped[str] = mapped_column(
        String(64), default="local_hash_only", nullable=False
    )
    storage_path: Mapped[str | None] = mapped_column(String(512), nullable=True)


class LocalizedExplanation(Base, TimestampMixin):
    """Cached localized simple/technical explanation bound to an unchanged claim ID."""

    __tablename__ = "localized_explanations"
    __table_args__ = (
        UniqueConstraint(
            "org_id",
            "claim_id",
            "target_language",
            "explanation_mode",
            "explanation_version",
            name="uq_loc_expl_claim_lang_mode_ver",
        ),
        CheckConstraint("target_language IN ('en','te','hi','ta')", name="lang_valid"),
        CheckConstraint("explanation_mode IN ('simple','technical')", name="mode_valid"),
        Index("ix_loc_expl_org_claim", "org_id", "claim_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    claim_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("claims.id", ondelete="CASCADE"), index=True, nullable=False
    )
    target_language: Mapped[str] = mapped_column(String(8), nullable=False)
    explanation_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    explanation_text: Mapped[str] = mapped_column(Text, nullable=False)
    explanation_version: Mapped[str] = mapped_column(String(16), default="v1", nullable=False)
    translation_uncertain: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ai_translated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    model_used: Mapped[str | None] = mapped_column(String(128), nullable=True)


class VoiceReport(Base, TimestampMixin):
    """User-reviewed multilingual voice error report retaining the original transcript."""

    __tablename__ = "voice_reports"
    __table_args__ = (
        CheckConstraint("detected_language IN ('en','te','hi','ta')", name="lang_valid"),
        Index("ix_voice_reports_org_created", "org_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    created_by: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("user_profiles.id", ondelete="SET NULL"), nullable=True
    )
    workflow_execution_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("workflow_executions.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    claim_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("claims.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    original_transcript: Mapped[str] = mapped_column(Text, nullable=False)
    detected_language: Mapped[str] = mapped_column(String(8), default="en", nullable=False)
    translated_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    input_method: Mapped[str] = mapped_column(String(16), default="voice", nullable=False)
    edited_before_submit: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="submitted", nullable=False)


class RunPlan(Base, TimestampMixin):
    """Validated Planner/Router execution plan for a customer workflow run."""

    __tablename__ = "run_plans"
    __table_args__ = (
        CheckConstraint("complexity IN ('simple','standard','complex')", name="complexity_valid"),
        CheckConstraint("topology IN ('linear','star','mesh')", name="topology_valid"),
        Index("ix_run_plans_org_exec", "org_id", "workflow_execution_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workflow_execution_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("workflow_executions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    complexity: Mapped[str] = mapped_column(String(16), default="standard", nullable=False)
    topology: Mapped[str] = mapped_column(String(16), default="linear", nullable=False)
    restated_request: Mapped[str] = mapped_column(Text, nullable=False)
    requested_output: Mapped[str] = mapped_column(String(256), default="summary", nullable=False)
    agents: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    alignment_check: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    planner_model: Mapped[str | None] = mapped_column(String(128), nullable=True)


class UsageQuota(Base, TimestampMixin):
    """Per-organization rate, run, token, file, and URL fetch quota counters."""

    __tablename__ = "usage_quotas"
    __table_args__ = (
        UniqueConstraint("org_id", name="uq_usage_quotas_org"),
        CheckConstraint("runs_per_day >= 1", name="runs_per_day_positive"),
        CheckConstraint("tokens_per_run >= 100", name="tokens_per_run_min"),
        CheckConstraint("max_file_bytes >= 1024", name="max_file_bytes_min"),
        CheckConstraint("runs_used_today >= 0", name="runs_used_non_negative"),
        CheckConstraint("url_fetches_used_today >= 0", name="url_fetches_non_negative"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    runs_per_day: Mapped[int] = mapped_column(Integer, default=50, nullable=False)
    tokens_per_run: Mapped[int] = mapped_column(Integer, default=20_000, nullable=False)
    max_file_bytes: Mapped[int] = mapped_column(Integer, default=4 * 1024 * 1024, nullable=False)
    max_url_fetches_per_day: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    rate_limit_per_minute: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    usage_date: Mapped[str] = mapped_column(String(10), nullable=False)
    runs_used_today: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    url_fetches_used_today: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tokens_used_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class IncidentReport(Base, TimestampMixin):
    """DAG-grounded incident report emitted ONLY when a real mistake triggers the Fix Ladder."""

    __tablename__ = "incident_reports"
    __table_args__ = (
        CheckConstraint(
            "final_status IN ('fixed_and_verified','provisional')",
            name="final_status_valid",
        ),
        CheckConstraint("run_kind IN ('customer','test','lab')", name="run_kind_valid"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workflow_execution_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("workflow_executions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    root_cause_claim_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    root_cause_agent: Mapped[str] = mapped_column(String(64), nullable=False)
    root_cause_kind: Mapped[str] = mapped_column(String(64), nullable=False)
    final_status: Mapped[str] = mapped_column(String(32), nullable=False)
    detection_evidence: Mapped[str] = mapped_column(Text, nullable=False)
    blast_radius_ratio: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    preserved_steps: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    rerun_steps: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    before_text: Mapped[str] = mapped_column(Text, nullable=False)
    after_text: Mapped[str] = mapped_column(Text, nullable=False)
    plain_summary: Mapped[str] = mapped_column(Text, nullable=False)
    conflicts_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    ladder_timeline: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    attempts_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    fix_tokens_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    fix_latency_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    run_kind: Mapped[str] = mapped_column(String(16), default="customer", nullable=False)


class ChatSession(Base, TimestampMixin):
    """Tenant-isolated Ask AgentGuard chat session (global or bound to one run)."""

    __tablename__ = "chat_sessions"
    __table_args__ = (Index("ix_chat_sessions_org_user", "org_id", "user_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("user_profiles.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workflow_execution_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("workflow_executions.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(160), default="Ask AgentGuard", nullable=False)


class ChatMessage(Base):
    """Stored message in Ask AgentGuard with plain-text content, citations, and action gates."""

    __tablename__ = "chat_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user','assistant','system')", name="role_valid"),
        Index("ix_chat_messages_session_created", "session_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    session_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True, nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    citations: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    pending_action: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    injection_flagged: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
