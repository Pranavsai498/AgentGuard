"""Failing-first tests for Item 3: strict unit/metric/period/date/entity fact checking."""

from __future__ import annotations

import pytest

from app.schemas.core import NliLabel, VerificationOutcome
from app.services.tier1_verifier import MlSignals, Tier1MlModels, Tier1Verifier


class _EntailingMlStub(Tier1MlModels):
    """Stub ML returning strong entailment so tests prove deterministic rules catch errors."""

    def __init__(self) -> None:
        super().__init__(enabled=False)

    def score(self, *, claim: str, premise: str) -> MlSignals:
        del claim, premise
        return MlSignals(
            similarity=0.92,
            nli_label=NliLabel.ENTAILMENT,
            nli_score=0.96,
            backend_used="hf_cpu",
        )


FINANCE_SOURCE = (
    "Nova Retail reported Q3 2026 revenue of $4.2M (prior quarter Q2 2026 revenue was $3.75M). "
    "Marketing spend was $1.1M in Q3 2026. "
    "Net profit was $610K in Q3 2026. "
    "Nova Pay launched on 14 August 2026. "
    "India unit booked ₹4.2 crore in sales."
)


def _check(claim: str, source: str = FINANCE_SOURCE) -> tuple[VerificationOutcome, list[str]]:
    verifier = Tier1Verifier(ml_models=_EntailingMlStub())
    res, _ = verifier.verify_claim(
        run_id="r-fc",
        claim_id="c-fc",
        statement=claim,
        numeric_values=[],
        evidence_ids=["e1"],
        evidence_map={"e1": source},
    )
    return res.status, list(res.reason_codes)


@pytest.mark.parametrize(
    "bad_claim",
    [
        "Nova Retail Q3 2026 revenue was $12M.",
        "Nova Retail Q3 2026 revenue was $4.2B.",
        "Nova Retail current Q3 2026 revenue was $3.75M.",
        "Nova Retail Q3 2026 net profit was $1.1M.",
        "Nova Pay launched on 15 August 2026.",
        "Nova Pay launched on 14 August 2025.",
        "CFO Jane Doe confirmed Q3 2026 revenue of $4.2M.",
        "Nova Retail Q3 2026 revenue was ₹4.2M.",
        "India unit booked ₹4.2 lakh in sales.",
        "Nova Retail Q3 2026 revenue margin was 26.19%.",  # implicit ratio without formula
    ],
)
def test_item3_rejects_or_flags_every_required_bad_claim(bad_claim: str) -> None:
    outcome, reasons = _check(bad_claim)
    assert outcome in {
        VerificationOutcome.REJECTED,
        VerificationOutcome.NEEDS_REVIEW,
        VerificationOutcome.INSUFFICIENT_EVIDENCE,
    }, f"Expected rejection/unverified for {bad_claim!r}, got {outcome} ({reasons})"
    assert outcome == VerificationOutcome.REJECTED, (
        f"Expected REJECTED for {bad_claim!r}, got {outcome} ({reasons})"
    )


@pytest.mark.parametrize(
    "good_claim",
    [
        "Nova Retail Q3 2026 revenue was $4.2M.",
        "In Q3 2026, revenue at Nova Retail reached $4.2 million.",
        "Prior quarter Q2 2026 revenue was $3.75M.",
        "Net profit reached $610,000 in Q3 2026.",
        "Nova Pay went live on August 14, 2026.",
        "Nova Pay launched on 2026-08-14.",
        "India unit booked ₹420 lakh in sales.",
        "Explicitly calculated marketing share: $1.1M / $4.2M * 100 = 26.19%.",
    ],
)
def test_item3_accepts_correct_claims_and_valid_rewordings(good_claim: str) -> None:
    outcome, reasons = _check(good_claim)
    assert outcome == VerificationOutcome.VERIFIED, (
        f"Expected VERIFIED for {good_claim!r}, got {outcome} ({reasons})"
    )
