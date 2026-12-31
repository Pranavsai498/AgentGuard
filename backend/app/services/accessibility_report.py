"""Screen-reader-friendly structured claim report service (accessible alternative to DAG)."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.entities import (
    Claim,
    ClaimDependency,
    EvidenceRecord,
    IncidentReport,
    VerificationResultRecord,
)
from app.services.indic_text import GROUPED_NUM_BODY, normalize_indic_digits
from app.services.llm_gateway import LiteLLMGateway
from app.services.multilingual_explanation import (
    ExplanationMode,
    TargetLanguage,
    get_or_generate_explanation,
)


def _find_source_location(snippet: str, claim_statement: str) -> dict[str, int] | None:
    """Locate paragraph index and character offsets inside snippet where claim facts appear."""
    if not snippet:
        return None
    lower_snip = snippet.lower()
    clean_claim = claim_statement.strip()
    idx = lower_snip.find(clean_claim.lower()[:80]) if clean_claim else -1
    match_len = min(len(clean_claim), 80) if idx >= 0 else 0
    if idx < 0:
        norm_claim = normalize_indic_digits(clean_claim)
        for num in re.findall(rf"[\$\u20b9\u20ac\u00a3]?{GROUPED_NUM_BODY}%?", norm_claim):
            pos = snippet.find(num)
            if pos >= 0:
                idx = pos
                match_len = len(num)
                break
    if idx < 0:
        return None
    paragraph_number = snippet[:idx].count("\n") + 1
    return {
        "paragraph_number": paragraph_number,
        "char_start": idx,
        "char_end": idx + match_len,
    }


def _derive_risk_level(status: str, reason_codes: list[str]) -> str:
    if any(code.startswith("injection:") or "homoglyph" in code for code in reason_codes):
        return "critical"
    if status == "rejected":
        return "high"
    if status in {"needs_review", "insufficient_evidence", "pending"}:
        return "medium"
    return "low"


def build_accessible_claim_report(
    *,
    db: Session,
    org_id: str,
    claim: Claim,
    language: TargetLanguage,
    mode: ExplanationMode,
    settings: Settings,
    gateway: LiteLLMGateway | None,
) -> dict[str, Any]:
    """Return all 10 accessible claim-report fields plus structured DAG dependencies."""
    verifs = (
        db.execute(
            select(VerificationResultRecord)
            .where(
                VerificationResultRecord.org_id == org_id,
                VerificationResultRecord.claim_id == claim.id,
            )
            .order_by(VerificationResultRecord.checked_at.desc())
        )
        .scalars()
        .all()
    )
    human_review = next((v for v in verifs if v.tier == "human_review"), None)
    # Aggregate reason codes across ALL tiers so human_review never hides prior security alerts.
    aggregated_codes: list[str] = []
    for v in verifs:
        for code in v.reason_codes or []:
            if code not in aggregated_codes:
                aggregated_codes.append(code)
    reason_codes = aggregated_codes

    ev_ids = [str(eid) for eid in (claim.evidence_ids or [])]
    ev_rows = (
        db.execute(
            select(EvidenceRecord).where(
                EvidenceRecord.org_id == org_id,
                EvidenceRecord.id.in_(ev_ids),
            )
        )
        .scalars()
        .all()
        if ev_ids
        else []
    )
    evidence_refs = [
        {
            "evidence_id": e.id,
            "source_id": e.source_id,
            "source_type": e.source_type,
            "uri": e.uri,
            "original_snippet": e.snippet,
            "sha256": e.raw_payload_sha256,
            "source_location": _find_source_location(e.snippet, claim.statement),
        }
        for e in ev_rows
    ]

    parent_edges = db.execute(
        select(ClaimDependency, Claim)
        .join(Claim, Claim.id == ClaimDependency.parent_claim_id)
        .where(
            ClaimDependency.org_id == org_id,
            ClaimDependency.child_claim_id == claim.id,
        )
    ).all()
    child_edges = db.execute(
        select(ClaimDependency, Claim)
        .join(Claim, Claim.id == ClaimDependency.child_claim_id)
        .where(
            ClaimDependency.org_id == org_id,
            ClaimDependency.parent_claim_id == claim.id,
        )
    ).all()

    incident = db.execute(
        select(IncidentReport)
        .where(
            IncidentReport.org_id == org_id,
            IncidentReport.workflow_execution_id == claim.workflow_execution_id,
        )
        .order_by(IncidentReport.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()

    expl = get_or_generate_explanation(
        db=db,
        org_id=org_id,
        claim=claim,
        language=language,
        mode=mode,
        settings=settings,
        gateway=gateway,
        allow_write=False,
    )

    return {
        "claim_id": claim.id,
        "claim_short_id": claim.id[:8],
        "origin_agent": claim.origin_agent,
        "original_claim": claim.statement,
        "original_language": claim.detected_language,
        "verification_status": claim.verification_status,
        "risk_level": _derive_risk_level(claim.verification_status, reason_codes),
        "explanation": {
            "language": expl.target_language,
            "mode": expl.explanation_mode,
            "text": expl.explanation_text,
            "ai_translated": expl.ai_translated,
            "translation_uncertain": expl.translation_uncertain,
            "model_used": expl.model_used,
            "version": expl.explanation_version,
        },
        "evidence_references": evidence_refs,
        "flagged_reasons": reason_codes,
        "human_review_status": (
            f"{human_review.status} (reviewed by {human_review.reviewed_by or 'member'})"
            if human_review is not None
            else (
                "awaiting_human_review"
                if claim.verification_status
                in {"needs_review", "rejected", "insufficient_evidence"}
                else "not_required"
            )
        ),
        "recovery_status": (
            f"{incident.final_status} (root cause: {incident.root_cause_agent})"
            if incident is not None
            else "none"
        ),
        "upstream_dependencies": [
            {
                "claim_id": parent.id,
                "origin_agent": parent.origin_agent,
                "statement": parent.statement,
                "dependency_type": dep.dependency_type,
                "verification_status": parent.verification_status,
            }
            for dep, parent in parent_edges
        ],
        "downstream_dependencies": [
            {
                "claim_id": child.id,
                "origin_agent": child.origin_agent,
                "statement": child.statement,
                "dependency_type": dep.dependency_type,
                "verification_status": child.verification_status,
            }
            for dep, child in child_edges
        ],
    }
