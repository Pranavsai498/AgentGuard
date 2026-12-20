"""Part C Ask AgentGuard chat tables with PostgreSQL RLS policies.

Revision ID: 0005_part_c_chat_tables
Revises: 0004_part_b_incident_reports
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0005_part_c_chat_tables"
down_revision: str | None = "0004_part_b_incident_reports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_JSON = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")


def upgrade() -> None:
    """Create chat_sessions and chat_messages tables if absent and apply PostgreSQL RLS."""
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    existing = set(sa.inspect(bind).get_table_names())

    if "chat_sessions" not in existing:
        op.create_table(
            "chat_sessions",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column(
                "org_id",
                sa.String(length=64),
                sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "user_id",
                sa.String(length=64),
                sa.ForeignKey("user_profiles.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "workflow_execution_id",
                sa.String(length=64),
                sa.ForeignKey("workflow_executions.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column(
                "title", sa.String(length=160), nullable=False, server_default="Ask AgentGuard"
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_chat_sessions_org_id", "chat_sessions", ["org_id"])
        op.create_index("ix_chat_sessions_user_id", "chat_sessions", ["user_id"])
        op.create_index("ix_chat_sessions_org_user", "chat_sessions", ["org_id", "user_id"])

    if "chat_messages" not in existing:
        op.create_table(
            "chat_messages",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column(
                "org_id",
                sa.String(length=64),
                sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "session_id",
                sa.String(length=64),
                sa.ForeignKey("chat_sessions.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("role", sa.String(length=16), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("citations", _JSON, nullable=False),
            sa.Column("pending_action", _JSON, nullable=True),
            sa.Column("injection_flagged", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("role IN ('user','assistant','system')", name="role_valid"),
        )
        op.create_index("ix_chat_messages_org_id", "chat_messages", ["org_id"])
        op.create_index("ix_chat_messages_session_id", "chat_messages", ["session_id"])
        op.create_index(
            "ix_chat_messages_session_created", "chat_messages", ["session_id", "created_at"]
        )

    if is_pg:
        for table in ("chat_sessions", "chat_messages"):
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


def downgrade() -> None:
    """Drop chat_messages and chat_sessions tables."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table in ("chat_messages", "chat_sessions"):
            op.execute(f"DROP POLICY IF EXISTS {table}_tenant_update ON {table};")
            op.execute(f"DROP POLICY IF EXISTS {table}_tenant_insert ON {table};")
            op.execute(f"DROP POLICY IF EXISTS {table}_tenant_select ON {table};")
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")
    existing = set(sa.inspect(bind).get_table_names())
    for table in ("chat_messages", "chat_sessions"):
        if table in existing:
            op.drop_table(table)
