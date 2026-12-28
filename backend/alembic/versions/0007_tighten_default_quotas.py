"""Tighten unrestricted default usage_quotas rows to safe caps.

Revision ID: 0007_tighten_default_quotas
Revises: 0006_stored_sources
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0007_tighten_default_quotas"
down_revision: str | None = "0006_stored_sources"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SAFE_RUNS_PER_DAY = 50
_SAFE_TOKENS_PER_RUN = 20_000
_SAFE_URL_FETCHES_PER_DAY = 100
_SAFE_MAX_FILE_BYTES = 4 * 1024 * 1024
_SAFE_RATE_LIMIT_PER_MIN = 60


def upgrade() -> None:
    """Update existing unrestricted quota rows to finite budget caps."""
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    if "usage_quotas" not in existing:
        return

    usage_quotas = sa.table(
        "usage_quotas",
        sa.column("runs_per_day", sa.Integer()),
        sa.column("tokens_per_run", sa.Integer()),
        sa.column("max_file_bytes", sa.Integer()),
        sa.column("max_url_fetches_per_day", sa.Integer()),
        sa.column("rate_limit_per_minute", sa.Integer()),
    )
    op.execute(
        usage_quotas.update()
        .where(usage_quotas.c.runs_per_day >= 1_000_000)
        .values(runs_per_day=_SAFE_RUNS_PER_DAY)
    )
    op.execute(
        usage_quotas.update()
        .where(usage_quotas.c.tokens_per_run >= 1_000_000)
        .values(tokens_per_run=_SAFE_TOKENS_PER_RUN)
    )
    op.execute(
        usage_quotas.update()
        .where(usage_quotas.c.max_url_fetches_per_day >= 1_000_000)
        .values(max_url_fetches_per_day=_SAFE_URL_FETCHES_PER_DAY)
    )
    op.execute(
        usage_quotas.update()
        .where(usage_quotas.c.max_file_bytes > _SAFE_MAX_FILE_BYTES)
        .values(max_file_bytes=_SAFE_MAX_FILE_BYTES)
    )
    op.execute(
        usage_quotas.update()
        .where(usage_quotas.c.rate_limit_per_minute >= 500)
        .values(rate_limit_per_minute=_SAFE_RATE_LIMIT_PER_MIN)
    )


def downgrade() -> None:
    """Irreversible policy tightening; keep finite safe quotas on downgrade."""
    return
