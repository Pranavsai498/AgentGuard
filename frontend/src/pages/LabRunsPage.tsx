import {
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  FileText,
  GitBranch,
  Layers,
  Trash2,
  TriangleAlert,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  ApiClientError,
  deleteLabExecution,
  getLabExecutionDetail,
  listExecutions,
} from "../api/client";
import { EmptyState, ErrorState, LoadingState } from "../components/StatePanel";
import { useAuth } from "../contexts/AuthContext";
import { getCached, invalidatePrefix, setCached } from "../lib/swrCache";
import type { ExecutionSummaryResponse, LabExecutionDetailResponse } from "../types/api";

function formatDuration(ms: number): string {
  if (ms >= 1000) return `${(ms / 1000).toFixed(1)} s`;
  return `${ms.toFixed(0)} ms`;
}

function summarizeStepOutput(summary: Record<string, unknown>): string {
  if (typeof summary.summary === "string" && summary.summary.trim()) return summary.summary;
  if (typeof summary.executive_summary === "string" && summary.executive_summary.trim()) {
    return summary.executive_summary;
  }
  if (typeof summary.overall_assessment === "string" && summary.overall_assessment.trim()) {
    return summary.overall_assessment;
  }
  if (typeof summary.text === "string" && summary.text.trim()) return summary.text;
  if (typeof summary.preview === "string" && summary.preview.trim()) return summary.preview;
  try {
    return JSON.stringify(summary, null, 2);
  } catch {
    return "";
  }
}

export function LabRunsPage() {
  const auth = useAuth();
  const orgId = auth.selectedOrg?.org_id ?? null;
  const cacheKey = orgId ? `${orgId}:lab-runs` : null;
  const [runs, setRuns] = useState<ExecutionSummaryResponse[]>(() =>
    cacheKey ? (getCached<ExecutionSummaryResponse[]>(cacheKey, 60_000) ?? []) : [],
  );
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [detailsById, setDetailsById] = useState<Record<string, LabExecutionDetailResponse>>({});
  const [detailLoadingId, setDetailLoadingId] = useState<string | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const canDelete = auth.selectedOrg?.role === "admin" || auth.selectedOrg?.role === "analyst";

  const handleDelete = async (executionId: string) => {
    if (!auth.accessToken || !orgId || !cacheKey) return;
    setDeletingId(executionId);
    setError(null);
    try {
      await deleteLabExecution(auth.accessToken, orgId, executionId);
      setRuns((prev) => {
        const next = prev.filter((r) => r.id !== executionId);
        setCached(cacheKey, next);
        return next;
      });
      invalidatePrefix(`${orgId}:overview`);
      invalidatePrefix(`${orgId}:showcase`);
      setExpandedId((prev) => (prev === executionId ? null : prev));
      setDetailsById((prev) => {
        const next = { ...prev };
        delete next[executionId];
        return next;
      });
    } catch (err: unknown) {
      setError(err instanceof ApiClientError ? err.message : "Could not delete lab run.");
    } finally {
      setDeletingId(null);
    }
  };

  const loadRuns = useCallback(async () => {
    if (!auth.accessToken || !orgId || !cacheKey) return;
    const cached = getCached<ExecutionSummaryResponse[]>(cacheKey, 60_000);
    if (cached) {
      setRuns(cached);
    } else {
      setLoading(true);
    }
    setError(null);
    try {
      const items = await listExecutions(auth.accessToken, orgId, true);
      setRuns(items);
      setCached(cacheKey, items);
    } catch (err: unknown) {
      setError(err instanceof ApiClientError ? err.message : "Could not load lab runs.");
    } finally {
      setLoading(false);
    }
  }, [auth.accessToken, cacheKey, orgId]);

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  const toggleExpand = async (executionId: string) => {
    if (expandedId === executionId) {
      setExpandedId(null);
      return;
    }
    setExpandedId(executionId);
    setDetailError(null);
    if (detailsById[executionId] || !auth.accessToken || !auth.selectedOrg) return;
    setDetailLoadingId(executionId);
    try {
      const detail = await getLabExecutionDetail(
        auth.accessToken,
        auth.selectedOrg.org_id,
        executionId,
      );
      setDetailsById((prev) => ({ ...prev, [executionId]: detail }));
    } catch (err: unknown) {
      setDetailError(
        err instanceof ApiClientError ? err.message : "Could not load execution details.",
      );
    } finally {
      setDetailLoadingId(null);
    }
  };

  if (!auth.accessToken || !auth.selectedOrg) {
    return (
      <EmptyState
        title="Sign in to view lab runs"
        description="Lab-only executions are isolated to your organization and visible to admin, analyst, or viewer roles."
        phaseNote="Lab Only"
      />
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border-subtle bg-obsidian-secondary px-4 py-3 text-xs text-text-secondary">
        <span>
          Showing <strong className="text-ivory">{runs.length}</strong> lab-only run(s). Customer
          runs stay separated under <strong className="text-gold-soft">Customer → Past Runs</strong>
          .
        </span>
        <Link
          to="/provenance-dag"
          className="ag-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-gold-soft"
        >
          <GitBranch className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
          Open Claim Map
        </Link>
      </div>

      {error ? (
        <ErrorState title="Could not load lab runs" message={error} onRetry={loadRuns} />
      ) : null}
      {loading ? <LoadingState label="Loading lab-only runs..." /> : null}

      {!loading && runs.length === 0 ? (
        <EmptyState
          title="No lab runs recorded"
          description="Lab-only workflow executions will appear here. Customer tasks are shown only in Customer → Past Runs."
          phaseNote="Lab Only"
        />
      ) : (
        <div className="space-y-3">
          {runs.map((run) => {
            const isOpen = expandedId === run.id;
            const detail = detailsById[run.id];
            const isLoadingDetail = detailLoadingId === run.id;
            const isCompleted = run.status === "completed";
            return (
              <div key={run.id} className="ag-glass rounded-xl p-4">
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs font-semibold text-gold-soft">
                        {run.id.slice(0, 8)}
                      </span>
                      <span className="truncate font-heading text-sm font-semibold text-ivory">
                        {run.task_preview || "Lab workflow execution"}
                      </span>
                      <span className="rounded-full border border-border-subtle bg-surface-primary px-2 py-0.5 text-[10px] text-text-secondary uppercase">
                        {run.topology} · seed #{run.seed}
                      </span>
                      <span className="rounded-full border border-border-subtle bg-obsidian px-2 py-0.5 font-mono text-[10px] font-semibold text-info uppercase">
                        {run.mode}
                      </span>
                    </div>
                    <div className="mt-1.5 flex flex-wrap items-center gap-3 text-xs text-text-muted">
                      <span
                        className={`inline-flex items-center gap-1 font-medium ${
                          isCompleted
                            ? "text-success"
                            : run.status === "failed"
                              ? "text-error"
                              : "text-warning"
                        }`}
                      >
                        {isCompleted ? (
                          <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                        ) : (
                          <TriangleAlert className="h-3.5 w-3.5" aria-hidden="true" />
                        )}
                        {run.status}
                      </span>
                      <span className="font-mono text-[11px]">
                        {run.tokens_used.toLocaleString()} / {run.token_budget.toLocaleString()} tok
                      </span>
                      <span>{new Date(run.created_at).toLocaleString()}</span>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void toggleExpand(run.id)}
                      className="ag-btn-secondary inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs text-gold-soft"
                    >
                      {isOpen ? "Hide" : "Inspect"}
                      {isOpen ? (
                        <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
                      ) : (
                        <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                      )}
                    </button>
                    {canDelete ? (
                      <button
                        type="button"
                        disabled={deletingId === run.id}
                        onClick={() => void handleDelete(run.id)}
                        className="ag-btn-secondary rounded-lg p-1.5 text-text-muted hover:border-error/50 hover:text-error disabled:opacity-50"
                        aria-label="Delete lab run from history"
                        title="Deletes this lab run and its linked steps, evidence, claims, and checks (security log is kept)."
                      >
                        <Trash2 className="h-4 w-4" aria-hidden="true" />
                      </button>
                    ) : null}
                  </div>
                </div>

                {isOpen ? (
                  <div className="mt-4 space-y-4 border-t border-border-subtle pt-4 text-xs">
                    {isLoadingDetail ? (
                      <LoadingState label="Loading steps and evidence..." />
                    ) : detailError && !detail ? (
                      <p className="text-error">{detailError}</p>
                    ) : detail ? (
                      <>
                        {detail.task_prompt ? (
                          <div>
                            <div className="ag-metric-label">Task Prompt</div>
                            <p className="mt-1.5 whitespace-pre-wrap rounded-lg border border-border-subtle bg-obsidian p-3 text-text-secondary">
                              {detail.task_prompt}
                            </p>
                          </div>
                        ) : null}

                        {detail.error_message ? (
                          <div className="rounded-lg border border-error/45 bg-error/10 p-3 text-ivory">
                            {detail.error_message}
                          </div>
                        ) : null}

                        <div>
                          <div className="mb-2 flex items-center gap-1.5 ag-metric-label">
                            <Layers className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
                            Agent Steps ({detail.steps.length})
                          </div>
                          {detail.steps.length === 0 ? (
                            <p className="text-text-muted">No step records stored for this run.</p>
                          ) : (
                            <div className="space-y-2">
                              {detail.steps.map((st, idx) => (
                                <div
                                  key={st.id}
                                  className="rounded-lg border border-border-subtle bg-obsidian p-3"
                                >
                                  <div className="flex flex-wrap items-center justify-between gap-2">
                                    <span className="font-semibold text-ivory">
                                      {idx + 1}. {st.agent_role}
                                    </span>
                                    <span className="inline-flex items-center gap-2 font-mono text-[10px] text-text-muted">
                                      <Clock className="h-3 w-3" aria-hidden="true" />
                                      {formatDuration(st.latency_ms)} · {st.tokens_used} tok ·{" "}
                                      {st.status}
                                    </span>
                                  </div>
                                  <p className="mt-1.5 max-h-40 overflow-y-auto whitespace-pre-wrap text-[11px] text-text-secondary">
                                    {summarizeStepOutput(st.output_summary)}
                                  </p>
                                </div>
                              ))}
                            </div>
                          )}
                        </div>

                        {detail.evidence.length > 0 ? (
                          <div>
                            <div className="mb-2 flex items-center gap-1.5 ag-metric-label">
                              <FileText className="h-3.5 w-3.5 text-info" aria-hidden="true" />
                              Captured Evidence ({detail.evidence.length})
                            </div>
                            <div className="space-y-2">
                              {detail.evidence.map((ev) => (
                                <div
                                  key={ev.id}
                                  className="rounded-lg border border-border-subtle bg-obsidian p-3"
                                >
                                  <div className="flex flex-wrap items-center justify-between gap-2">
                                    <span className="font-semibold text-ivory">
                                      {ev.source_id} ({ev.source_type})
                                    </span>
                                    <span className="font-mono text-[10px] text-text-muted">
                                      sha256:{ev.raw_payload_sha256.slice(0, 12)}
                                    </span>
                                  </div>
                                  <p className="mt-1.5 max-h-32 overflow-y-auto whitespace-pre-wrap text-[11px] text-text-secondary">
                                    {ev.snippet}
                                  </p>
                                </div>
                              ))}
                            </div>
                          </div>
                        ) : null}
                      </>
                    ) : null}
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
