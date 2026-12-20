"""Part A customer foundation tables, customer role check, and RLS policies.

Revision ID: 0003_part_a_customer_tables
Revises: 0002_rls_and_audit_trigger
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0003_part_a_customer_tables"
down_revision: str | None = "0002_rls_and_audit_trigger"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_JSON = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")


def upgrade() -> None:
    """Extend RBAC role constraint and create customer_inputs, run_plans, usage_quotas."""
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "organization_members" in existing_tables:
        with op.batch_alter_table("organization_members") as batch_op:
            batch_op.drop_constraint("role_valid", type_="check")
            batch_op.create_check_constraint(
                "role_valid",
                "role IN ('admin','analyst','viewer','customer')",
            )

    if "customer_inputs" not in existing_tables:
        op.create_table(
            "customer_inputs",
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
                sa.ForeignKey("workflow_executions.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "created_by",
                sa.String(length=64),
                sa.ForeignKey("user_profiles.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("run_kind", sa.String(length=16), nullable=False, server_default="customer"),
            sa.Column("task_text", sa.Text(), nullable=False),
            sa.Column(
                "protection_level", sa.String(length=16), nullable=False, server_default="standard"
            ),
            sa.Column("sources", _JSON, nullable=False),
            sa.Column("file_metadata", _JSON, nullable=False),
            sa.Column("storage_paths", _JSON, nullable=False),
            sa.Column("injection_findings", _JSON, nullable=False),
            sa.Column(
                "deleted_by_customer", sa.Boolean(), nullable=False, server_default=sa.false()
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "protection_level IN ('standard','strict')", name="protection_valid"
            ),
            sa.CheckConstraint("run_kind IN ('customer','test')", name="run_kind_valid"),
        )
        op.create_index("ix_customer_inputs_org_id", "customer_inputs", ["org_id"])
        op.create_index(
            "ix_customer_inputs_workflow_execution_id", "customer_inputs", ["workflow_execution_id"]
        )
        op.create_index(
            "ix_customer_inputs_org_created", "customer_inputs", ["org_id", "created_at"]
        )

    if "run_plans" not in existing_tables:
        op.create_table(
            "run_plans",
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
            sa.Column(
                "complexity", sa.String(length=16), nullable=False, server_default="standard"
            ),
            sa.Column("topology", sa.String(length=16), nullable=False, server_default="linear"),
            sa.Column("restated_request", sa.Text(), nullable=False),
            sa.Column(
                "requested_output", sa.String(length=256), nullable=False, server_default="summary"
            ),
            sa.Column("agents", _JSON, nullable=False),
            sa.Column("alignment_check", _JSON, nullable=False),
            sa.Column("planner_model", sa.String(length=128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "complexity IN ('simple','standard','complex')", name="complexity_valid"
            ),
            sa.CheckConstraint("topology IN ('linear','star','mesh')", name="topology_valid"),
        )
        op.create_index("ix_run_plans_org_id", "run_plans", ["org_id"])
        op.create_index(
            "ix_run_plans_workflow_execution_id", "run_plans", ["workflow_execution_id"]
        )
        op.create_index("ix_run_plans_org_exec", "run_plans", ["org_id", "workflow_execution_id"])

    if "usage_quotas" not in existing_tables:
        op.create_table(
            "usage_quotas",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column(
                "org_id",
                sa.String(length=64),
                sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("runs_per_day", sa.Integer(), nullable=False, server_default="25"),
            sa.Column("tokens_per_run", sa.Integer(), nullable=False, server_default="12000"),
            sa.Column("max_file_bytes", sa.Integer(), nullable=False, server_default="2097152"),
            sa.Column("max_url_fetches_per_day", sa.Integer(), nullable=False, server_default="20"),
            sa.Column("rate_limit_per_minute", sa.Integer(), nullable=False, server_default="20"),
            sa.Column("usage_date", sa.String(length=10), nullable=False),
            sa.Column("runs_used_today", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("url_fetches_used_today", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("tokens_used_total", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("org_id", name="uq_usage_quotas_org"),
            sa.CheckConstraint("runs_per_day >= 1", name="runs_per_day_positive"),
            sa.CheckConstraint("tokens_per_run >= 100", name="tokens_per_run_min"),
            sa.CheckConstraint("max_file_bytes >= 1024", name="max_file_bytes_min"),
            sa.CheckConstraint("runs_used_today >= 0", name="runs_used_non_negative"),
            sa.CheckConstraint("url_fetches_used_today >= 0", name="url_fetches_non_negative"),
        )
        op.create_index("ix_usage_quotas_org_id", "usage_quotas", ["org_id"])

    if is_pg:
        for table in ("customer_inputs", "run_plans", "usage_quotas"):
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
        # Allow customer role to insert/update own workflow executions and outputs via RLS
        for table in (
            "workflows",
            "workflow_executions",
            "agent_executions",
            "evidence_records",
            "claims",
            "claim_dependencies",
            "verification_results",
            "recovery_operations",
            "telemetry_metrics",
        ):
            op.execute(f"DROP POLICY IF EXISTS {table}_tenant_insert ON {table};")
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
            op.execute(f"DROP POLICY IF EXISTS {table}_tenant_update ON {table};")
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
    """Drop Part A tables and restore role check constraint."""
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    if is_pg:
        for table in ("usage_quotas", "run_plans", "customer_inputs"):
            op.execute(f"DROP POLICY IF EXISTS {table}_tenant_update ON {table};")
            op.execute(f"DROP POLICY IF EXISTS {table}_tenant_insert ON {table};")
            op.execute(f"DROP POLICY IF EXISTS {table}_tenant_select ON {table};")
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")
        for table in (
            "workflows",
            "workflow_executions",
            "agent_executions",
            "evidence_records",
            "claims",
            "claim_dependencies",
            "verification_results",
            "recovery_operations",
            "telemetry_metrics",
        ):
            op.execute(f"DROP POLICY IF EXISTS {table}_tenant_insert ON {table};")
            op.execute(
                f"""
                CREATE POLICY {table}_tenant_insert ON {table}
                    FOR INSERT WITH CHECK (
                        public.agentguard_has_org_role(org_id, ARRAY['admin', 'analyst']::text[])
                    );
                """
            )
            op.execute(f"DROP POLICY IF EXISTS {table}_tenant_update ON {table};")
            op.execute(
                f"""
                CREATE POLICY {table}_tenant_update ON {table}
                    FOR UPDATE USING (
                        public.agentguard_has_org_role(org_id, ARRAY['admin', 'analyst']::text[])
                    )
                    WITH CHECK (
                        public.agentguard_has_org_role(org_id, ARRAY['admin', 'analyst']::text[])
                    );
                """
            )

    existing_tables = set(sa.inspect(bind).get_table_names())
    for table in ("usage_quotas", "run_plans", "customer_inputs"):
        if table in existing_tables:
            op.drop_table(table)

    if "organization_members" in existing_tables:
        with op.batch_alter_table("organization_members") as batch_op:
            batch_op.drop_constraint("role_valid", type_="check")
            batch_op.create_check_constraint("role_valid", "role IN ('admin','analyst','viewer')")
