import { CheckCircle2, ShieldAlert, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiClientError, listCustomerIncidents } from "../api/client";
import { EmptyState, ErrorState, LoadingState } from "../components/StatePanel";
import { useAuth } from "../contexts/AuthContext";
import type { IncidentReportResponse } from "../types/api";

export function IncidentReportsPage() {
  const auth = useAuth();
  const [incidents, setIncidents] = useState<IncidentReportResponse[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!auth.accessToken || !auth.selectedOrg) return;
    setLoading(true);
    setError(null);
    try {
      setIncidents(await listCustomerIncidents(auth.accessToken, auth.selectedOrg.org_id, false));
    } catch (err: unknown) {
      setError(err instanceof ApiClientError ? err.message : "Could not load issues & fixes.");
    } finally {
      setLoading(false);
    }
  }, [auth.accessToken, auth.selectedOrg]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!auth.accessToken || !auth.selectedOrg) {
    return (
      <EmptyState
        title="Sign in to view incidents"
        description="Issues & Fixes are tenant-isolated and only appear after a real mistake is detected."
        phaseNote="Clean-Run Default"
      />
    );
  }
  if (loading) return <LoadingState label="Loading issues & fixes..." />;
  if (error) return <ErrorState title="Incident lookup failed" message={error} onRetry={load} />;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-300">
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-red-500" /> Root cause
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-orange-400" /> Affected
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-emerald-400" /> Healed
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-slate-500" /> Untouched
          </span>
        </div>
      </div>

      {incidents.length === 0 ? (
        <EmptyState
          title="No incidents recorded"
          description="Clean runs never create issues. When a real mismatch or unsupported claim is found, AgentGuard opens an evidence-backed report and runs the Fix Ladder."
          phaseNote="All Clear"
        />
      ) : (
        <div className="space-y-5">
          {incidents.map((inc) => (
            <div
              key={inc.id}
              className="space-y-4 rounded-2xl border border-border-subtle bg-navy-900 p-6"
            >
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap items-center gap-2">
                  {inc.final_status === "fixed_and_verified" ? (
                    <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-xs font-semibold text-emerald-200">
                      <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                      Fixed and verified
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 rounded-full border border-orange-500/40 bg-orange-500/15 px-2.5 py-0.5 text-xs font-semibold text-orange-200">
                      <TriangleAlert className="h-3.5 w-3.5" aria-hidden="true" />
                      Provisional
                    </span>
                  )}
                  <span className="rounded-full border border-red-500/40 bg-red-500/15 px-2.5 py-0.5 text-xs text-red-200">
                    {inc.root_cause_kind} · {inc.root_cause_agent}
                  </span>
                </div>
                <Link
                  to={`/my-runs/${inc.execution_id}`}
                  className="text-xs font-semibold text-teal-300 hover:underline"
                >
                  Open Run
                </Link>
              </div>

              <p className="text-sm text-slate-100">{inc.plain_summary}</p>
              <div className="rounded-lg border border-border-subtle bg-navy-950 p-3 text-xs text-slate-300">
                <strong className="text-white">Detection Evidence:</strong> {inc.detection_evidence}
              </div>

              {inc.conflicts_note ? (
                <div className="flex items-start gap-2 rounded-lg border border-orange-500/30 bg-orange-500/10 p-3 text-xs text-orange-200">
                  <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-orange-400" aria-hidden="true" />
                  <span>{inc.conflicts_note}</span>
                </div>
              ) : null}

              <div className="flex flex-wrap gap-2 text-xs">
                <span className="rounded border border-red-500/40 bg-red-500/10 px-2 py-1 text-red-200">
                  Root cause: {inc.root_cause_agent}
                </span>
                {inc.rerun_steps.map((s) => (
                  <span
                    key={`rerun-${inc.id}-${s}`}
                    className={`rounded border px-2 py-1 ${
                      inc.final_status === "fixed_and_verified"
                        ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                        : "border-orange-500/40 bg-orange-500/10 text-orange-200"
                    }`}
                  >
                    {inc.final_status === "fixed_and_verified" ? "Healed" : "Affected"}: {s}
                  </span>
                ))}
                {inc.preserved_steps.map((s) => (
                  <span
                    key={`keep-${inc.id}-${s}`}
                    className="rounded border border-slate-600/40 bg-slate-700/20 px-2 py-1 text-slate-300"
                  >
                    Untouched: {s}
                  </span>
                ))}
              </div>

              <div className="grid gap-3 md:grid-cols-2">
                <div className="rounded-xl border border-red-500/30 bg-navy-950 p-3 text-xs">
                  <div className="font-semibold text-red-300">Before</div>
                  <p className="mt-1 whitespace-pre-wrap text-slate-200">{inc.before_text}</p>
                </div>
                <div className="rounded-xl border border-emerald-500/30 bg-navy-950 p-3 text-xs">
                  <div className="font-semibold text-emerald-300">After</div>
                  <p className="mt-1 whitespace-pre-wrap text-slate-200">{inc.after_text}</p>
                </div>
              </div>

              <div className="space-y-1.5 border-t border-border-subtle pt-3">
                <div className="text-xs font-semibold text-slate-300">
                  Fix Ladder Timeline ({inc.attempts_count} steps · {inc.fix_latency_ms.toFixed(1)} ms ·{" "}
                  {inc.fix_tokens_used} tokens)
                </div>
                {inc.ladder_timeline.map((step) => (
                  <div
                    key={`${inc.id}-step-${step.step}`}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-navy-950 px-3 py-2 text-xs"
                  >
                    <span className="font-mono text-teal-300">
                      #{step.step} {step.action_type}
                    </span>
                    <span className="flex-1 text-slate-300">{step.note}</span>
                    <span className="text-[11px] font-semibold text-slate-400 uppercase">
                      {step.status}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
