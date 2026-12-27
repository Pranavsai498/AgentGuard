import { CheckCircle2, ExternalLink, Trash2, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiClientError, deleteCustomerRun, listCustomerRuns } from "../api/client";
import { EmptyState, ErrorState, LoadingState } from "../components/StatePanel";
import { useAuth } from "../contexts/AuthContext";
import { getCached, invalidatePrefix, setCached } from "../lib/swrCache";
import type { CustomerRunListItem } from "../types/api";

interface MyRunsPageProps {
  basePath?: string;
}

export function MyRunsPage({ basePath = "/my-runs" }: MyRunsPageProps) {
  const auth = useAuth();
  const orgId = auth.selectedOrg?.org_id ?? null;
  const cacheKey = orgId ? `${orgId}:customer-runs` : null;
  const [runs, setRuns] = useState<CustomerRunListItem[]>(() =>
    cacheKey ? (getCached<CustomerRunListItem[]>(cacheKey, 60_000) ?? []) : [],
  );
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadRuns = useCallback(async () => {
    if (!auth.accessToken || !orgId || !cacheKey) return;
    const cached = getCached<CustomerRunListItem[]>(cacheKey, 60_000);
    if (cached) {
      setRuns(cached);
    } else {
      setLoading(true);
    }
    setError(null);
    try {
      const items = await listCustomerRuns(auth.accessToken, orgId, false);
      setRuns(items);
      setCached(cacheKey, items);
    } catch (err: unknown) {
      setError(err instanceof ApiClientError ? err.message : "Could not load runs.");
    } finally {
      setLoading(false);
    }
  }, [auth.accessToken, cacheKey, orgId]);

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  const [deletingId, setDeletingId] = useState<string | null>(null);

  const handleDelete = async (executionId: string) => {
    if (deletingId || !auth.accessToken || !orgId || !cacheKey) return;
    setDeletingId(executionId);
    try {
      await deleteCustomerRun(auth.accessToken, orgId, executionId);
      setRuns((prev) => {
        const next = prev.filter((r) => r.execution_id !== executionId);
        setCached(cacheKey, next);
        return next;
      });
      invalidatePrefix(`${orgId}:profile-`);
      invalidatePrefix(`${orgId}:overview`);
      invalidatePrefix(`${orgId}:showcase`);
    } catch (err: unknown) {
      setError(err instanceof ApiClientError ? err.message : "Could not delete run.");
    } finally {
      setDeletingId(null);
    }
  };

  if (!auth.accessToken || !auth.selectedOrg) {
    return (
      <EmptyState
        title="Sign in to view your runs"
        description="Your runs are strictly isolated to your own organization."
        phaseNote="Customer Mode"
      />
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-end gap-3">
        <Link to="/workspace" className="ag-btn-primary rounded-lg px-4 py-1.5 text-xs">
          New Run
        </Link>
      </div>

      {error ? <ErrorState title="Could not load runs" message={error} onRetry={loadRuns} /> : null}
      {loading ? <LoadingState label="Loading your runs..." /> : null}

      {!loading && runs.length === 0 ? (
        <EmptyState
          title="No past runs yet"
          description="Submit a task in New Task to see your history and checked answers here."
          phaseNote="Zero Forced Faults"
        />
      ) : (
        <div className="space-y-3">
          {runs.map((run) => (
            <div
              key={run.execution_id}
              className="ag-glass flex flex-wrap items-center justify-between gap-4 rounded-xl p-4"
            >
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="truncate font-heading text-sm font-semibold text-ivory">
                    {run.task_preview}
                  </span>
                  <span className="rounded-full border border-border-subtle bg-surface-primary px-2 py-0.5 text-[10px] text-text-secondary uppercase">
                    {run.complexity} · {run.topology}
                  </span>
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-3 text-xs text-text-muted">
                  {["clean", "verified", "fixed_and_verified"].includes(run.protection_status) &&
                  run.claims_flagged === 0 &&
                  run.claims_total > 0 &&
                  run.claims_verified === run.claims_total ? (
                    <span className="inline-flex items-center gap-1 text-success">
                      <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                      {run.protection_status === "fixed_and_verified"
                        ? "Fixed & verified"
                        : `All ${run.claims_total} claims verified`}
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-warning">
                      <TriangleAlert className="h-3.5 w-3.5" aria-hidden="true" />
                      {run.claims_flagged} flagged / {run.claims_total} claims
                    </span>
                  )}
                  <span className="font-mono text-[11px]">{run.mode}</span>
                  <span>{new Date(run.created_at).toLocaleString()}</span>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <Link
                  to={`${basePath}/${run.execution_id}`}
                  className="ag-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs text-gold-soft"
                >
                  Open
                  <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                </Link>
                <button
                  type="button"
                  disabled={deletingId === run.execution_id}
                  onClick={() => void handleDelete(run.execution_id)}
                  className="ag-btn-secondary rounded-lg p-1.5 text-text-muted hover:border-error/50 hover:text-error disabled:opacity-50"
                  aria-label="Delete run from history"
                  title="Deletes this run and its linked claims, checks, issues, and chats (security log is kept)."
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
