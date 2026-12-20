"""Create AgentGuard core 15-table schema.

Revision ID: 0001_initial_schema
Revises: None
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

import app.models  # noqa: F401
from alembic import op
from app.database.base import Base

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create all 15 tables with keys, unique/check constraints, indexes, and JSONB."""
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)


def downgrade() -> None:
    """Drop all 15 tables in reverse foreign-key dependency order."""
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind, checkfirst=True)
