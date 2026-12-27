import { CheckCircle2, Plus, RefreshCw, ShieldAlert, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ApiClientError, fetchAuditLogs, verifyAuditLogs } from "../api/client";
import { EmptyState, ErrorState, LoadingState } from "../components/StatePanel";
import { useAuth } from "../contexts/AuthContext";
import type { AuditIntegrityResponse, AuditLogResponse } from "../types/api";

interface AuditLogsPageProps {
  onOpenAuth: () => void;
}

export function AuditLogsPage({ onOpenAuth }: AuditLogsPageProps) {
  const auth = useAuth();
  const [logs, setLogs] = useState<AuditLogResponse[]>([]);
  const [eventFilter, setEventFilter] = useState("");
  const [roleFilter, setRoleFilter] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [integrity, setIntegrity] = useState<AuditIntegrityResponse | null>(null);
  const [verifying, setVerifying] = useState(false);

  const [orgName, setOrgName] = useState("");
  const [orgSlug, setOrgSlug] = useState("");
  const [orgError, setOrgError] = useState<string | null>(null);
  const [creatingOrg, setCreatingOrg] = useState(false);

  const loadLogs = useCallback(async () => {
    if (!auth.accessToken || !auth.selectedOrg) {
      setLogs([]);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const items = await fetchAuditLogs(auth.accessToken, auth.selectedOrg.org_id);
      setLogs(items);
    } catch (err: unknown) {
      setError(err instanceof ApiClientError ? err.message : "Unable to load audit logs.");
    } finally {
      setLoading(false);
    }
  }, [auth.accessToken, auth.selectedOrg]);

  useEffect(() => {
    setIntegrity(null);
    void loadLogs();
  }, [loadLogs]);

  const handleVerify = async () => {
    if (!auth.accessToken || !auth.selectedOrg) return;
    setVerifying(true);
    setError(null);
    try {
      const result = await verifyAuditLogs(auth.accessToken, auth.selectedOrg.org_id);
      setIntegrity(result);
    } catch (err: unknown) {
      setError(
        err instanceof ApiClientError ? err.message : "Unable to verify audit log integrity.",
      );
    } finally {
      setVerifying(false);
    }
  };

  const handleCreateOrg = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (creatingOrg) return;
    setOrgError(null);
    setCreatingOrg(true);
    try {
      await auth.createOrg(orgName.trim(), orgSlug.trim().toLowerCase());
      setOrgName("");
      setOrgSlug("");
    } catch (err: unknown) {
      setOrgError(err instanceof Error ? err.message : "Failed to create organization.");
    } finally {
      setCreatingOrg(false);
    }
  };

  if (!auth.configured) {
    return (
      <EmptyState
        title="Supabase Auth not configured"
        description="Configure VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY in frontend/.env and DATABASE_URL in backend .env (see docs/supabase-setup.md) to view and verify append-only audit logs."
        phaseNote="Phase 2 Implemented · Awaiting Supabase .env"
      />
    );
  }

  if (auth.loading) {
    return <LoadingState label="Restoring authentication session..." />;
  }

  if (!auth.accessToken) {
    return (
      <div className="space-y-5">
        <EmptyState
          title="Sign in required"
          description="Audit logs are tenant-isolated and restricted to authenticated admin and analyst roles."
          phaseNote="Protected Endpoint"
        />
        <div className="flex justify-center">
          <button
            type="button"
            onClick={onOpenAuth}
            className="ag-btn-primary rounded-lg px-5 py-2.5 text-sm"
          >
            Sign In / Sign Up
          </button>
        </div>
      </div>
    );
  }

  if (auth.profileError) {
    return (
      <ErrorState
        title="Profile lookup failed"
        message={auth.profileError}
        onRetry={() => void auth.refreshProfile()}
      />
    );
  }

  if (!auth.selectedOrg) {
    return (
      <section className="ag-glass mx-auto max-w-lg rounded-xl p-6">
        <h2 className="font-display text-2xl font-normal text-ivory">
          Create Your First Organization
        </h2>
        <p className="mt-1.5 text-xs text-text-secondary">
          Organization creation assigns your account as{" "}
          <span className="font-mono text-gold-soft">admin</span> server-side and starts a SHA-256
          hash-chained audit trail.
        </p>
        <form onSubmit={handleCreateOrg} className="mt-5 space-y-4">
          <div>
            <label htmlFor="org-name" className="block text-xs font-medium text-text-secondary">
              Organization Name
            </label>
            <input
              id="org-name"
              required
              value={orgName}
              onChange={(e) => setOrgName(e.target.value)}
              className="ag-input mt-1.5 w-full rounded-lg px-3 py-2 text-sm"
              placeholder="Team AgentGuard"
            />
          </div>
          <div>
            <label htmlFor="org-slug" className="block text-xs font-medium text-text-secondary">
              URL Slug
            </label>
            <input
              id="org-slug"
              required
              pattern="[a-z0-9][a-z0-9-]*"
              value={orgSlug}
              onChange={(e) => setOrgSlug(e.target.value)}
              className="ag-input mt-1.5 w-full rounded-lg px-3 py-2 font-mono text-sm"
              placeholder="team-agentguard"
            />
          </div>
          {orgError ? <p className="text-xs text-error">{orgError}</p> : null}
          <button
            type="submit"
            disabled={creatingOrg}
            className="ag-btn-primary inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm disabled:opacity-60"
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            {creatingOrg ? "Creating…" : "Create Organization"}
          </button>
        </form>
      </section>
    );
  }

  const filteredLogs = logs.filter(
    (row) =>
      (!eventFilter || row.event_type === eventFilter) &&
      (!roleFilter || row.actor_role === roleFilter),
  );

  return (
    <div className="space-y-6">
      <div className="ag-glass flex flex-wrap items-center justify-between gap-4 rounded-xl p-5">
        <div>
          <h2 className="font-heading text-lg font-semibold text-ivory">Append-Only Audit Chain</h2>
          <p className="mt-0.5 text-xs text-text-muted">
            Org: <span className="font-semibold text-ivory">{auth.selectedOrg.org_name}</span> ·
            Role: <span className="font-mono text-gold-soft">{auth.selectedOrg.role}</span>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Filter audit event type"
            value={eventFilter}
            onChange={(e) => setEventFilter(e.target.value)}
            className="ag-input rounded-lg px-2.5 py-2 text-xs"
          >
            <option value="">All Events</option>
            <option value="auth_login">auth_login</option>
            <option value="workflow_run_started">workflow_run_started</option>
            <option value="workflow_run_completed">workflow_run_completed</option>
            <option value="verification_decision">verification_decision</option>
            <option value="circuit_breaker_triggered">circuit_breaker_triggered</option>
            <option value="recovery_operation">recovery_operation</option>
            <option value="config_changed">config_changed</option>
            <option value="security_event">security_event</option>
          </select>
          <select
            aria-label="Filter actor role"
            value={roleFilter}
            onChange={(e) => setRoleFilter(e.target.value)}
            className="ag-input rounded-lg px-2.5 py-2 text-xs"
          >
            <option value="">All Roles</option>
            <option value="admin">admin</option>
            <option value="analyst">analyst</option>
            <option value="viewer">viewer</option>
          </select>
          <button
            type="button"
            onClick={() => void loadLogs()}
            className="ag-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs"
          >
            <RefreshCw className="h-3.5 w-3.5 text-text-secondary" aria-hidden="true" />
            Reload
          </button>
          <button
            type="button"
            onClick={() => void handleVerify()}
            disabled={verifying}
            className="ag-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs disabled:opacity-60"
          >
            <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            {verifying ? "Verifying…" : "Verify Integrity"}
          </button>
        </div>
      </div>

      {integrity ? (
        <div
          className={`flex items-start gap-3 rounded-xl border p-4 text-sm ${
            integrity.valid
              ? "border-success/45 bg-success/10 text-ivory"
              : "border-error/45 bg-error/10 text-ivory"
          }`}
          role="status"
        >
          {integrity.valid ? (
            <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-success" aria-hidden="true" />
          ) : (
            <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-error" aria-hidden="true" />
          )}
          <div>
            <div className="font-semibold">
              {integrity.valid
                ? `Chain verified intact (${integrity.records_checked} record(s))`
                : `Tampering detected at sequence #${integrity.broken_sequence_number ?? "unknown"}`}
            </div>
            {integrity.reason ? (
              <p className="mt-0.5 text-xs text-text-secondary">{integrity.reason}</p>
            ) : null}
          </div>
        </div>
      ) : null}

      {loading ? (
        <LoadingState label="Loading tenant-scoped audit records..." />
      ) : error ? (
        <ErrorState title="Audit log request failed" message={error} onRetry={() => void loadLogs()} />
      ) : logs.length === 0 ? (
        <EmptyState
          title="No audit events yet"
          description="Actions such as sign-ins, organization creation, and workflow changes will be recorded here with SHA-256 hash chaining."
        />
      ) : (
        <div className="overflow-x-auto rounded-xl border border-border-subtle bg-obsidian-secondary">
          <table className="min-w-full divide-y divide-border-subtle text-left text-xs">
            <thead className="bg-surface-primary font-heading text-[10px] font-semibold tracking-[0.12em] text-text-muted uppercase">
              <tr>
                <th className="px-4 py-3.5">Seq</th>
                <th className="px-4 py-3.5">Event</th>
                <th className="px-4 py-3.5">Actor Role</th>
                <th className="px-4 py-3.5">Resource</th>
                <th className="px-4 py-3.5">Hash (prefix)</th>
                <th className="px-4 py-3.5">Timestamp</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-subtle/70 text-ivory">
              {filteredLogs.map((row) => (
                <tr key={row.id} className="transition-colors hover:bg-surface-primary">
                  <td className="px-4 py-3 font-mono text-gold-soft">#{row.sequence_number}</td>
                  <td className="px-4 py-3 font-medium">{row.event_type}</td>
                  <td className="px-4 py-3">
                    <span className="rounded border border-border-subtle bg-surface-primary px-2 py-0.5 font-mono text-[10px] text-text-secondary">
                      {row.actor_role}
                    </span>
                  </td>
                  <td className="px-4 py-3 font-mono text-text-secondary">
                    {row.resource_type}:{row.resource_id.slice(0, 8)}
                  </td>
                  <td className="px-4 py-3 font-mono text-text-muted">
                    {row.record_hash.slice(0, 14)}…
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap text-text-muted">
                    {new Date(row.created_at).toLocaleString()}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
