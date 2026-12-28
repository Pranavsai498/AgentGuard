"""Per-organization customer quota management and daily reset helpers."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import UsageQuota

UNLIMITED_RUNS_THRESHOLD = 1_000_000
DEFAULT_RUNS_PER_DAY = 50
DEFAULT_TOKENS_PER_RUN = 20_000
DEFAULT_MAX_URL_FETCHES_PER_DAY = 100
DEFAULT_RATE_LIMIT_PER_MINUTE = 60
DEFAULT_MAX_FILE_BYTES = 4 * 1024 * 1024  # 4 MB ceiling aligned with serverless upload limits


class QuotaExceededError(RuntimeError):
    """Raised when an organization exceeds its daily run, URL fetch, or file quota."""


def _today_utc() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def get_or_create_quota(db: Session, org_id: str) -> UsageQuota:
    """Fetch org quota, lazily creating defaults or rolling over daily counters."""
    today = _today_utc()
    quota = db.execute(select(UsageQuota).where(UsageQuota.org_id == org_id)).scalar_one_or_none()
    if quota is None:
        quota = UsageQuota(
            org_id=org_id,
            usage_date=today,
            runs_per_day=DEFAULT_RUNS_PER_DAY,
            tokens_per_run=DEFAULT_TOKENS_PER_RUN,
            max_file_bytes=DEFAULT_MAX_FILE_BYTES,
            max_url_fetches_per_day=DEFAULT_MAX_URL_FETCHES_PER_DAY,
            rate_limit_per_minute=DEFAULT_RATE_LIMIT_PER_MINUTE,
            runs_used_today=0,
            url_fetches_used_today=0,
            tokens_used_total=0,
        )
        db.add(quota)
        db.flush()
        return quota

    if quota.usage_date != today:
        quota.usage_date = today
        quota.runs_used_today = 0
        quota.url_fetches_used_today = 0
        db.flush()
    return quota


def consume_run_quota(db: Session, org_id: str) -> UsageQuota:
    """Increment daily runs counter or raise QuotaExceededError when capped."""
    quota = get_or_create_quota(db, org_id)
    if (
        quota.runs_per_day < UNLIMITED_RUNS_THRESHOLD
        and quota.runs_used_today >= quota.runs_per_day
    ):
        raise QuotaExceededError(
            f"Daily run quota reached ({quota.runs_used_today}/{quota.runs_per_day})."
        )
    quota.runs_used_today += 1
    db.flush()
    return quota


def consume_url_fetch_quota(db: Session, org_id: str) -> UsageQuota:
    """Increment daily URL fetch counter (uncapped when threshold is unlimited)."""
    quota = get_or_create_quota(db, org_id)
    if (
        quota.max_url_fetches_per_day < UNLIMITED_RUNS_THRESHOLD
        and quota.url_fetches_used_today >= quota.max_url_fetches_per_day
    ):
        raise QuotaExceededError(
            f"Daily URL fetch quota reached "
            f"({quota.url_fetches_used_today}/{quota.max_url_fetches_per_day})."
        )
    quota.url_fetches_used_today += 1
    db.flush()
    return quota


def record_tokens_used(db: Session, org_id: str, tokens: int) -> None:
    """Accumulate cumulative token usage for an organization."""
    if tokens <= 0:
        return
    quota = get_or_create_quota(db, org_id)
    quota.tokens_used_total += tokens
    db.flush()
