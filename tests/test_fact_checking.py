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
    "Monthly churn was 3.1% and YoY revenue growth was 12%. "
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
        "Revenue was $3.75M.",  # omits period, belongs to prior quarter Q2 2026
        "Monthly churn was 12%.",  # growth figure misattributed as churn
        "Revenue was $4.2M and monthly churn was 12%.",  # compound claim masking mismatch
        "Nova Retail Q3 2026 net profit was $1.1M.",
        "Operating margin was 74.5%.",  # distinct metric (also tested below)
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
        "Revenue was $4.2M.",
        "In Q3 2026, revenue at Nova Retail reached $4.2 million.",
        "Prior quarter Q2 2026 revenue was $3.75M.",
        "Last quarter revenue was $3.75M.",
        "Monthly churn was 3.1%.",
        "YoY revenue growth was 12%.",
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


def test_item3_rejects_omitted_older_period_and_distinct_margin_metric() -> None:
    # Even without the word "prior", Q2 2026 is older than Q3 2026 in actuals.
    two_quarters = "Q2 2026 revenue was $3.75M. Q3 2026 revenue was $4.2M."
    out1, reasons1 = _check("Revenue was $3.75M.", source=two_quarters)
    assert out1 == VerificationOutcome.REJECTED, f"Got {out1} ({reasons1})"
    assert "period_mismatch" in reasons1

    out_ok, reasons_ok = _check("Q2 2026 revenue was $3.75M.", source=two_quarters)
    assert out_ok == VerificationOutcome.VERIFIED, f"Got {out_ok} ({reasons_ok})"

    # Q4 guidance must NOT make Q3 actuals look historical.
    with_guidance = (
        "Acme Cloud Q3 2026 revenue was $120.0M and Q4 2026 guidance is $126.0M-$132.0M."
    )
    out_curr, reasons_curr = _check("Revenue was $120.0M.", source=with_guidance)
    assert out_curr == VerificationOutcome.VERIFIED, f"Got {out_curr} ({reasons_curr})"

    # Distinct margins (operating vs gross) must not interchange.
    margins_src = "Gross margin was 74.5%, while operating income was $18.0M."
    out_m, reasons_m = _check("Operating margin was 74.5%.", source=margins_src)
    assert out_m == VerificationOutcome.REJECTED, f"Got {out_m} ({reasons_m})"
    assert "metric_mismatch" in reasons_m

    # Growth inside the same clause as churn (separate sub-clauses) must not pass as churn.
    packed_src = "Monthly churn was 3.1%, YoY revenue growth was 12%, gross margin was 74.5%."
    out_c, reasons_c = _check("Monthly churn was 12%.", source=packed_src)
    assert out_c == VerificationOutcome.REJECTED, f"Got {out_c} ({reasons_c})"
    assert "metric_mismatch" in reasons_c
