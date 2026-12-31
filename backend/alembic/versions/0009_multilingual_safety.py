"""Multilingual safety schema: detected_language columns, localized_explanations, voice_reports.

Revision ID: 0009_multilingual_safety
Revises: 0008_user_preferred_language
Create Date: 2026-12-31
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0009_multilingual_safety"
down_revision: str | None = "0008_user_preferred_language"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add detected_language to claims/stored_sources and create explanation/voice tables."""
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())

    for table in ("claims", "stored_sources"):
        if table in existing:
            cols = {c["name"] for c in inspector.get_columns(table)}
            if "detected_language" not in cols:
                op.add_column(
                    table,
                    sa.Column(
                        "detected_language",
                        sa.String(length=8),
                        nullable=False,
                        server_default="en",
                    ),
                )

    if "localized_explanations" not in existing:
        op.create_table(
            "localized_explanations",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column(
                "org_id",
                sa.String(length=64),
                sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "claim_id",
                sa.String(length=64),
                sa.ForeignKey("claims.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("target_language", sa.String(length=8), nullable=False),
            sa.Column("explanation_mode", sa.String(length=16), nullable=False),
            sa.Column("explanation_text", sa.Text(), nullable=False),
            sa.Column("explanation_version", sa.String(length=16), nullable=False),
            sa.Column(
                "translation_uncertain", sa.Boolean(), nullable=False, server_default=sa.false()
            ),
            sa.Column("ai_translated", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("model_used", sa.String(length=128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint(
                "org_id",
                "claim_id",
                "target_language",
                "explanation_mode",
                "explanation_version",
                name="uq_loc_expl_claim_lang_mode_ver",
            ),
            sa.CheckConstraint("target_language IN ('en','te','hi','ta')", name="lang_valid"),
            sa.CheckConstraint("explanation_mode IN ('simple','technical')", name="mode_valid"),
        )
        op.create_index("ix_localized_explanations_org_id", "localized_explanations", ["org_id"])
        op.create_index(
            "ix_localized_explanations_claim_id", "localized_explanations", ["claim_id"]
        )
        op.create_index("ix_loc_expl_org_claim", "localized_explanations", ["org_id", "claim_id"])

    if "voice_reports" not in existing:
        op.create_table(
            "voice_reports",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column(
                "org_id",
                sa.String(length=64),
                sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "created_by",
                sa.String(length=64),
                sa.ForeignKey("user_profiles.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "workflow_execution_id",
                sa.String(length=64),
                sa.ForeignKey("workflow_executions.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "claim_id",
                sa.String(length=64),
                sa.ForeignKey("claims.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("original_transcript", sa.Text(), nullable=False),
            sa.Column(
                "detected_language", sa.String(length=8), nullable=False, server_default="en"
            ),
            sa.Column("translated_summary", sa.Text(), nullable=True),
            sa.Column("input_method", sa.String(length=16), nullable=False, server_default="voice"),
            sa.Column(
                "edited_before_submit", sa.Boolean(), nullable=False, server_default=sa.false()
            ),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="submitted"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("detected_language IN ('en','te','hi','ta')", name="lang_valid"),
        )
        op.create_index("ix_voice_reports_org_id", "voice_reports", ["org_id"])
        op.create_index(
            "ix_voice_reports_workflow_execution_id",
            "voice_reports",
            ["workflow_execution_id"],
        )
        op.create_index("ix_voice_reports_claim_id", "voice_reports", ["claim_id"])
        op.create_index("ix_voice_reports_org_created", "voice_reports", ["org_id", "created_at"])

    if is_pg:
        for table in ("localized_explanations", "voice_reports"):
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
            op.execute(
                f"""
                CREATE POLICY {table}_tenant_select ON {table}
                    FOR SELECT USING (public.agentguard_is_org_member(org_id));
                """
            )
            op.execute(
                f"""
                CREATE POLICY {table}_tenant_insert ON {table}
                    FOR INSERT WITH CHECK (
                        public.agentguard_has_org_role(
                            org_id, ARRAY['admin', 'analyst', 'customer']::text[]
                        )
                    );
                """
            )
            op.execute(
                f"""
                CREATE POLICY {table}_tenant_update ON {table}
                    FOR UPDATE USING (
                        public.agentguard_has_org_role(
                            org_id, ARRAY['admin', 'analyst', 'customer']::text[]
                        )
                    )
                    WITH CHECK (
                        public.agentguard_has_org_role(
                            org_id, ARRAY['admin', 'analyst', 'customer']::text[]
                        )
                    );
                """
            )
            op.execute(
                f"""
                CREATE POLICY {table}_tenant_delete ON {table}
                    FOR DELETE USING (
                        public.agentguard_has_org_role(
                            org_id, ARRAY['admin', 'analyst', 'customer']::text[]
                        )
                    );
                """
            )


def downgrade() -> None:
    """Drop voice_reports, localized_explanations, and detected_language columns."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table in ("voice_reports", "localized_explanations"):
            for action in ("delete", "update", "insert", "select"):
                op.execute(f"DROP POLICY IF EXISTS {table}_tenant_{action} ON {table};")
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")
    existing = set(sa.inspect(bind).get_table_names())
    for table in ("voice_reports", "localized_explanations"):
        if table in existing:
            op.drop_table(table)
    for table in ("claims", "stored_sources"):
        if table in existing:
            cols = {c["name"] for c in sa.inspect(bind).get_columns(table)}
            if "detected_language" in cols:
                with op.batch_alter_table(table) as batch_op:
                    batch_op.drop_column("detected_language")
