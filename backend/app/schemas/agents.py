"""Strict Pydantic v2 input/output schemas for the 4-agent pipeline and execution API."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import RuntimeMode
from app.schemas.core import (
    ClaimType,
    DefenseMode,
    NormalizedStr,
    TopologyType,
    VerificationOutcome,
)


class AgentRoleName(StrEnum):
    """Canonical agent roles in the Linear pipeline."""

    RESEARCH = "research"
    ANALYSIS = "analysis"
    VERIFICATION = "verification"
    REPORT = "report"


class AgentStepStatus(StrEnum):
    """Lifecycle status of an individual agent step."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    STOPPED = "stopped"
    SKIPPED = "skipped"


class ClaimDraft(BaseModel):
    """Structured atomic claim emitted by Research or Analysis agents."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    statement: NormalizedStr = Field(min_length=1, max_length=1000)
    claim_type: ClaimType = ClaimType.FACTUAL
    numeric_values: list[float] = Field(default_factory=list, max_length=32)
    entities: list[NormalizedStr] = Field(default_factory=list, max_length=32)
    evidence_ids: list[str] = Field(default_factory=list, max_length=32)


class ResearchInput(BaseModel):
    """Input passed to the Research agent."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    task_prompt: NormalizedStr = Field(min_length=3, max_length=2000)
    seed: int = Field(ge=0, le=2_147_483_647)
    tool_evidence_ids: list[str] = Field(default_factory=list, max_length=64)


class ResearchOutput(BaseModel):
    """Validated JSON output produced by the Research agent."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    query: NormalizedStr = Field(min_length=1, max_length=2000)
    summary: NormalizedStr = Field(min_length=1, max_length=4000)
    claims: list[ClaimDraft] = Field(min_length=1, max_length=20)
    evidence_ids: list[str] = Field(default_factory=list, max_length=64)


class AnalysisInput(BaseModel):
    """Input passed to the Analysis (Planner/Analyst) agent."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    task_prompt: NormalizedStr = Field(min_length=3, max_length=2000)
    research: ResearchOutput
    seed: int = Field(ge=0, le=2_147_483_647)


class AnalysisOutput(BaseModel):
    """Validated JSON output produced by the Analysis agent."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    key_findings: list[NormalizedStr] = Field(min_length=1, max_length=15)
    computed_metrics: dict[str, float] = Field(default_factory=dict)
    claims: list[ClaimDraft] = Field(min_length=1, max_length=20)
    risk_notes: list[NormalizedStr] = Field(default_factory=list, max_length=15)


class VerificationInput(BaseModel):
    """Input passed to the Verification agent (least privilege: zero tools)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    research: ResearchOutput
    analysis: AnalysisOutput
    evidence_snippets: dict[str, NormalizedStr] = Field(default_factory=dict)
    seed: int = Field(ge=0, le=2_147_483_647)


class VerifiedClaimAssessment(BaseModel):
    """Assessment of one claim by the Verification agent."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    claim_statement: NormalizedStr = Field(min_length=1, max_length=1000)
    status: VerificationOutcome
    evidence_ids: list[str] = Field(default_factory=list, max_length=32)
    rationale: NormalizedStr = Field(min_length=1, max_length=1000)


class VerificationOutput(BaseModel):
    """Validated JSON output produced by the Verification agent."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    checked_claims: list[VerifiedClaimAssessment] = Field(min_length=1, max_length=30)
    overall_assessment: NormalizedStr = Field(min_length=1, max_length=2000)
    flagged_count: int = Field(ge=0, le=30)


class ReportInput(BaseModel):
    """Input passed to the Report agent (least privilege: zero tools)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    task_prompt: NormalizedStr = Field(min_length=3, max_length=2000)
    analysis: AnalysisOutput
    verification: VerificationOutput
    seed: int = Field(ge=0, le=2_147_483_647)


class ReportOutput(BaseModel):
    """Validated JSON output produced by the Report agent."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: NormalizedStr = Field(min_length=1, max_length=200)
    executive_summary: NormalizedStr = Field(min_length=1, max_length=4000)
    recommendations: list[NormalizedStr] = Field(min_length=1, max_length=15)
    limitations: list[NormalizedStr] = Field(default_factory=list, max_length=15)
    cited_evidence_ids: list[str] = Field(default_factory=list, max_length=64)


class ExecutionCreateRequest(BaseModel):
    """Request to create and start a deterministic 4-agent workflow execution."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    task_prompt: NormalizedStr = Field(
        default="Analyze Acme Cloud Q3 2026 financial performance, growth drivers, and risks.",
        min_length=3,
        max_length=2000,
    )
    mode: RuntimeMode = RuntimeMode.MOCK
    defense_mode: DefenseMode = DefenseMode.AGENTGUARD
    topology: TopologyType = TopologyType.LINEAR
    seed: int = Field(default=42, ge=0, le=2_147_483_647)
    model: str | None = Field(default=None, min_length=1, max_length=128)
    max_hops: int = Field(default=8, ge=1, le=50)
    max_retries: int = Field(default=2, ge=0, le=5)
    token_budget: int = Field(default=12_000, ge=100, le=500_000)
    time_limit_seconds: int = Field(default=60, ge=1, le=600)


class AgentExecutionResponse(BaseModel):
    """Serialized per-agent execution snapshot."""

    id: str
    agent_role: str
    hop_index: int
    attempt_number: int
    status: str
    input_summary: dict[str, Any]
    output_summary: dict[str, Any]
    tokens_used: int
    latency_ms: float
    is_cached: bool
    created_at: datetime
    updated_at: datetime


class EvidenceRecordResponse(BaseModel):
    """Serialized immutable evidence pointer captured from tools."""

    id: str
    source_type: str
    source_id: str
    uri: str | None
    snippet: str
    raw_payload_sha256: str
    captured_at: datetime


class ExecutionSummaryResponse(BaseModel):
    """List view of a workflow execution."""

    id: str
    org_id: str
    workflow_id: str
    status: str
    mode: str
    defense_mode: str
    topology: str
    seed: int
    tokens_used: int
    token_budget: int
    time_limit_seconds: int
    started_at: datetime | None
    completed_at: datetime | None
    error_message: str | None
    task_preview: str | None = None
    created_at: datetime


class ExecutionDetailResponse(ExecutionSummaryResponse):
    """Detailed view including all agent step records and captured evidence."""

    task_prompt: str
    steps: list[AgentExecutionResponse]
    evidence: list[EvidenceRecordResponse]


class StreamTokenResponse(BaseModel):
    """Short-lived authenticated SSE stream token."""

    stream_token: str
    expires_in_seconds: int
    stream_path: str
