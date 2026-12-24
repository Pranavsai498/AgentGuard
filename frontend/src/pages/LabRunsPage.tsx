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
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border-subtle bg-navy-900 px-4 py-3 text-xs text-slate-300">
        <span>
          Showing <strong className="text-white">{runs.length}</strong> lab-only run(s). Customer
          runs stay separated under <strong className="text-teal-200">Customer → Past Runs</strong>.
        </span>
        <Link
          to="/provenance-dag"
          className="inline-flex items-center gap-1.5 rounded-lg border border-border-subtle bg-navy-950 px-3 py-1.5 font-medium text-teal-200 hover:border-teal-accent/50"
        >
          <GitBranch className="h-3.5 w-3.5" aria-hidden="true" />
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
              <div
                key={run.id}
                className="ag-glass rounded-2xl p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs font-semibold text-teal-300">
                        {run.id.slice(0, 8)}
                      </span>
                      <span className="truncate text-sm font-semibold text-white">
                        {run.task_preview || "Lab workflow execution"}
                      </span>
                      <span className="rounded-full border border-border-subtle bg-navy-850 px-2 py-0.5 text-[10px] text-slate-300 uppercase">
                        {run.topology} · seed #{run.seed}
                      </span>
                      <span className="rounded-full border border-border-subtle bg-navy-950 px-2 py-0.5 text-[10px] font-semibold text-sky-300 uppercase">
                        {run.mode}
                      </span>
                    </div>
                    <div className="mt-1.5 flex flex-wrap items-center gap-3 text-xs text-slate-400">
                      <span
                        className={`inline-flex items-center gap-1 font-medium ${
                          isCompleted
                            ? "text-emerald-300"
                            : run.status === "failed"
                              ? "text-red-300"
                              : "text-orange-300"
                        }`}
                      >
                        {isCompleted ? (
                          <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                        ) : (
                          <TriangleAlert className="h-3.5 w-3.5" aria-hidden="true" />
                        )}
                        {run.status}
                      </span>
                      <span>
                        {run.tokens_used.toLocaleString()} / {run.token_budget.toLocaleString()} tok
                      </span>
                      <span>{new Date(run.created_at).toLocaleString()}</span>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void toggleExpand(run.id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-border-subtle bg-navy-850 px-3 py-1.5 text-xs font-medium text-teal-200 hover:border-teal-accent/50"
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
                        className="rounded-lg border border-border-subtle bg-navy-850 p-1.5 text-slate-400 hover:border-red-500/40 hover:text-red-300 disabled:opacity-50"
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
                      <p className="text-red-300">{detailError}</p>
                    ) : detail ? (
                      <>
                        {detail.task_prompt ? (
                          <div>
                            <div className="text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
                              Task Prompt
                            </div>
                            <p className="mt-1 whitespace-pre-wrap rounded-xl border border-border-subtle bg-navy-950 p-3 text-slate-200">
                              {detail.task_prompt}
                            </p>
                          </div>
                        ) : null}

                        {detail.error_message ? (
                          <div className="rounded-xl border border-red-500/40 bg-red-500/10 p-3 text-red-200">
                            {detail.error_message}
                          </div>
                        ) : null}

                        <div>
                          <div className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
                            <Layers className="h-3.5 w-3.5 text-teal-300" aria-hidden="true" />
                            Agent Steps ({detail.steps.length})
                          </div>
                          {detail.steps.length === 0 ? (
                            <p className="text-slate-400">No step records stored for this run.</p>
                          ) : (
                            <div className="space-y-2">
                              {detail.steps.map((st, idx) => (
                                <div
                                  key={st.id}
                                  className="rounded-xl border border-border-subtle bg-navy-950 p-3"
                                >
                                  <div className="flex flex-wrap items-center justify-between gap-2">
                                    <span className="font-semibold text-white">
                                      {idx + 1}. {st.agent_role}
                                    </span>
                                    <span className="inline-flex items-center gap-2 text-[11px] text-slate-400">
                                      <Clock className="h-3 w-3" aria-hidden="true" />
                                      {formatDuration(st.latency_ms)} · {st.tokens_used} tok ·{" "}
                                      {st.status}
                                    </span>
                                  </div>
                                  <p className="mt-1.5 max-h-40 overflow-y-auto whitespace-pre-wrap text-[11px] text-slate-300">
                                    {summarizeStepOutput(st.output_summary)}
                                  </p>
                                </div>
                              ))}
                            </div>
                          )}
                        </div>

                        {detail.evidence.length > 0 ? (
                          <div>
                            <div className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
                              <FileText className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" />
                              Captured Evidence ({detail.evidence.length})
                            </div>
                            <div className="space-y-2">
                              {detail.evidence.map((ev) => (
                                <div
                                  key={ev.id}
                                  className="rounded-xl border border-border-subtle bg-navy-950 p-3"
                                >
                                  <div className="flex flex-wrap items-center justify-between gap-2">
                                    <span className="font-semibold text-white">
                                      {ev.source_id} ({ev.source_type})
                                    </span>
                                    <span className="font-mono text-[10px] text-slate-400">
                                      sha256:{ev.raw_payload_sha256.slice(0, 12)}
                                    </span>
                                  </div>
                                  <p className="mt-1 max-h-32 overflow-y-auto whitespace-pre-wrap text-[11px] text-slate-300">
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
