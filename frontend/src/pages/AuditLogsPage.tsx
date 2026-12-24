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
      <div className="space-y-4">
        <EmptyState
          title="Sign in required"
          description="Audit logs are tenant-isolated and restricted to authenticated admin and analyst roles."
          phaseNote="Protected Endpoint"
        />
        <div className="flex justify-center">
          <button
            type="button"
            onClick={onOpenAuth}
            className="rounded-lg bg-teal-accent px-5 py-2.5 text-sm font-semibold text-navy-950 transition hover:bg-teal-400"
          >
            Sign In / Sign Up
          </button>
        </div>
      </div>
    );
  }

  if (auth.profileError) {
    return <ErrorState title="Profile lookup failed" message={auth.profileError} onRetry={() => void auth.refreshProfile()} />;
  }

  if (!auth.selectedOrg) {
    return (
      <section className="mx-auto max-w-lg rounded-2xl border border-border-subtle bg-navy-900 p-6">
        <h2 className="text-lg font-bold text-white">Create Your First Organization</h2>
        <p className="mt-1 text-xs text-slate-400">
          Organization creation assigns your account as <span className="font-mono">admin</span>{" "}
          server-side and starts a SHA-256 hash-chained audit trail.
        </p>
        <form onSubmit={handleCreateOrg} className="mt-5 space-y-4">
          <div>
            <label htmlFor="org-name" className="block text-xs font-medium text-slate-300">
              Organization Name
            </label>
            <input
              id="org-name"
              required
              value={orgName}
              onChange={(e) => setOrgName(e.target.value)}
              className="mt-1 w-full rounded-lg border border-border-subtle bg-navy-950 px-3 py-2 text-sm text-white focus:border-teal-accent focus:outline-none"
              placeholder="Team AgentGuard"
            />
          </div>
          <div>
            <label htmlFor="org-slug" className="block text-xs font-medium text-slate-300">
              URL Slug
            </label>
            <input
              id="org-slug"
              required
              pattern="[a-z0-9][a-z0-9-]*"
              value={orgSlug}
              onChange={(e) => setOrgSlug(e.target.value)}
              className="mt-1 w-full rounded-lg border border-border-subtle bg-navy-950 px-3 py-2 font-mono text-sm text-white focus:border-teal-accent focus:outline-none"
              placeholder="team-agentguard"
            />
          </div>
          {orgError ? <p className="text-xs text-red-300">{orgError}</p> : null}
          <button
            type="submit"
            disabled={creatingOrg}
            className="inline-flex items-center gap-2 rounded-lg bg-teal-accent px-4 py-2 text-sm font-semibold text-navy-950 hover:bg-teal-400 disabled:opacity-60"
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            {creatingOrg ? "Creating..." : "Create Organization"}
          </button>
        </form>
      </section>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-border-subtle bg-navy-900 p-5">
        <div>
          <h2 className="text-lg font-bold text-white">Append-Only Audit Chain</h2>
          <p className="text-xs text-slate-400">
            Org: <span className="font-semibold text-slate-200">{auth.selectedOrg.org_name}</span> ·
            Role: <span className="font-mono text-teal-300">{auth.selectedOrg.role}</span>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Filter audit event type"
            value={eventFilter}
            onChange={(e) => setEventFilter(e.target.value)}
            className="rounded-lg border border-border-subtle bg-navy-950 px-2.5 py-2 text-xs text-white"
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
            className="rounded-lg border border-border-subtle bg-navy-950 px-2.5 py-2 text-xs text-white"
          >
            <option value="">All Roles</option>
            <option value="admin">admin</option>
            <option value="analyst">analyst</option>
            <option value="viewer">viewer</option>
          </select>
          <button
            type="button"
            onClick={() => void loadLogs()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border-subtle bg-navy-850 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-navy-800"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Reload
          </button>
          <button
            type="button"
            onClick={() => void handleVerify()}
            disabled={verifying}
            className="inline-flex items-center gap-1.5 rounded-lg bg-teal-accent px-3.5 py-2 text-xs font-semibold text-navy-950 hover:bg-teal-400 disabled:opacity-60"
          >
            <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            {verifying ? "Verifying..." : "Verify Integrity"}
          </button>
        </div>
      </div>

      {integrity ? (
        <div
          className={`flex items-start gap-3 rounded-xl border p-4 text-sm ${
            integrity.valid
              ? "border-status-healed/50 bg-status-healed/10 text-emerald-200"
              : "border-status-tainted/50 bg-status-tainted/15 text-red-200"
          }`}
          role="status"
        >
          {integrity.valid ? (
            <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-status-healed" aria-hidden="true" />
          ) : (
            <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-status-tainted" aria-hidden="true" />
          )}
          <div>
            <div className="font-semibold">
              {integrity.valid
                ? `Chain verified intact (${integrity.records_checked} record(s))`
                : `Tampering detected at sequence #${integrity.broken_sequence_number ?? "unknown"}`}
            </div>
            {integrity.reason ? <p className="mt-0.5 text-xs opacity-90">{integrity.reason}</p> : null}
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
        <div className="overflow-x-auto rounded-2xl border border-border-subtle bg-navy-900">
          <table className="min-w-full divide-y divide-border-subtle text-left text-xs">
            <thead className="bg-navy-850 text-slate-400 uppercase">
              <tr>
                <th className="px-4 py-3">Seq</th>
                <th className="px-4 py-3">Event</th>
                <th className="px-4 py-3">Actor Role</th>
                <th className="px-4 py-3">Resource</th>
                <th className="px-4 py-3">Hash (prefix)</th>
                <th className="px-4 py-3">Timestamp</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-subtle text-slate-200">
              {logs
                .filter(
                  (row) =>
                    (!eventFilter || row.event_type === eventFilter) &&
                    (!roleFilter || row.actor_role === roleFilter),
                )
                .map((row) => (
                <tr key={row.id} className="hover:bg-navy-850/60">
                  <td className="px-4 py-3 font-mono text-blue-accent">#{row.sequence_number}</td>
                  <td className="px-4 py-3 font-medium">{row.event_type}</td>
                  <td className="px-4 py-3 font-mono">{row.actor_role}</td>
                  <td className="px-4 py-3 font-mono text-slate-300">
                    {row.resource_type}:{row.resource_id.slice(0, 8)}
                  </td>
                  <td className="px-4 py-3 font-mono text-slate-400">
                    {row.record_hash.slice(0, 14)}…
                  </td>
                  <td className="px-4 py-3 text-slate-400">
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
