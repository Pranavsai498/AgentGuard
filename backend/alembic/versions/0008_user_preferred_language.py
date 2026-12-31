"""Add preferred_language column to user_profiles for multilingual UI persistence.

Revision ID: 0008_user_preferred_language
Revises: 0007_tighten_default_quotas
Create Date: 2026-12-31
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0008_user_preferred_language"
down_revision: str | None = "0007_tighten_default_quotas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add preferred_language (default 'en') to user_profiles if absent."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "user_profiles" not in set(inspector.get_table_names()):
        return
    cols = {col["name"] for col in inspector.get_columns("user_profiles")}
    if "preferred_language" not in cols:
        op.add_column(
            "user_profiles",
            sa.Column(
                "preferred_language",
                sa.String(length=8),
                nullable=False,
                server_default="en",
            ),
        )
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint
                    WHERE conname = 'ck_user_profiles_preferred_language_valid'
                ) THEN
                    ALTER TABLE user_profiles
                    ADD CONSTRAINT ck_user_profiles_preferred_language_valid
                    CHECK (preferred_language IN ('en','te','hi','ta'));
                END IF;
            END $$;
            """
        )


def downgrade() -> None:
    """Drop preferred_language constraint and column cleanly."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cols = {col["name"] for col in inspector.get_columns("user_profiles")}
    if bind.dialect.name == "postgresql":
        op.execute(
            "ALTER TABLE user_profiles "
            "DROP CONSTRAINT IF EXISTS ck_user_profiles_preferred_language_valid;"
        )
        if "preferred_language" in cols:
            op.drop_column("user_profiles", "preferred_language")
        return

    if "preferred_language" in cols:
        checks = {ck.get("name") for ck in inspector.get_check_constraints("user_profiles")}
        with op.batch_alter_table("user_profiles") as batch_op:
            if "ck_user_profiles_preferred_language_valid" in checks:
                batch_op.drop_constraint("preferred_language_valid", type_="check")
            batch_op.drop_column("preferred_language")
