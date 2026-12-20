"""Add PostgreSQL append-only audit trigger and Row Level Security policies.

Uses SECURITY DEFINER helper functions (with fixed search_path) to avoid
PostgreSQL RLS recursion (42P17) on organization_members and remain portable
between Supabase Auth and Google Cloud SQL.

Revision ID: 0002_rls_and_audit_trigger
Revises: 0001_initial_schema
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0002_rls_and_audit_trigger"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MUTABLE_TENANT_TABLES: tuple[str, ...] = (
    "agents",
    "workflows",
    "workflow_executions",
    "agent_executions",
    "evidence_records",
    "claims",
    "claim_dependencies",
    "verification_results",
    "injected_faults",
    "recovery_operations",
    "telemetry_metrics",
)


def upgrade() -> None:
    """Enable append-only audit trigger and non-recursive RLS policies on PostgreSQL."""
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    # Fail-closed actor resolver portable across Supabase Auth and Google Cloud SQL.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.agentguard_current_user_id()
        RETURNS text
        LANGUAGE sql
        STABLE
        AS $$
            SELECT COALESCE(
                NULLIF(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub',
                NULLIF(current_setting('app.current_user_id', true), '')
            );
        $$;
        """
    )

    # SECURITY DEFINER membership checks with pinned search_path prevent RLS recursion.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.agentguard_is_org_member(target_org_id text)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT EXISTS (
                SELECT 1 FROM public.organization_members m
                WHERE m.org_id = target_org_id
                  AND m.user_id = public.agentguard_current_user_id()
            );
        $$;
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.agentguard_has_org_role(
            target_org_id text,
            allowed_roles text[]
        )
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT EXISTS (
                SELECT 1 FROM public.organization_members m
                WHERE m.org_id = target_org_id
                  AND m.user_id = public.agentguard_current_user_id()
                  AND m.role = ANY(allowed_roles)
            );
        $$;
        """
    )

    # Append-only immutability trigger on audit_logs.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.prevent_audit_log_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs is append-only; UPDATE and DELETE are forbidden';
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_logs_immutable
            BEFORE UPDATE OR DELETE ON audit_logs
            FOR EACH ROW
            EXECUTE FUNCTION public.prevent_audit_log_mutation();
        """
    )

    # User profiles: users may only access their own profile.
    op.execute("ALTER TABLE user_profiles ENABLE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY user_profiles_self_select ON user_profiles
            FOR SELECT USING (id = public.agentguard_current_user_id());
        """
    )
    op.execute(
        """
        CREATE POLICY user_profiles_self_insert ON user_profiles
            FOR INSERT WITH CHECK (id = public.agentguard_current_user_id());
        """
    )
    op.execute(
        """
        CREATE POLICY user_profiles_self_update ON user_profiles
            FOR UPDATE USING (id = public.agentguard_current_user_id())
            WITH CHECK (id = public.agentguard_current_user_id());
        """
    )

    # Organizations: readable only by members.
    op.execute("ALTER TABLE organizations ENABLE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY organizations_member_select ON organizations
            FOR SELECT USING (public.agentguard_is_org_member(id));
        """
    )

    # Organization members: non-recursive visibility and admin-only mutations.
    op.execute("ALTER TABLE organization_members ENABLE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY org_members_select ON organization_members
            FOR SELECT USING (
                user_id = public.agentguard_current_user_id()
                OR public.agentguard_is_org_member(org_id)
            );
        """
    )
    op.execute(
        """
        CREATE POLICY org_members_admin_insert ON organization_members
            FOR INSERT WITH CHECK (
                public.agentguard_has_org_role(org_id, ARRAY['admin']::text[])
            );
        """
    )
    op.execute(
        """
        CREATE POLICY org_members_admin_update ON organization_members
            FOR UPDATE USING (
                public.agentguard_has_org_role(org_id, ARRAY['admin']::text[])
            )
            WITH CHECK (
                public.agentguard_has_org_role(org_id, ARRAY['admin']::text[])
            );
        """
    )
    op.execute(
        """
        CREATE POLICY org_members_admin_delete ON organization_members
            FOR DELETE USING (
                public.agentguard_has_org_role(org_id, ARRAY['admin']::text[])
            );
        """
    )

    # Tenant-scoped operational tables.
    for table in _MUTABLE_TENANT_TABLES:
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
                    public.agentguard_has_org_role(org_id, ARRAY['admin', 'analyst']::text[])
                );
            """
        )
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
        op.execute(
            f"""
            CREATE POLICY {table}_tenant_delete ON {table}
                FOR DELETE USING (
                    public.agentguard_has_org_role(org_id, ARRAY['admin']::text[])
                );
            """
        )

    # Audit logs: admin/analyst SELECT, org member INSERT, NO UPDATE/DELETE policies.
    op.execute("ALTER TABLE audit_logs ENABLE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY audit_logs_tenant_select ON audit_logs
            FOR SELECT USING (
                public.agentguard_has_org_role(org_id, ARRAY['admin', 'analyst']::text[])
            );
        """
    )
    op.execute(
        """
        CREATE POLICY audit_logs_tenant_insert ON audit_logs
            FOR INSERT WITH CHECK (public.agentguard_is_org_member(org_id));
        """
    )


def downgrade() -> None:
    """Remove RLS policies, audit trigger, and helper functions on PostgreSQL."""
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute("DROP POLICY IF EXISTS audit_logs_tenant_insert ON audit_logs;")
    op.execute("DROP POLICY IF EXISTS audit_logs_tenant_select ON audit_logs;")
    op.execute("ALTER TABLE audit_logs DISABLE ROW LEVEL SECURITY;")

    for table in _MUTABLE_TENANT_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_delete ON {table};")
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_update ON {table};")
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_insert ON {table};")
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_select ON {table};")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")

    op.execute("DROP POLICY IF EXISTS org_members_admin_delete ON organization_members;")
    op.execute("DROP POLICY IF EXISTS org_members_admin_update ON organization_members;")
    op.execute("DROP POLICY IF EXISTS org_members_admin_insert ON organization_members;")
    op.execute("DROP POLICY IF EXISTS org_members_select ON organization_members;")
    op.execute("ALTER TABLE organization_members DISABLE ROW LEVEL SECURITY;")

    op.execute("DROP POLICY IF EXISTS organizations_member_select ON organizations;")
    op.execute("ALTER TABLE organizations DISABLE ROW LEVEL SECURITY;")

    op.execute("DROP POLICY IF EXISTS user_profiles_self_update ON user_profiles;")
    op.execute("DROP POLICY IF EXISTS user_profiles_self_insert ON user_profiles;")
    op.execute("DROP POLICY IF EXISTS user_profiles_self_select ON user_profiles;")
    op.execute("ALTER TABLE user_profiles DISABLE ROW LEVEL SECURITY;")

    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_immutable ON audit_logs;")
    op.execute("DROP FUNCTION IF EXISTS public.prevent_audit_log_mutation();")
    op.execute("DROP FUNCTION IF EXISTS public.agentguard_has_org_role(text, text[]);")
    op.execute("DROP FUNCTION IF EXISTS public.agentguard_is_org_member(text);")
    op.execute("DROP FUNCTION IF EXISTS public.agentguard_current_user_id();")
