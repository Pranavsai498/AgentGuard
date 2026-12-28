"""Server-side stored_sources table for verified uploaded files and fetched URLs.

Revision ID: 0006_stored_sources
Revises: 0005_part_c_chat_tables
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0006_stored_sources"
down_revision: str | None = "0005_part_c_chat_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_JSON = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")


def upgrade() -> None:
    """Create stored_sources table if absent and enable PostgreSQL tenant RLS."""
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    existing = set(sa.inspect(bind).get_table_names())

    if "stored_sources" not in existing:
        op.create_table(
            "stored_sources",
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
            sa.Column("source_type", sa.String(length=16), nullable=False),
            sa.Column("label", sa.String(length=256), nullable=False),
            sa.Column("uri", sa.String(length=2048), nullable=True),
            sa.Column("detected_type", sa.String(length=128), nullable=True),
            sa.Column("byte_length", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("page_count", sa.Integer(), nullable=True),
            sa.Column("raw_sha256", sa.String(length=64), nullable=False),
            sa.Column("extracted_text", sa.Text(), nullable=False),
            sa.Column("injection_flagged", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("injection_styles", _JSON, nullable=False),
            sa.Column("injection_reasons", _JSON, nullable=False),
            sa.Column(
                "storage_backend",
                sa.String(length=64),
                nullable=False,
                server_default="local_hash_only",
            ),
            sa.Column("storage_path", sa.String(length=512), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("source_type IN ('file','url')", name="source_type_valid"),
            sa.CheckConstraint("byte_length >= 0", name="byte_length_non_negative"),
        )
        op.create_index("ix_stored_sources_org_id", "stored_sources", ["org_id"])
        op.create_index(
            "ix_stored_sources_workflow_execution_id",
            "stored_sources",
            ["workflow_execution_id"],
        )
        op.create_index(
            "ix_stored_sources_org_type_created",
            "stored_sources",
            ["org_id", "source_type", "created_at"],
        )

    if is_pg:
        op.execute("ALTER TABLE stored_sources ENABLE ROW LEVEL SECURITY;")
        op.execute(
            """
            CREATE POLICY stored_sources_tenant_select ON stored_sources
                FOR SELECT USING (public.agentguard_is_org_member(org_id));
            """
        )
        op.execute(
            """
            CREATE POLICY stored_sources_tenant_insert ON stored_sources
                FOR INSERT WITH CHECK (
                    public.agentguard_has_org_role(
                        org_id, ARRAY['admin', 'analyst', 'customer']::text[]
                    )
                );
            """
        )
        op.execute(
            """
            CREATE POLICY stored_sources_tenant_update ON stored_sources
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
            """
            CREATE POLICY stored_sources_tenant_delete ON stored_sources
                FOR DELETE USING (
                    public.agentguard_has_org_role(
                        org_id, ARRAY['admin', 'analyst', 'customer']::text[]
                    )
                );
            """
        )


def downgrade() -> None:
    """Drop stored_sources table and policies."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for action in ("delete", "update", "insert", "select"):
            op.execute(f"DROP POLICY IF EXISTS stored_sources_tenant_{action} ON stored_sources;")
        op.execute("ALTER TABLE stored_sources DISABLE ROW LEVEL SECURITY;")
    existing = set(sa.inspect(bind).get_table_names())
    if "stored_sources" in existing:
        op.drop_table("stored_sources")
