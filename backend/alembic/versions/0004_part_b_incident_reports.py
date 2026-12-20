"""Part B incident_reports table with PostgreSQL RLS policies.

Revision ID: 0004_part_b_incident_reports
Revises: 0003_part_a_customer_tables
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0004_part_b_incident_reports"
down_revision: str | None = "0003_part_a_customer_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_JSON = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")


def upgrade() -> None:
    """Create incident_reports if absent and apply PostgreSQL RLS."""
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    existing = set(sa.inspect(bind).get_table_names())

    if "incident_reports" not in existing:
        op.create_table(
            "incident_reports",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column(
                "org_id",
                sa.String(length=64),
                sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "workflow_execution_id",
                sa.String(length=64),
                sa.ForeignKey("workflow_executions.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("root_cause_claim_id", sa.String(length=64), nullable=True),
            sa.Column("root_cause_agent", sa.String(length=64), nullable=False),
            sa.Column("root_cause_kind", sa.String(length=64), nullable=False),
            sa.Column("final_status", sa.String(length=32), nullable=False),
            sa.Column("detection_evidence", sa.Text(), nullable=False),
            sa.Column("blast_radius_ratio", sa.Float(), nullable=False, server_default="0"),
            sa.Column("preserved_steps", _JSON, nullable=False),
            sa.Column("rerun_steps", _JSON, nullable=False),
            sa.Column("before_text", sa.Text(), nullable=False),
            sa.Column("after_text", sa.Text(), nullable=False),
            sa.Column("plain_summary", sa.Text(), nullable=False),
            sa.Column("conflicts_note", sa.Text(), nullable=True),
            sa.Column("ladder_timeline", _JSON, nullable=False),
            sa.Column("attempts_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("fix_tokens_used", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("fix_latency_ms", sa.Float(), nullable=False, server_default="0"),
            sa.Column("run_kind", sa.String(length=16), nullable=False, server_default="customer"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "final_status IN ('fixed_and_verified','provisional')",
                name="final_status_valid",
            ),
            sa.CheckConstraint("run_kind IN ('customer','test','lab')", name="run_kind_valid"),
        )
        op.create_index("ix_incident_reports_org_id", "incident_reports", ["org_id"])
        op.create_index(
            "ix_incident_reports_workflow_execution_id",
            "incident_reports",
            ["workflow_execution_id"],
        )

    if is_pg:
        op.execute("ALTER TABLE incident_reports ENABLE ROW LEVEL SECURITY;")
        op.execute(
            """
            CREATE POLICY incident_reports_tenant_select ON incident_reports
                FOR SELECT USING (public.agentguard_is_org_member(org_id));
            """
        )
        op.execute(
            """
            CREATE POLICY incident_reports_tenant_insert ON incident_reports
                FOR INSERT WITH CHECK (
                    public.agentguard_has_org_role(
                        org_id, ARRAY['admin', 'analyst', 'customer']::text[]
                    )
                );
            """
        )
        op.execute(
            """
            CREATE POLICY incident_reports_tenant_update ON incident_reports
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
    """Drop incident_reports table."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS incident_reports_tenant_update ON incident_reports;")
        op.execute("DROP POLICY IF EXISTS incident_reports_tenant_insert ON incident_reports;")
        op.execute("DROP POLICY IF EXISTS incident_reports_tenant_select ON incident_reports;")
        op.execute("ALTER TABLE incident_reports DISABLE ROW LEVEL SECURITY;")
    if "incident_reports" in set(sa.inspect(bind).get_table_names()):
        op.drop_table("incident_reports")
