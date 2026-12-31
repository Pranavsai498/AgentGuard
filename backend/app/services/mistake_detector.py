"""Evidence-backed real mistake detector for customer runs (Part B2).

Every flag returned carries concrete evidence (exact missing/altered tokens,
conflicting numeric values, or source snippets). Zero fabricated alerts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.services.indic_text import (
    GROUPED_NUM_BODY,
    SENTENCE_OR_LINE_SPLIT_RE,
    WORD_TOKEN_RE,
    normalize_indic_digits,
)
from app.services.planner_router import RunPlanSchema, detect_requested_output

_NUM_RE = re.compile(rf"(?:\$|€|£|₹)?-?{GROUPED_NUM_BODY}%?")
_PERIOD_TOKEN_RE = re.compile(
    r"\b(?:q[1-4]|fy\d{2,4}|20\d{2}|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b", re.I
)


def _normalize_num_token(raw: str) -> float | None:
    cleaned = (
        normalize_indic_digits(raw)
        .replace("$", "")
        .replace("€", "")
        .replace("£", "")
        .replace("₹", "")
        .replace(",", "")
        .replace("%", "")
    )
    try:
        return float(cleaned)
    except ValueError:
        return None


def _period_tokens(text: str) -> set[str]:
    return {m.group(0).lower() for m in _PERIOD_TOKEN_RE.finditer(text)}


_ENTITY_RE = re.compile(r"\b([A-Z][A-Za-z0-9]{1,}(?:\s+[A-Z][A-Za-z0-9]+){0,2})\b")
_STOP_ENTITIES = frozenset(
    {
        "The",
        "This",
        "That",
        "What",
        "Compare",
        "Summarize",
        "Extract",
        "Check",
        "Write",
        "Create",
        "List",
        "Analyze",
        "Give",
        "Show",
        "Provide",
        "Based",
        "Using",
        "Include",
        "Please",
        "Explain",
        "Find",
        "Tell",
        "Calculate",
        "Audit",
        "According",
        "Verify",
        "Report",
        "Follow",
        "Flag",
    }
)
_CONSTRAINT_PATTERNS = (
    re.compile(r"\b(?:only|must|never|without|exclude|excluding|no\s+more\s+than)\b", re.I),
    re.compile(
        r"\b(?:at\s+least|at\s+most|between|(?:under|above|below)\s+(?:\$|€|£)?\d|by\s+\w+\s+\d+)\b",
        re.I,
    ),
)
_STOP_WORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "from",
        "this",
        "was",
        "were",
        "are",
        "has",
        "have",
        "had",
        "not",
        "but",
        "about",
        "into",
        "per",
        "our",
        "their",
        "your",
    }
)


@dataclass(frozen=True)
class MistakeFinding:
    """One evidence-backed issue detected during a customer run."""

    kind: str  # input_misunderstanding | plan_misalignment | wrong_number | unsupported | conflict
    severity: str  # low | medium | high
    origin_agent: str
    claim_id: str | None
    evidence_summary: str
    missed_items: list[str] = field(default_factory=list)
    conflicting_values: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AlignmentCheckResult:
    """Result of comparing original customer request against restated task and plan."""

    aligned: bool
    missing_numbers: list[str]
    missing_entities: list[str]
    missing_constraints: list[str]
    output_mismatch: str | None
    plan_warnings: list[str]

    def to_dict(self) -> dict[str, object]:
        return {
            "aligned": self.aligned,
            "missing_numbers": self.missing_numbers,
            "missing_entities": self.missing_entities,
            "missing_constraints": self.missing_constraints,
            "output_mismatch": self.output_mismatch,
            "plan_warnings": self.plan_warnings,
        }


def _extract_entities(text: str) -> set[str]:
    found: set[str] = set()
    for match in _ENTITY_RE.finditer(text):
        ent = match.group(1).strip()
        first = ent.split()[0]
        if first in _STOP_ENTITIES:
            continue
        found.add(ent)
    return found


def _extract_constraints(text: str) -> set[str]:
    found: set[str] = set()
    for pat in _CONSTRAINT_PATTERNS:
        for m in pat.finditer(text):
            found.add(" ".join(m.group(0).lower().split()))
    return found


def check_input_understanding(
    *,
    original_request: str,
    restated_request: str,
) -> AlignmentCheckResult:
    """Compare original customer request against an agent's/planner's restated request."""
    orig_nums = set(_NUM_RE.findall(original_request))
    rest_nums = set(_NUM_RE.findall(restated_request))
    missing_numbers = sorted(orig_nums - rest_nums)

    orig_ents = _extract_entities(original_request)
    rest_low = restated_request.lower()
    missing_entities = sorted(ent for ent in orig_ents if ent.lower() not in rest_low)

    orig_cons = _extract_constraints(original_request)
    missing_constraints = sorted(c for c in orig_cons if c not in rest_low)

    orig_out = detect_requested_output(original_request)
    rest_out = detect_requested_output(restated_request)
    output_mismatch: str | None = None
    if (
        orig_out != "summary"
        and orig_out != rest_out
        and orig_out not in rest_out
        and orig_out not in rest_low
    ):
        output_mismatch = f"requested '{orig_out}', restated as '{rest_out}'"

    aligned = not (missing_numbers or missing_entities or missing_constraints or output_mismatch)
    return AlignmentCheckResult(
        aligned=aligned,
        missing_numbers=missing_numbers,
        missing_entities=missing_entities,
        missing_constraints=missing_constraints,
        output_mismatch=output_mismatch,
        plan_warnings=[],
    )


def check_plan_alignment(
    *,
    original_request: str,
    plan: RunPlanSchema,
) -> AlignmentCheckResult:
    """Validate both request understanding and planned agent coverage before running main steps."""
    base = check_input_understanding(
        original_request=original_request,
        restated_request=plan.restated_request,
    )
    warnings: list[str] = []
    roles = {s.agent_role for s in plan.agents}
    lowered = original_request.lower()

    if ("compare" in lowered or " versus " in lowered or " vs " in lowered) and (
        "analysis" not in roles and "synthesizer" not in roles
    ):
        warnings.append("Comparison requested, but plan omits an analysis or synthesizer agent.")
    if re.search(r"\d|revenue|budget|cost|price|metric|audit", lowered) and (
        plan.complexity != "simple" and "verification" not in roles
    ):
        warnings.append("Numeric/audit task requested, but plan omits verification agent.")

    expected_out = detect_requested_output(original_request)
    output_mismatch = base.output_mismatch
    planned_out = plan.requested_output.lower()
    if (
        expected_out != "summary"
        and planned_out != expected_out
        and expected_out not in planned_out
    ):
        output_mismatch = f"requested '{expected_out}', planned '{plan.requested_output}'"

    aligned = base.aligned and not warnings and output_mismatch is None
    return AlignmentCheckResult(
        aligned=aligned,
        missing_numbers=base.missing_numbers,
        missing_entities=base.missing_entities,
        missing_constraints=base.missing_constraints,
        output_mismatch=output_mismatch,
        plan_warnings=warnings,
    )


def _metric_topic_words(text: str) -> set[str]:
    return {tok for tok in WORD_TOKEN_RE.findall(text.lower()) if tok not in _STOP_WORDS}


def detect_source_conflicts(source_texts: list[tuple[str, str]]) -> list[MistakeFinding]:
    """Detect conflicting numeric facts across multiple customer sources (evidence-backed)."""
    findings: list[MistakeFinding] = []
    facts: list[tuple[str, str, set[str], list[str], set[float], set[str]]] = []
    for label, text in source_texts:
        for raw_sent in SENTENCE_OR_LINE_SPLIT_RE.split(normalize_indic_digits(text)):
            sent = " ".join(raw_sent.split()).strip()
            nums = _NUM_RE.findall(sent)
            norm_nums = {v for n in nums if (v := _normalize_num_token(n)) is not None}
            if nums and norm_nums and len(sent) >= 10:
                facts.append(
                    (label, sent, _metric_topic_words(sent), nums, norm_nums, _period_tokens(sent))
                )

    for i in range(len(facts)):
        label_a, sent_a, words_a, nums_a, norm_a, periods_a = facts[i]
        for j in range(i + 1, len(facts)):
            label_b, sent_b, words_b, nums_b, norm_b, periods_b = facts[j]
            if label_a == label_b:
                continue
            # Different explicit periods (e.g., Q2 vs Q3 or 2025 vs 2026) are not conflicts.
            if periods_a and periods_b and periods_a != periods_b:
                continue
            shared = words_a.intersection(words_b)
            if len(shared) >= 3 and norm_a != norm_b:
                findings.append(
                    MistakeFinding(
                        kind="contradiction",
                        severity="high",
                        origin_agent="source_cross_check",
                        claim_id=None,
                        evidence_summary=(
                            f"Conflicting figures between '{label_a}' ({nums_a}) and "
                            f"'{label_b}' ({nums_b}) on topic {sorted(shared)[:4]}."
                        ),
                        conflicting_values=[
                            f"{label_a}: {sent_a[:160]}",
                            f"{label_b}: {sent_b[:160]}",
                        ],
                    )
                )
                return findings
    return findings


def detect_cross_claim_contradictions(
    claims: list[tuple[str, str, str, list[float]]],
) -> list[MistakeFinding]:
    """Detect contradictions across extracted claims (claim_id, origin_agent, statement, nums)."""
    findings: list[MistakeFinding] = []
    for i in range(len(claims)):
        id_a, agent_a, text_a, nums_a = claims[i]
        if not nums_a:
            continue
        words_a = _metric_topic_words(text_a)
        periods_a = _period_tokens(text_a)
        for j in range(i + 1, len(claims)):
            id_b, agent_b, text_b, nums_b = claims[j]
            if not nums_b:
                continue
            periods_b = _period_tokens(text_b)
            if periods_a and periods_b and periods_a != periods_b:
                continue
            words_b = _metric_topic_words(text_b)
            shared = words_a.intersection(words_b)
            set_a = set(nums_a)
            set_b = set(nums_b)
            # Adding extra numbers (subset/superset) is elaboration, not contradiction.
            if (
                len(shared) >= 3
                and set_a != set_b
                and not set_a.issubset(set_b)
                and not set_b.issubset(set_a)
            ):
                findings.append(
                    MistakeFinding(
                        kind="contradiction",
                        severity="high",
                        origin_agent=agent_b,
                        claim_id=id_b,
                        evidence_summary=(
                            f"Claim {id_b[:8]} ({agent_b}: {nums_b}) contradicts claim "
                            f"{id_a[:8]} ({agent_a}: {nums_a}) on {sorted(shared)[:4]}."
                        ),
                        conflicting_values=[text_a[:180], text_b[:180]],
                    )
                )
                return findings
    return findings


def find_best_grounding_snippet(
    *,
    claim_text: str,
    sources: list[tuple[str, str]],
) -> tuple[str, str] | None:
    """Locate the highest-overlap source sentence (source_id, exact_snippet) for re-grounding."""
    claim_words = _metric_topic_words(claim_text)
    if not claim_words:
        return None
    best: tuple[int, str, str] | None = None
    for src_id, text in sources:
        for raw_sent in SENTENCE_OR_LINE_SPLIT_RE.split(text):
            sent = " ".join(raw_sent.split()).strip()
            if len(sent) < 10:
                continue
            sent_words = _metric_topic_words(sent)
            overlap = len(claim_words.intersection(sent_words))
            if overlap >= 2 and (best is None or overlap > best[0]):
                best = (overlap, src_id, sent[:400])
    if best is None:
        return None
    return (best[1], best[2])
