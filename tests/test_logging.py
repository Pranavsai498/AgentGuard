"""Tests for structured JSON logging and secret-redaction filter."""

from __future__ import annotations

import json
import logging

from app.core.logging import REDACTED, JsonLogFormatter, SecretRedactionFilter, redact_text


def test_redact_text_scrubs_exact_and_pattern_secrets() -> None:
    exact = ("my-super-secret-value-99",)
    fake_google = "AIza" + "SyDummyTestKeyValue1234567890"
    fake_openai = "sk" + "-test1234567890abcdef1234"
    fake_jwt = "eyJ" + "hbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxMjMifQ." + "sig1234567890"
    raw = (
        "Using key=my-super-secret-value-99 "
        "Authorization: Bearer abc.def.ghi "
        f"google={fake_google} "
        f"openai={fake_openai} "
        f"jwt={fake_jwt} "
        "dsn=postgresql://admin:hunter2@db.local:5432/agentguard "
        "password=topsecretvalue"
    )
    cleaned = redact_text(raw, exact_secrets=exact)
    assert "my-super-secret-value-99" not in cleaned
    assert "abc.def.ghi" not in cleaned
    assert fake_google not in cleaned
    assert fake_openai not in cleaned
    assert "eyJhbGciOiJIUzI1NiJ9" not in cleaned
    assert "hunter2" not in cleaned
    assert "topsecretvalue" not in cleaned
    assert REDACTED in cleaned


def test_filter_and_json_formatter_redact_args_and_extra_fields() -> None:
    secret = "exact-configured-secret-xyz"
    fake_arg_key = "sk" + "-abcdefghijklmnopqrstuvwxyz1234"
    filt = SecretRedactionFilter(exact_secrets=(secret,))
    formatter = JsonLogFormatter(exact_secrets=(secret,))

    record = logging.LogRecord(
        name="agentguard.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=10,
        msg="Connected with token %s and %s",
        args=(fake_arg_key, secret),
        exc_info=None,
    )
    record.api_key = "should-be-masked"
    record.nested = {"authorization": "Bearer secret-tok", "safe": "ok"}

    assert filt.filter(record) is True
    output = formatter.format(record)
    parsed = json.loads(output)

    assert secret not in output
    assert fake_arg_key not in output
    assert "should-be-masked" not in output
    assert "secret-tok" not in output
    assert parsed["extra"]["api_key"] == REDACTED
    assert parsed["extra"]["nested"]["authorization"] == REDACTED
    assert parsed["extra"]["nested"]["safe"] == "ok"
