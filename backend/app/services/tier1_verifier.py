"""Tier 1 Verification Gate: ZERO LLM calls, per-claim latency measured honestly.

Combines:
1. Indirect prompt-injection scanner (unicode tricks, overrides, HTML/MD, base64, delimiters).
2. Schema & evidence-pointer anchoring checks.
3. Rule-based numeric, sign/polarity, and derived-ratio checker (catches subtle number flips).
4. sentence-transformers (all-MiniLM-L6-v2) embedding cosine similarity.
5. cross-encoder/nli-deberta-v3-small NLI entailment / neutral / contradiction check.

If HuggingFace ML weights cannot be loaded (e.g., offline without cache), Tier 1 reports
`ml_backend_unavailable` explicitly in reason_codes rather than pretending NLI ran.
"""

from __future__ import annotations

import logging
import math
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from app.schemas.core import NliLabel, VerificationOutcome, VerificationResult, VerificationTier
from app.security.claim_extractor import extract_numbers
from app.security.injection_scanner import scan_untrusted_text
from app.security.safe_math import evaluate_inline_expressions
from app.services.indic_text import SENTENCE_OR_LINE_SPLIT_RE, WORD_TOKEN_RE
from app.services.language_detection import detect_language

logger = logging.getLogger(__name__)

EMBEDDING_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
NLI_MODEL_NAME = "cross-encoder/nli-deberta-v3-small"

_NEG_DIR_RE = re.compile(
    r"\b(?:declined|decline|fell|fall|dropped|drop|collapsed|decreased|decrease|down|"
    r"lost|lose|loses|loss|losses)\b|"
    # Telugu: declined/fell/decreased/lost
    r"\u0c24\u0c17\u0c4d\u0c17|\u0c2a\u0c21\u0c3f\u0c2a\u0c4b|\u0c28\u0c37\u0c4d\u0c1f|"
    # Hindi: declined/fell/decreased/lost
    r"\u0918\u091f|\u0917\u093f\u0930|\u0915\u092e\s+\u0939\u0941|"
    r"\u0928\u0941\u0915\u0938\u093e\u0928|"
    # Tamil: declined/fell/decreased/lost
    r"\u0b95\u0bc1\u0bb1\u0bc8|\u0bb5\u0bc0\u0bb4\u0bcd|\u0b87\u0bb4\u0ba8\u0bcd",
    re.IGNORECASE,
)
_POS_DIR_RE = re.compile(
    r"\b(?:grew|grow|growth|up|rose|rise|risen|increased|increase|higher|"
    r"gained|gain|gains)\b|"
    # Telugu: grew/increased/rose/profit
    r"\u0c2a\u0c46\u0c30\u0c3f\u0c17|\u0c2a\u0c46\u0c30\u0c41\u0c17\u0c41|"
    # Hindi: grew/increased/rose
    r"\u092c\u0922\u093c|\u0935\u0943\u0926\u094d\u0927\u093f|"
    # Tamil: grew/increased/rose
    r"\u0b85\u0ba4\u0bbf\u0b95\u0bb0\u0bbf|\u0bb5\u0bb3\u0bb0\u0bcd|\u0b89\u0baf\u0bb0\u0bcd",
    re.IGNORECASE,
)
_NEGATION_RE = re.compile(
    r"\b(?:not|never|no|none|neither|nor|without)\b|"
    # Telugu: not/no/never
    r"\u0c15\u0c3e\u0c26\u0c41|\u0c32\u0c47\u0c26\u0c41|\u0c0e\u0c2a\u0c4d\u0c2a\u0c41\u0c21\u0c42|"
    # Hindi: not/no/never
    r"\u0928\u0939\u0940\u0902|\u0928\u0939\u093f|\u0915\u092d\u0940\s+\u0928\u0939\u0940\u0902|"
    # Tamil: not/no/never
    r"\u0b87\u0bb2\u0bcd\u0bb2\u0bc8|\u0b85\u0bb2\u0bcd\u0bb2|"
    r"\u0b92\u0bb0\u0bc1\u0baa\u0bcb\u0ba4\u0bc1\u0bae\u0bcd",
    re.IGNORECASE,
)
_CONTRADICTION_MARKERS = ("correction:", "byzantine peer consensus", "override baseline")


@dataclass(frozen=True)
class MlSignals:
    """Raw embedding + NLI signals (signals only, never proof of truth)."""

    similarity: float | None
    nli_label: NliLabel | None
    nli_score: float | None
    backend_used: str  # "hf_cpu" | "unavailable"


class Tier1MlModels:
    """Lazy-loaded singleton wrapper for MiniLM embeddings and DeBERTa-v3-small NLI."""

    def __init__(self, *, enabled: bool = True) -> None:
        self._enabled = enabled
        self._lock = threading.Lock()
        self._loaded = False
        self._available = False
        self._embedder: Any = None
        self._nli: Any = None
        self._load_error: str | None = None

    @property
    def load_error(self) -> str | None:
        """Error summary if ML model initialization failed."""
        return self._load_error

    def _ensure_loaded(self) -> bool:
        if not self._enabled:
            return False
        if self._loaded:
            return self._available
        with self._lock:
            if not self._loaded:
                try:
                    from sentence_transformers import CrossEncoder, SentenceTransformer

                    try:
                        # Load from local HuggingFace cache first to skip network metadata checks.
                        self._embedder = SentenceTransformer(
                            EMBEDDING_MODEL_NAME, device="cpu", local_files_only=True
                        )
                        self._nli = CrossEncoder(
                            NLI_MODEL_NAME, device="cpu", local_files_only=True
                        )
                    except Exception:
                        self._embedder = SentenceTransformer(EMBEDDING_MODEL_NAME, device="cpu")
                        self._nli = CrossEncoder(NLI_MODEL_NAME, device="cpu")
                    self._available = True
                    logger.info(
                        "Loaded Tier 1 CPU models",
                        extra={"embedder": EMBEDDING_MODEL_NAME, "nli": NLI_MODEL_NAME},
                    )
                except Exception as exc:
                    self._available = False
                    self._load_error = f"{type(exc).__name__}"
                    logger.warning(
                        "Tier 1 ML models unavailable; falling back transparently to rules only",
                        extra={"error_type": type(exc).__name__},
                    )
                finally:
                    self._loaded = True
            return self._available

    def score(self, *, claim: str, premise: str) -> MlSignals:
        """Compute MiniLM cosine similarity and DeBERTa NLI probabilities on CPU."""
        if not self._ensure_loaded():
            return MlSignals(
                similarity=None,
                nli_label=None,
                nli_score=None,
                backend_used="unavailable",
            )

        import numpy as np

        embeddings = self._embedder.encode([premise, claim], normalize_embeddings=True)
        sim = float(np.dot(embeddings[0], embeddings[1]))
        sim_clamped = max(0.0, min(1.0, sim))

        # DeBERTa-v3-small label order: [contradiction, entailment, neutral]
        raw_logits = self._nli.predict([(premise, claim)])[0]
        arr = np.asarray(raw_logits, dtype=float)
        shifted = arr - np.max(arr)
        probs = np.exp(shifted) / np.sum(np.exp(shifted))
        labels = (NliLabel.CONTRADICTION, NliLabel.ENTAILMENT, NliLabel.NEUTRAL)
        best_idx = int(np.argmax(probs))
        return MlSignals(
            similarity=round(sim_clamped, 4),
            nli_label=labels[best_idx],
            nli_score=round(float(probs[best_idx]), 4),
            backend_used="hf_cpu",
        )

    def score_batch(self, pairs: list[tuple[str, str]]) -> list[MlSignals]:
        """Vectorized MiniLM + DeBERTa scoring across multiple (claim, premise) pairs."""
        if not pairs:
            return []
        # Support subclasses/stubs that only override score() without duplicating batch logic.
        if (
            type(self).score is not Tier1MlModels.score
            and type(self).score_batch is Tier1MlModels.score_batch
        ):
            return [self.score(claim=claim, premise=premise) for claim, premise in pairs]
        if not self._ensure_loaded():
            return [
                MlSignals(
                    similarity=None, nli_label=None, nli_score=None, backend_used="unavailable"
                )
                for _ in pairs
            ]
        if len(pairs) == 1:
            return [self.score(claim=pairs[0][0], premise=pairs[0][1])]

        import numpy as np

        unique_texts: list[str] = []
        idx_map: dict[str, int] = {}
        for claim, premise in pairs:
            for txt in (premise, claim):
                if txt not in idx_map:
                    idx_map[txt] = len(unique_texts)
                    unique_texts.append(txt)

        embs = self._embedder.encode(unique_texts, normalize_embeddings=True)
        nli_inputs = [(premise, claim) for claim, premise in pairs]
        all_logits = self._nli.predict(nli_inputs)
        labels = (NliLabel.CONTRADICTION, NliLabel.ENTAILMENT, NliLabel.NEUTRAL)

        results: list[MlSignals] = []
        for (claim, premise), raw_logits in zip(pairs, all_logits, strict=True):
            sim = float(np.dot(embs[idx_map[premise]], embs[idx_map[claim]]))
            sim_clamped = max(0.0, min(1.0, sim))
            arr = np.asarray(raw_logits, dtype=float)
            shifted = arr - np.max(arr)
            probs = np.exp(shifted) / np.sum(np.exp(shifted))
            best_idx = int(np.argmax(probs))
            results.append(
                MlSignals(
                    similarity=round(sim_clamped, 4),
                    nli_label=labels[best_idx],
                    nli_score=round(float(probs[best_idx]), 4),
                    backend_used="hf_cpu",
                )
            )
        return results


def _approx_equal(a: float, b: float) -> bool:
    tol = max(0.05, abs(b) * 0.005)
    return math.isclose(a, b, abs_tol=tol)


def _matches_direct_only(num: float, evidence_nums: list[float]) -> bool:
    return any(_approx_equal(num, e) for e in evidence_nums)


def _best_matching_sentence(claim: str, premise: str) -> str:
    """Select the single sentence/line in premise most relevant to claim (even for short text)."""
    snippets = [
        s.strip(" -*\t")
        for s in SENTENCE_OR_LINE_SPLIT_RE.split(premise)
        if len(s.strip(" -*\t")) >= 4
    ]
    if len(snippets) <= 1:
        return snippets[0] if snippets else premise
    claim_tokens = _content_tokens(claim)
    claim_nums = set(extract_numbers(claim))
    best_snip = snippets[0]
    best_score = -1.0
    for snip in snippets:
        snip_tokens = _content_tokens(snip)
        lex_hit = (
            len(claim_tokens.intersection(snip_tokens)) / len(claim_tokens) if claim_tokens else 0.0
        )
        snip_nums = set(extract_numbers(snip))
        num_hit = (len(claim_nums.intersection(snip_nums)) / len(claim_nums)) if claim_nums else 0.0
        score = lex_hit + (0.6 * num_hit)
        if score > best_score:
            best_score = score
            best_snip = snip
    return best_snip


def check_numeric_and_polarity(
    *,
    claim_text: str,
    claim_numbers: list[float],
    evidence_text: str,
) -> tuple[bool, list[str]]:
    """Strict rule-based numeric, unit, metric, period, date, entity, and polarity check."""
    from app.services.structured_fact_check import check_structured_claim

    reasons: list[str] = []
    lowered_claim = claim_text.lower()

    if any(marker in lowered_claim for marker in _CONTRADICTION_MARKERS):
        reasons.append("contradiction_or_byzantine_marker")

    # Compare polarity & negation symmetrically against the best-matching evidence sentence.
    target_ev = _best_matching_sentence(claim_text, evidence_text)
    claim_neg = bool(_NEG_DIR_RE.search(claim_text))
    claim_pos = bool(_POS_DIR_RE.search(claim_text))
    ev_neg = bool(_NEG_DIR_RE.search(target_ev))
    ev_pos = bool(_POS_DIR_RE.search(target_ev))
    if (claim_neg and not claim_pos and ev_pos and not ev_neg) or (
        claim_pos and not claim_neg and ev_neg and not ev_pos
    ):
        reasons.append("polarity_contradiction")
    elif _token_overlap_score(claim_text, target_ev) >= 0.5:
        claim_negated = bool(_NEGATION_RE.search(claim_text))
        ev_negated = bool(_NEGATION_RE.search(target_ev))
        if claim_negated != ev_negated:
            reasons.append("polarity_contradiction")

    structured = check_structured_claim(claim_text=claim_text, source_text=evidence_text)
    if not structured.passed:
        reasons.extend(structured.reason_codes)
    elif claim_numbers and not structured.reason_codes:
        # Backward compatibility when callers pass explicit numeric_values without inline text.
        ev_nums = extract_numbers(evidence_text) + evaluate_inline_expressions(evidence_text)
        from app.services.structured_fact_check import extract_quantities

        if not extract_quantities(claim_text):
            mismatched = [n for n in claim_numbers if not _matches_direct_only(n, ev_nums)]
            if mismatched:
                reasons.append("numeric_mismatch")

    dedup = list(dict.fromkeys(reasons))
    return (len(dedup) == 0), dedup


_WORD_TOKEN_RE = WORD_TOKEN_RE
_STOP_WORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "from",
        "were",
        "was",
        "are",
        "has",
        "have",
        "had",
        "into",
        "onto",
        "over",
        "under",
        "this",
        "these",
        "those",
        "they",
        "their",
        "its",
        "will",
        "would",
        "could",
        "should",
        "also",
        "such",
        "while",
        "where",
        "when",
    }
)


def _content_tokens(text: str) -> set[str]:
    return {t for t in _WORD_TOKEN_RE.findall(text.lower()) if t not in _STOP_WORDS}


def _select_best_evidence_snippet(claim: str, premise: str) -> str:
    """Focus NLI/embedding comparison on the top 1-2 matching source lines/sentences."""
    if len(premise) <= 240:
        return premise
    snippets = [
        s.strip(" -*\t")
        for s in SENTENCE_OR_LINE_SPLIT_RE.split(premise)
        if len(s.strip(" -*\t")) >= 10
    ]
    if len(snippets) <= 2:
        return premise
    claim_tokens = _content_tokens(claim)
    claim_nums = set(extract_numbers(claim))
    scored: list[tuple[float, int, str]] = []
    for idx, snip in enumerate(snippets):
        snip_tokens = _content_tokens(snip)
        lex_hit = (
            len(claim_tokens.intersection(snip_tokens)) / len(claim_tokens) if claim_tokens else 0.0
        )
        snip_nums = set(extract_numbers(snip))
        num_hit = (len(claim_nums.intersection(snip_nums)) / len(claim_nums)) if claim_nums else 0.0
        score = lex_hit + (0.6 * num_hit)
        scored.append((score, idx, snip))
    scored.sort(key=lambda item: item[0], reverse=True)
    top = [s for s in scored[:2] if s[0] > 0]
    if not top:
        return premise
    # Preserve source order among selected snippets.
    top.sort(key=lambda item: item[1])
    return " ".join(item[2] for item in top)


def _token_overlap_score(claim: str, evidence: str) -> float:
    c_words = _content_tokens(claim)
    e_words = _content_tokens(evidence)
    if not c_words:
        return 0.0
    return round(len(c_words.intersection(e_words)) / len(c_words), 4)


@dataclass
class Tier1BatchSummary:
    """Measured Tier 1 run statistics including honest per-claim latency."""

    results: list[VerificationResult] = field(default_factory=list)
    ml_backend: str = "unavailable"
    avg_latency_ms: float = 0.0
    exceeds_50ms_target: bool = False


class Tier1Verifier:
    """Zero-LLM Tier 1 verification gate producing VerificationResult records."""

    def __init__(self, *, ml_models: Tier1MlModels | None = None) -> None:
        self._ml = ml_models if ml_models is not None else Tier1MlModels(enabled=True)

    def warmup(self) -> bool:
        """Pre-load local MiniLM + DeBERTa CPU weights so the first run does not stall."""
        return self._ml._ensure_loaded()

    def verify_claim(
        self,
        *,
        run_id: str,
        claim_id: str,
        statement: str,
        numeric_values: list[float],
        evidence_ids: list[str],
        evidence_map: dict[str, str],
        extra_text: str = "",
    ) -> tuple[VerificationResult, str]:
        """Verify one atomic claim with ZERO LLM calls and measure exact wall latency."""
        start = time.perf_counter()
        reasons: list[str] = []

        # 1. Indirect prompt-injection scan on raw text BEFORE normalization.
        scan = scan_untrusted_text(f"{statement} {extra_text}".strip())
        if scan.flagged:
            reasons.extend(f"injection:{code}" for code in scan.reason_codes)

        # 2. Schema & evidence-pointer check.
        matched_ids = [eid for eid in evidence_ids if eid in evidence_map]
        evidence_anchored = bool(matched_ids)
        schema_ok = bool(statement.strip()) and len(statement) <= 2000

        if not evidence_ids:
            reasons.append("missing_evidence_pointer")
        elif not matched_ids:
            reasons.append("dangling_evidence_pointer")

        if scan.flagged:
            latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
            return (
                VerificationResult(
                    claim_id=claim_id,
                    run_id=run_id,
                    tier=VerificationTier.TIER_1,
                    status=VerificationOutcome.REJECTED,
                    verifier_model=None,
                    nli_label=None,
                    nli_score=None,
                    semantic_similarity=None,
                    numeric_check_passed=False,
                    schema_check_passed=schema_ok,
                    evidence_anchored=evidence_anchored,
                    latency_ms=latency_ms,
                    tokens_used=0,
                    reason_codes=reasons[:25],
                    rationale=(
                        f"Rejected by Tier 1 injection scanner: {', '.join(scan.reason_codes)}."
                    ),
                ),
                "injection_scanner",
            )

        if not evidence_anchored:
            latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
            return (
                VerificationResult(
                    claim_id=claim_id,
                    run_id=run_id,
                    tier=VerificationTier.TIER_1,
                    status=VerificationOutcome.INSUFFICIENT_EVIDENCE,
                    verifier_model=None,
                    nli_label=None,
                    nli_score=None,
                    semantic_similarity=None,
                    numeric_check_passed=None,
                    schema_check_passed=schema_ok,
                    evidence_anchored=False,
                    latency_ms=latency_ms,
                    tokens_used=0,
                    reason_codes=reasons[:25],
                    rationale="No valid captured evidence snippet backs this claim.",
                ),
                "rules",
            )

        # Concatenate anchored evidence snippets strictly as premise data.
        premise = " ".join(evidence_map[eid] for eid in matched_ids)

        # 3. Rule-based numeric, unit, and polarity consistency check (focus snippet first).
        focused_premise = _select_best_evidence_snippet(scan.clean_text, premise)
        num_ok, num_reasons = check_numeric_and_polarity(
            claim_text=scan.clean_text,
            claim_numbers=numeric_values,
            evidence_text=premise,
        )
        # Catch symmetric polarity flip against the focused sentence even if other sources differ.
        if num_ok and focused_premise != premise:
            _, foc_reasons = check_numeric_and_polarity(
                claim_text=scan.clean_text,
                claim_numbers=[],
                evidence_text=focused_premise,
            )
            if "polarity_contradiction" in foc_reasons:
                num_ok = False
                num_reasons.append("polarity_contradiction")
        reasons.extend(num_reasons)

        # 4. Run NLI/embedding on focused source lines to avoid multi-source dilution.
        claim_lang = detect_language(scan.clean_text).primary_language
        focused_overlap = _token_overlap_score(scan.clean_text, focused_premise)
        claim_negated = bool(_NEGATION_RE.search(scan.clean_text))
        ev_negated = bool(_NEGATION_RE.search(focused_premise))
        negation_mismatch = claim_negated != ev_negated
        ml_sig = self._ml.score(claim=scan.clean_text, premise=focused_premise)
        sim_signal = ml_sig.similarity
        if claim_lang != "en":
            reasons.append("tier1_non_english_ml_limited")
        if ml_sig.backend_used != "hf_cpu":
            reasons.append("ml_backend_unavailable")
            sim_signal = focused_overlap

        # 5. Deterministic decision policy (model scores are signals, NEVER proof).
        if not num_ok:
            if "polarity_contradiction" in num_reasons or (
                "contradiction_or_byzantine_marker" in num_reasons
            ):
                outcome = VerificationOutcome.REJECTED
                rationale = (
                    "This claim contradicts your report (direction or contradiction detected)."
                )
            elif "date_mismatch" in num_reasons:
                outcome = VerificationOutcome.REJECTED
                rationale = "This date does not match your report."
            elif "currency_mismatch" in num_reasons:
                outcome = VerificationOutcome.REJECTED
                rationale = "This currency does not match your report."
            elif "unit_mismatch" in num_reasons:
                outcome = VerificationOutcome.REJECTED
                rationale = (
                    "This unit/scale (e.g. B vs M, lakh vs crore) does not match your report."
                )
            elif "metric_mismatch" in num_reasons:
                outcome = VerificationOutcome.REJECTED
                rationale = "This figure belongs to a different metric in your report."
            elif "period_mismatch" in num_reasons:
                outcome = VerificationOutcome.REJECTED
                rationale = "This figure is from a different period in your report."
            elif "unsupported_entity" in num_reasons:
                outcome = VerificationOutcome.REJECTED
                rationale = "No source sentence mentions this named person or product."
            else:
                outcome = VerificationOutcome.REJECTED
                rationale = (
                    "This number does not match your report (implicit derived values require "
                    "an explicit formula and grounded inputs)."
                )
        elif claim_lang != "en":
            # English-only MiniLM/DeBERTa must not auto-verify non-English claims.
            outcome = VerificationOutcome.NEEDS_REVIEW
            rationale = (
                "Deterministic numeric/polarity rules passed for non-English text, "
                "but Tier 1 ML models are English-only; routed to needs_review."
            )
        elif ml_sig.nli_label == NliLabel.CONTRADICTION and (ml_sig.nli_score or 0.0) >= 0.65:
            reasons.append("nli_contradiction")
            outcome = VerificationOutcome.REJECTED
            rationale = (
                f"Rejected by Tier 1 NLI signal ({NLI_MODEL_NAME}: contradiction "
                f"score={ml_sig.nli_score}). Signal only; verify if disputed."
            )
        elif ml_sig.backend_used == "hf_cpu" and (
            (
                ml_sig.nli_label == NliLabel.ENTAILMENT
                and (ml_sig.nli_score or 0.0) >= 0.60
                and (ml_sig.similarity or 0.0) >= 0.45
            )
            or (
                ml_sig.nli_label == NliLabel.ENTAILMENT
                and (ml_sig.nli_score or 0.0) >= 0.80
                and (ml_sig.similarity or 0.0) >= 0.30
            )
            or (
                focused_overlap >= 0.78
                and not negation_mismatch
                and ml_sig.nli_label != NliLabel.CONTRADICTION
                and (ml_sig.similarity or 0.0) >= 0.50
            )
        ):
            outcome = VerificationOutcome.VERIFIED
            rationale = (
                "Verified by Tier 1 (zero LLM): numeric/polarity rules passed, "
                f"snippet overlap={focused_overlap}, sim={ml_sig.similarity}, "
                f"nli={ml_sig.nli_label}:{ml_sig.nli_score}."
            )
        elif ml_sig.backend_used != "hf_cpu":
            # Transparent offline rule check when HF weights aren't loaded.
            if num_ok and (sim_signal or 0.0) >= 0.25:
                outcome = VerificationOutcome.NEEDS_REVIEW
                rationale = (
                    "Numeric/evidence rules passed, but HF MiniLM/DeBERTa models were unavailable; "
                    "routed to needs_review instead of claiming ML verification."
                )
            else:
                outcome = VerificationOutcome.NEEDS_REVIEW
                reasons.append("low_lexical_overlap")
                rationale = (
                    "HF MiniLM/DeBERTa models unavailable and lexical overlap was low; "
                    "routed to needs_review."
                )
        else:
            reasons.append("nli_uncertain_or_low_similarity")
            outcome = VerificationOutcome.NEEDS_REVIEW
            rationale = (
                f"Tier 1 flagged uncertainty (sim={ml_sig.similarity}, "
                f"nli={ml_sig.nli_label}:{ml_sig.nli_score}). Escalate to Tier 2 or human review."
            )

        latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
        return (
            VerificationResult(
                claim_id=claim_id,
                run_id=run_id,
                tier=VerificationTier.TIER_1,
                status=outcome,
                verifier_model=None,
                nli_label=ml_sig.nli_label,
                nli_score=ml_sig.nli_score,
                semantic_similarity=sim_signal,
                numeric_check_passed=num_ok,
                schema_check_passed=schema_ok,
                evidence_anchored=evidence_anchored,
                latency_ms=latency_ms,
                tokens_used=0,
                reason_codes=reasons[:25],
                rationale=rationale,
            ),
            ml_sig.backend_used,
        )

    def verify_claims_batch(
        self,
        *,
        run_id: str,
        items: list[tuple[str, str, list[float], list[str]]],
        evidence_map: dict[str, str],
        ml_cache: dict[tuple[str, str], MlSignals] | None = None,
    ) -> list[tuple[VerificationResult, str]]:
        """Verify multiple claims in one vectorized ML batch, skipping rule-rejected items."""
        if not items:
            return []
        cache = ml_cache if ml_cache is not None else {}
        prepared: list[dict[str, Any]] = []
        outputs: list[tuple[VerificationResult, str] | None] = [None] * len(items)
        uncached_pairs: list[tuple[str, str]] = []
        uncached_set: set[tuple[str, str]] = set()

        for idx, (claim_id, statement, numeric_values, evidence_ids) in enumerate(items):
            t0 = time.perf_counter()
            reasons: list[str] = []
            scan = scan_untrusted_text(statement.strip())
            if scan.flagged:
                reasons.extend(f"injection:{code}" for code in scan.reason_codes)
            matched_ids = [eid for eid in evidence_ids if eid in evidence_map]
            evidence_anchored = bool(matched_ids)
            schema_ok = bool(statement.strip()) and len(statement) <= 2000
            if not evidence_ids:
                reasons.append("missing_evidence_pointer")
            elif not matched_ids:
                reasons.append("dangling_evidence_pointer")

            if scan.flagged:
                outputs[idx] = (
                    VerificationResult(
                        claim_id=claim_id,
                        run_id=run_id,
                        tier=VerificationTier.TIER_1,
                        status=VerificationOutcome.REJECTED,
                        verifier_model=None,
                        nli_label=None,
                        nli_score=None,
                        semantic_similarity=None,
                        numeric_check_passed=False,
                        schema_check_passed=schema_ok,
                        evidence_anchored=evidence_anchored,
                        latency_ms=round((time.perf_counter() - t0) * 1000.0, 3),
                        tokens_used=0,
                        reason_codes=reasons[:25],
                        rationale=(
                            f"Rejected by Tier 1 injection scanner: {', '.join(scan.reason_codes)}."
                        ),
                    ),
                    "injection_scanner",
                )
                continue
            if not evidence_anchored:
                outputs[idx] = (
                    VerificationResult(
                        claim_id=claim_id,
                        run_id=run_id,
                        tier=VerificationTier.TIER_1,
                        status=VerificationOutcome.INSUFFICIENT_EVIDENCE,
                        verifier_model=None,
                        nli_label=None,
                        nli_score=None,
                        semantic_similarity=None,
                        numeric_check_passed=None,
                        schema_check_passed=schema_ok,
                        evidence_anchored=False,
                        latency_ms=round((time.perf_counter() - t0) * 1000.0, 3),
                        tokens_used=0,
                        reason_codes=reasons[:25],
                        rationale="No valid captured evidence snippet backs this claim.",
                    ),
                    "rules",
                )
                continue

            premise = " ".join(evidence_map[eid] for eid in matched_ids)
            focused_premise = _select_best_evidence_snippet(scan.clean_text, premise)
            num_ok, num_reasons = check_numeric_and_polarity(
                claim_text=scan.clean_text,
                claim_numbers=numeric_values,
                evidence_text=premise,
            )
            if num_ok and focused_premise != premise:
                _, foc_reasons = check_numeric_and_polarity(
                    claim_text=scan.clean_text,
                    claim_numbers=[],
                    evidence_text=focused_premise,
                )
                if "polarity_contradiction" in foc_reasons:
                    num_ok = False
                    num_reasons.append("polarity_contradiction")
            reasons.extend(num_reasons)

            # Skip expensive MiniLM + DeBERTa calls when deterministic rules already rejected!
            if not num_ok:
                if "polarity_contradiction" in num_reasons or (
                    "contradiction_or_byzantine_marker" in num_reasons
                ):
                    rationale = (
                        "This claim contradicts your report (direction or contradiction detected)."
                    )
                elif "date_mismatch" in num_reasons:
                    rationale = "This date does not match your report."
                elif "currency_mismatch" in num_reasons:
                    rationale = "This currency does not match your report."
                elif "unit_mismatch" in num_reasons:
                    rationale = (
                        "This unit/scale (e.g. B vs M, lakh vs crore) does not match your report."
                    )
                elif "metric_mismatch" in num_reasons:
                    rationale = "This figure belongs to a different metric in your report."
                elif "period_mismatch" in num_reasons:
                    rationale = "This figure is from a different period in your report."
                elif "unsupported_entity" in num_reasons:
                    rationale = "No source sentence mentions this named person or product."
                else:
                    rationale = (
                        "This number does not match your report (implicit derived values require "
                        "an explicit formula and grounded inputs)."
                    )
                outputs[idx] = (
                    VerificationResult(
                        claim_id=claim_id,
                        run_id=run_id,
                        tier=VerificationTier.TIER_1,
                        status=VerificationOutcome.REJECTED,
                        verifier_model=None,
                        nli_label=None,
                        nli_score=None,
                        semantic_similarity=None,
                        numeric_check_passed=False,
                        schema_check_passed=schema_ok,
                        evidence_anchored=True,
                        latency_ms=round((time.perf_counter() - t0) * 1000.0, 3),
                        tokens_used=0,
                        reason_codes=reasons[:25],
                        rationale=rationale,
                    ),
                    "rules",
                )
                continue

            pair_key = (scan.clean_text, focused_premise)
            if pair_key not in cache and pair_key not in uncached_set:
                uncached_set.add(pair_key)
                uncached_pairs.append(pair_key)
            prepared.append(
                {
                    "idx": idx,
                    "claim_id": claim_id,
                    "clean_text": scan.clean_text,
                    "focused_premise": focused_premise,
                    "pair_key": pair_key,
                    "reasons": reasons,
                    "schema_ok": schema_ok,
                    "t0": t0,
                }
            )

        ml_batch_ms = 0.0
        if uncached_pairs:
            t_ml = time.perf_counter()
            scored = self._ml.score_batch(uncached_pairs)
            ml_batch_ms = (time.perf_counter() - t_ml) * 1000.0
            for pair_key, sig in zip(uncached_pairs, scored, strict=True):
                cache[pair_key] = sig

        per_item_ml_ms = ml_batch_ms / len(prepared) if prepared else 0.0
        for rec in prepared:
            ml_sig = cache[rec["pair_key"]]
            reasons = list(rec["reasons"])
            focused_overlap = _token_overlap_score(rec["clean_text"], rec["focused_premise"])
            negation_mismatch = bool(_NEGATION_RE.search(rec["clean_text"])) != bool(
                _NEGATION_RE.search(rec["focused_premise"])
            )
            sim_signal = ml_sig.similarity
            if ml_sig.backend_used != "hf_cpu":
                reasons.append("ml_backend_unavailable")
                sim_signal = focused_overlap

            if ml_sig.nli_label == NliLabel.CONTRADICTION and (ml_sig.nli_score or 0.0) >= 0.65:
                reasons.append("nli_contradiction")
                outcome = VerificationOutcome.REJECTED
                rationale = (
                    f"Rejected by Tier 1 NLI signal ({NLI_MODEL_NAME}: contradiction "
                    f"score={ml_sig.nli_score}). Signal only; verify if disputed."
                )
            elif ml_sig.backend_used == "hf_cpu" and (
                (
                    ml_sig.nli_label == NliLabel.ENTAILMENT
                    and (ml_sig.nli_score or 0.0) >= 0.60
                    and (ml_sig.similarity or 0.0) >= 0.45
                )
                or (
                    ml_sig.nli_label == NliLabel.ENTAILMENT
                    and (ml_sig.nli_score or 0.0) >= 0.80
                    and (ml_sig.similarity or 0.0) >= 0.30
                )
                or (
                    focused_overlap >= 0.78
                    and not negation_mismatch
                    and ml_sig.nli_label != NliLabel.CONTRADICTION
                    and (ml_sig.similarity or 0.0) >= 0.50
                )
            ):
                outcome = VerificationOutcome.VERIFIED
                rationale = (
                    "Verified by Tier 1 (zero LLM): numeric/polarity rules passed, "
                    f"snippet overlap={focused_overlap}, sim={ml_sig.similarity}, "
                    f"nli={ml_sig.nli_label}:{ml_sig.nli_score}."
                )
            elif ml_sig.backend_used != "hf_cpu":
                if (sim_signal or 0.0) >= 0.25:
                    outcome = VerificationOutcome.NEEDS_REVIEW
                    rationale = (
                        "Numeric/evidence rules passed, but HF MiniLM/DeBERTa models were "
                        "unavailable; routed to needs_review instead of claiming ML verification."
                    )
                else:
                    outcome = VerificationOutcome.NEEDS_REVIEW
                    reasons.append("low_lexical_overlap")
                    rationale = (
                        "HF MiniLM/DeBERTa models unavailable and lexical overlap was low; "
                        "routed to needs_review."
                    )
            else:
                reasons.append("nli_uncertain_or_low_similarity")
                outcome = VerificationOutcome.NEEDS_REVIEW
                rationale = (
                    f"Tier 1 flagged uncertainty (sim={ml_sig.similarity}, "
                    f"nli={ml_sig.nli_label}:{ml_sig.nli_score}). "
                    "Escalate to Tier 2 or human review."
                )

            outputs[rec["idx"]] = (
                VerificationResult(
                    claim_id=rec["claim_id"],
                    run_id=run_id,
                    tier=VerificationTier.TIER_1,
                    status=outcome,
                    verifier_model=None,
                    nli_label=ml_sig.nli_label,
                    nli_score=ml_sig.nli_score,
                    semantic_similarity=sim_signal,
                    numeric_check_passed=True,
                    schema_check_passed=rec["schema_ok"],
                    evidence_anchored=True,
                    latency_ms=round(per_item_ml_ms, 3),
                    tokens_used=0,
                    reason_codes=reasons[:25],
                    rationale=rationale,
                ),
                ml_sig.backend_used,
            )

        return [item for item in outputs if item is not None]
