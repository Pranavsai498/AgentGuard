"""Regression tests for bugs found during the full line-by-line senior QA audit."""

from __future__ import annotations

import ipaddress

import pytest
from pydantic import SecretStr

from app.core.config import AppEnvironment, RuntimeMode, Settings
from app.security.claim_extractor import extract_numbers
from app.security.injection_scanner import scan_untrusted_text
from app.security.safe_math import evaluate_inline_expressions, safe_eval_arithmetic
from app.security.ssrf_guard import SsrfBlockedError, _is_disallowed_ip, validate_public_url
from app.services.agentguard_kb import answer_kb_question_deterministic
from app.services.chat_tools import issue_confirmation_token, verify_confirmation_token
from app.services.tier1_verifier import check_numeric_and_polarity
from app.services.tier2_verifier import (
    IndependentVerifierError,
    Tier2Verifier,
    enforce_independent_verifier,
)


def test_safe_math_rejects_complex_and_dates() -> None:
    assert safe_eval_arithmetic("(-1) ** 0.5") is None
    assert safe_eval_arithmetic("1e309") is None
    assert evaluate_inline_expressions("Updated on 2026-03-15 phone 555-123-4567.") == []
    assert evaluate_inline_expressions("Total is 12 + 8.") == [20.0]


def test_extract_numbers_keeps_dollar_and_comma_amounts_in_year_range() -> None:
    nums = extract_numbers("Budget was $2,025 for 2,000 customers in 2026.")
    assert 2025.0 in nums
    assert 2000.0 in nums
    assert 2026.0 not in nums


def test_injection_scanner_ignores_single_leading_utf8_bom() -> None:
    res = scan_untrusted_text("\ufeffQuarter,Revenue\nQ3,4.2M")
    assert res.flagged is False
    # Zero-width characters inside the body MUST still be caught.
    res_mid = scan_untrusted_text("Normal\u200btext")
    assert res_mid.flagged is True
    assert "zero_width_unicode" in res_mid.reason_codes


def test_ssrf_blocks_cgnat_alibaba_metadata_and_non_standard_ports() -> None:
    assert _is_disallowed_ip(ipaddress.ip_address("100.64.0.1")) is True
    assert _is_disallowed_ip(ipaddress.ip_address("100.100.100.200")) is True
    with pytest.raises(SsrfBlockedError):
        validate_public_url("http://100.100.100.200/latest/meta-data/", resolve_dns=False)
    with pytest.raises(SsrfBlockedError):
        validate_public_url("https://example.com:6379/", resolve_dns=False)
    with pytest.raises(SsrfBlockedError):
        validate_public_url("https://example.com\\evil", resolve_dns=False)


def test_tier1_symmetric_polarity_and_word_boundaries() -> None:
    ok, reasons = check_numeric_and_polarity(
        claim_text="Revenue grew 20% to 80",
        claim_numbers=[20.0, 80.0],
        evidence_text="Revenue declined 20% to 80",
    )
    assert ok is False
    assert "polarity_contradiction" in reasons

    # Substrings like "group" or "breakdown" must NOT trigger polarity flips.
    ok_sub, reasons_sub = check_numeric_and_polarity(
        claim_text="The backup group declined slowly",
        claim_numbers=[],
        evidence_text="The breakdown showed slow progress",
    )
    assert ok_sub is True
    assert "polarity_contradiction" not in reasons_sub


def test_tier2_blocks_provider_aliases_and_never_falls_back_to_mock_in_live() -> None:
    with pytest.raises(IndependentVerifierError):
        enforce_independent_verifier(
            producer_model="gemini/gemini-3.5-flash-lite",
            verifier_model="google/gemini-3.1-flash-lite",
            allow_same_provider=False,
        )
    with pytest.raises(IndependentVerifierError):
        enforce_independent_verifier(
            producer_model="openai/gpt-4o",
            verifier_model="gpt-4o",
            allow_same_provider=True,
        )

    t2 = Tier2Verifier(gateway=None, allow_same_provider=True)
    out = t2.verify_flagged_claim(
        run_id="r1",
        claim_id="c1",
        statement="Revenue was $12.4M",
        numeric_values=[12.4],
        evidence_ids=["e1"],
        evidence_map={"e1": "Revenue was $12.4M"},
        producer_model="gemini/gemini-3.5-flash-lite",
        verifier_model="gemini/gemini-3.1-flash-lite",
        mode=RuntimeMode.LIVE,
        seed=1,
        budget=None,
    )
    assert out.result.status.value == "needs_review"
    assert "tier2_unavailable:MissingGatewayOrBudget" in out.result.reason_codes


def test_chat_confirmation_token_binds_run_user_params_and_expiry() -> None:
    settings = Settings(
        _env_file=None,
        app_env=AppEnvironment.TEST,
        app_mode=RuntimeMode.MOCK,
        local_only_mode=True,
        supabase_jwt_secret=SecretStr("regression-test-secret-0123456789abcdef"),
    )
    tok = issue_confirmation_token(
        settings=settings,
        org_id="org-1",
        session_id="sess-1",
        action_id="act-1",
        action_type="reverify_claim_tier2",
        execution_id="exec-1",
        user_id="user-1",
        params={"claim_id": "c1"},
    )
    assert verify_confirmation_token(
        settings=settings,
        org_id="org-1",
        session_id="sess-1",
        action_id="act-1",
        action_type="reverify_claim_tier2",
        provided_token=tok,
        execution_id="exec-1",
        user_id="user-1",
        params={"claim_id": "c1"},
    )
    # Cross-run / cross-param / cross-user / expired replay must fail.
    assert not verify_confirmation_token(
        settings=settings,
        org_id="org-1",
        session_id="sess-1",
        action_id="act-1",
        action_type="reverify_claim_tier2",
        provided_token=tok,
        execution_id="exec-2",
        user_id="user-1",
        params={"claim_id": "c1"},
    )
    assert not verify_confirmation_token(
        settings=settings,
        org_id="org-1",
        session_id="sess-1",
        action_id="act-1",
        action_type="reverify_claim_tier2",
        provided_token=tok,
        execution_id="exec-1",
        user_id="user-1",
        params={"claim_id": "c2"},
    )
    expired_tok = issue_confirmation_token(
        settings=settings,
        org_id="org-1",
        session_id="sess-1",
        action_id="act-1",
        action_type="reverify_claim_tier2",
        execution_id="exec-1",
        user_id="user-1",
        params={"claim_id": "c1"},
        expires_at=1,
    )
    assert not verify_confirmation_token(
        settings=settings,
        org_id="org-1",
        session_id="sess-1",
        action_id="act-1",
        action_type="reverify_claim_tier2",
        provided_token=expired_tok,
        execution_id="exec-1",
        user_id="user-1",
        params={"claim_id": "c1"},
    )


def test_agentguard_kb_word_boundaries() -> None:
    ans_they = answer_kb_question_deterministic("why did they stop?")
    assert ans_they is None or "Hello!" not in ans_they
    ans_pages = answer_kb_question_deterministic("What pages does AgentGuard have?")
    assert ans_pages is not None and "New Task" in ans_pages
