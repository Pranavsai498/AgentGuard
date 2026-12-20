"""Read-only Recovery Agent producing strict-JSON assessments (Part B3).

Runs ONLY when a concrete issue is confirmed or credibly suspected. Refuses to
invent or generate an incident on clean runs.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.services.mistake_detector import MistakeFinding

RecommendedAction = Literal[
    "none",
    "tier2_recheck",
    "reground_from_source",
    "soften_or_remove",
    "reinstruct_planner_or_agent",
    "alternate_model_rerun",
    "provisional_human_review",
]


class RecoveryAssessment(BaseModel):
    """Strict-JSON decision emitted by the read-only Recovery Agent."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    should_open_incident: bool
    root_cause_kind: str = Field(max_length=64)
    recommended_action: RecommendedAction
    explanation: str = Field(min_length=5, max_length=1000)
    confidence_note: str = Field(
        default="Grounded strictly in run DAG, raw sources, and verification records.",
        max_length=300,
    )


class RecoveryAgent:
    """Least-privilege read-only Recovery Agent scoped to one run's findings."""

    SYSTEM_INSTRUCTION = (
        "You are AgentGuard's read-only Recovery Agent. Inspect ONLY this run's DAG, claims, "
        "raw sources, and verification findings. NEVER create, exaggerate, or invent an error. "
        "If no concrete finding exists, set should_open_incident=false and "
        "recommended_action='none'."
    )

    def assess(
        self,
        *,
        findings: list[MistakeFinding],
        has_source_conflict: bool = False,
    ) -> RecoveryAssessment:
        """Produce a strict-JSON assessment from evidence-backed findings only."""
        if not findings:
            return RecoveryAssessment(
                should_open_incident=False,
                root_cause_kind="none",
                recommended_action="none",
                explanation=(
                    "No verified errors or credible anomalies exist; refusing to open an incident."
                ),
            )

        primary = findings[0]
        if has_source_conflict or primary.kind == "contradiction":
            return RecoveryAssessment(
                should_open_incident=True,
                root_cause_kind="contradiction",
                recommended_action="provisional_human_review",
                explanation=(
                    f"Conflicting evidence detected: {primary.evidence_summary} "
                    "Escalating through the fix ladder; will mark provisional if unresolved."
                ),
            )
        if primary.kind in {"input_misunderstanding", "plan_misalignment"}:
            return RecoveryAssessment(
                should_open_incident=True,
                root_cause_kind=primary.kind,
                recommended_action="reinstruct_planner_or_agent",
                explanation=(
                    f"Request alignment mismatch detected: {primary.evidence_summary} "
                    "Re-instructing planner/agent with exact missed items."
                ),
            )
        if primary.kind == "unsupported_claim":
            return RecoveryAssessment(
                should_open_incident=True,
                root_cause_kind="unsupported_claim",
                recommended_action="soften_or_remove",
                explanation=(
                    f"Unsupported claim detected: {primary.evidence_summary} "
                    "Will re-ground from customer sources or soften without inventing facts."
                ),
            )
        if primary.kind == "wrong_number":
            return RecoveryAssessment(
                should_open_incident=True,
                root_cause_kind="wrong_number",
                recommended_action="reground_from_source",
                explanation=(
                    f"Numeric mismatch against customer sources: {primary.evidence_summary} "
                    "Will re-ground exact value and rerun only affected downstream steps."
                ),
            )
        return RecoveryAssessment(
            should_open_incident=True,
            root_cause_kind=primary.kind,
            recommended_action="tier2_recheck",
            explanation=(
                f"Real finding detected ({primary.kind}): {primary.evidence_summary} "
                "Climbing the bounded Fix Ladder."
            ),
        )
