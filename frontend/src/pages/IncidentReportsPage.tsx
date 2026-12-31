import { CheckCircle2, ShieldAlert, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { ApiClientError, listCustomerIncidents } from "../api/client";
import { SpeakButton } from "../components/SpeakButton";
import { EmptyState, ErrorState, LoadingState } from "../components/StatePanel";
import { VoiceErrorReportPanel } from "../components/VoiceErrorReportPanel";
import { useAuth } from "../contexts/AuthContext";
import type { IncidentReportResponse } from "../types/api";

export function IncidentReportsPage() {
  const { t } = useTranslation();
  const auth = useAuth();
  const [incidents, setIncidents] = useState<IncidentReportResponse[]>([]);
  const [selectedIncidentId, setSelectedIncidentId] = useState<string>("");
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
        <div className="flex flex-wrap items-center gap-4 text-[11px] text-text-secondary">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-error" /> Root cause
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-warning" /> Affected
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-success" /> Healed
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-text-muted" /> Untouched
          </span>
        </div>
      </div>

      {incidents.length > 0 ? (
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <label htmlFor="incident-rerun-select" className="text-text-secondary">
            {t("voice.linkRunLabel")}
          </label>
          <select
            id="incident-rerun-select"
            value={selectedIncidentId}
            onChange={(e) => setSelectedIncidentId(e.target.value)}
            className="ag-input rounded-lg px-3 py-1.5 text-xs"
          >
            <option value="">{t("voice.linkRunNone")}</option>
            {incidents.map((inc) => (
              <option key={inc.id} value={inc.id}>
                {inc.execution_id.slice(0, 8)} · {inc.root_cause_agent} · {inc.root_cause_kind}
              </option>
            ))}
          </select>
        </div>
      ) : null}

      <VoiceErrorReportPanel
        accessToken={auth.accessToken}
        orgId={auth.selectedOrg.org_id}
        executionId={
          incidents.find((i) => i.id === selectedIncidentId)?.execution_id ?? null
        }
        claimId={
          incidents.find((i) => i.id === selectedIncidentId)?.root_cause_claim_id ?? null
        }
        showHistory={true}
      />

      {incidents.length === 0 ? (
        <EmptyState
          title="No incidents recorded"
          description="Clean runs never create issues. When a real mismatch or unsupported claim is found, AgentGuard opens an evidence-backed report and runs the Fix Ladder."
          phaseNote="All Clear"
        />
      ) : (
        <div className="space-y-5">
          {incidents.map((inc) => (
            <div key={inc.id} className="ag-glass space-y-4 rounded-xl p-6">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap items-center gap-2">
                  {inc.final_status === "fixed_and_verified" ? (
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-success/45 bg-success/10 px-2.5 py-0.5 text-xs font-semibold text-success">
                      <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                      Fixed and verified
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-warning/45 bg-warning/10 px-2.5 py-0.5 text-xs font-semibold text-warning">
                      <TriangleAlert className="h-3.5 w-3.5" aria-hidden="true" />
                      Provisional
                    </span>
                  )}
                  <span className="rounded-full border border-error/45 bg-error/10 px-2.5 py-0.5 text-xs text-ivory">
                    {inc.root_cause_kind} · {inc.root_cause_agent}
                  </span>
                </div>
                <Link
                  to={`/my-runs/${inc.execution_id}`}
                  className="text-xs font-semibold text-gold-soft hover:underline"
                >
                  Open Run
                </Link>
              </div>

              <div className="flex flex-wrap items-start justify-between gap-3">
                <p className="flex-1 text-sm leading-relaxed text-ivory">{inc.plain_summary}</p>
                <SpeakButton text={inc.plain_summary} />
              </div>
              <div className="rounded-lg border border-border-subtle bg-obsidian p-3 text-xs text-text-secondary">
                <strong className="text-ivory">Detection Evidence:</strong>{" "}
                {inc.detection_evidence}
              </div>

              {inc.conflicts_note ? (
                <div className="flex items-start gap-2 rounded-lg border border-warning/40 bg-warning/10 p-3 text-xs text-ivory">
                  <ShieldAlert
                    className="mt-0.5 h-4 w-4 shrink-0 text-warning"
                    aria-hidden="true"
                  />
                  <span>{inc.conflicts_note}</span>
                </div>
              ) : null}

              <div className="flex flex-wrap gap-2 text-xs">
                <span className="rounded border border-error/45 bg-error/10 px-2 py-1 text-ivory">
                  Root cause: {inc.root_cause_agent}
                </span>
                {inc.rerun_steps.map((s) => (
                  <span
                    key={`rerun-${inc.id}-${s}`}
                    className={`rounded border px-2 py-1 ${
                      inc.final_status === "fixed_and_verified"
                        ? "border-success/45 bg-success/10 text-ivory"
                        : "border-warning/45 bg-warning/10 text-ivory"
                    }`}
                  >
                    {inc.final_status === "fixed_and_verified" ? "Healed" : "Affected"}: {s}
                  </span>
                ))}
                {inc.preserved_steps.map((s) => (
                  <span
                    key={`keep-${inc.id}-${s}`}
                    className="rounded border border-border-subtle bg-surface-primary px-2 py-1 text-text-secondary"
                  >
                    Untouched: {s}
                  </span>
                ))}
              </div>

              <div className="grid gap-3 md:grid-cols-2">
                <div className="rounded-lg border border-error/35 bg-obsidian p-3.5 text-xs">
                  <div className="font-heading text-[11px] font-semibold tracking-wider text-error uppercase">
                    Before
                  </div>
                  <p className="mt-1.5 whitespace-pre-wrap text-text-secondary">{inc.before_text}</p>
                </div>
                <div className="rounded-lg border border-success/35 bg-obsidian p-3.5 text-xs">
                  <div className="font-heading text-[11px] font-semibold tracking-wider text-success uppercase">
                    After
                  </div>
                  <p className="mt-1.5 whitespace-pre-wrap text-ivory">{inc.after_text}</p>
                </div>
              </div>

              <div className="space-y-1.5 border-t border-border-subtle pt-3.5">
                <div className="ag-metric-label mb-2">
                  Fix Ladder Timeline ({inc.attempts_count} steps · {inc.fix_latency_ms.toFixed(1)}{" "}
                  ms · {inc.fix_tokens_used} tokens)
                </div>
                {inc.ladder_timeline.map((step) => (
                  <div
                    key={`${inc.id}-step-${step.step}`}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border-subtle/70 bg-obsidian px-3 py-2 text-xs"
                  >
                    <span className="font-mono text-gold-soft">
                      #{step.step} {step.action_type}
                    </span>
                    <span className="flex-1 text-text-secondary">{step.note}</span>
                    <span className="font-mono text-[10px] font-semibold text-text-muted uppercase">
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
