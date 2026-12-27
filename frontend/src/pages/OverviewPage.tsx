import { Activity, CheckCircle2, Clock, Lock, RefreshCw, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import {
  fetchAdminShowcase,
  fetchOrgOverview,
  getApiBaseUrl,
  recalculateAgentHealth,
} from "../api/client";
import { SplitScreenDemo } from "../components/SplitScreenDemo";
import { EmptyState, ErrorState, LoadingState } from "../components/StatePanel";
import { useAuth } from "../contexts/AuthContext";
import type { HealthState } from "../hooks/useHealth";
import { getCached, setCached } from "../lib/swrCache";
import type { OrgOverviewResponse, ShowcaseReplayItem } from "../types/api";

interface OverviewPageProps {
  health: HealthState;
}

const PIPELINE_STAGES = [
  "TEST",
  "DETECT",
  "TRACE",
  "VERIFY",
  "CONTAIN",
  "RECOVER",
  "MEASURE",
] as const;

export function OverviewPage({ health }: OverviewPageProps) {
  const auth = useAuth();
  const orgId = auth.selectedOrg?.org_id ?? null;
  const overviewKey = orgId ? `${orgId}:overview` : null;
  const showcaseKey = orgId ? `${orgId}:showcase` : null;
  const [overview, setOverview] = useState<OrgOverviewResponse | null>(() =>
    overviewKey ? getCached<OrgOverviewResponse>(overviewKey, 60_000) : null,
  );
  const [showcase, setShowcase] = useState<ShowcaseReplayItem[]>(() =>
    showcaseKey ? (getCached<ShowcaseReplayItem[]>(showcaseKey, 60_000) ?? []) : [],
  );
  const [syncingHealth, setSyncingHealth] = useState(false);
  const [syncError, setSyncError] = useState<string | null>(null);

  const loadOverview = useCallback(() => {
    if (!auth.accessToken || !orgId || !overviewKey || !showcaseKey) {
      setOverview(null);
      setShowcase([]);
      return;
    }
    const cachedOverview = getCached<OrgOverviewResponse>(overviewKey, 60_000);
    if (cachedOverview) setOverview(cachedOverview);
    const cachedShowcase = getCached<ShowcaseReplayItem[]>(showcaseKey, 60_000);
    if (cachedShowcase) setShowcase(cachedShowcase);
    fetchOrgOverview(auth.accessToken, orgId)
      .then((res) => {
        setOverview(res);
        setCached(overviewKey, res);
      })
      .catch(() => {
        if (!cachedOverview) setOverview(null);
      });
    if (auth.selectedOrg?.role === "admin" || auth.selectedOrg?.role === "analyst") {
      fetchAdminShowcase(auth.accessToken, orgId)
        .then((items) => {
          setShowcase(items);
          setCached(showcaseKey, items);
        })
        .catch(() => {
          if (!cachedShowcase) setShowcase([]);
        });
    } else {
      setShowcase([]);
    }
  }, [auth.accessToken, auth.selectedOrg?.role, orgId, overviewKey, showcaseKey]);

  useEffect(() => {
    loadOverview();
  }, [loadOverview]);

  const handleRecalculateHealth = async () => {
    if (!auth.accessToken || !orgId || !overviewKey) return;
    setSyncingHealth(true);
    setSyncError(null);
    try {
      const updated = await recalculateAgentHealth(auth.accessToken, orgId);
      setOverview((prev) => {
        if (!prev) return prev;
        const next = { ...prev, agents: updated };
        setCached(overviewKey, next);
        return next;
      });
    } catch (err: unknown) {
      setSyncError(err instanceof Error ? err.message : "Could not recalculate agent scores.");
    } finally {
      setSyncingHealth(false);
    }
  };

  const canRecalculate =
    auth.selectedOrg?.role === "admin" || auth.selectedOrg?.role === "analyst";

  const TOTAL_LABELS: Record<string, string> = {
    workflows: "Workflows",
    executions: "Executions",
    claims: "Claims",
    recoveries: "Recoveries",
    flagged_verifications: "Flagged Checks",
  };

  if (health.status === "loading") {
    return <LoadingState label="Contacting AgentGuard backend /health endpoint..." />;
  }

  if (health.status === "error" || !health.data) {
    return (
      <div className="space-y-6">
        <ErrorState
          title="Backend health check failed"
          message={health.error ?? "Unable to read /health from the API."}
          onRetry={health.refresh}
        />
        <div className="rounded-xl border border-border-subtle bg-obsidian-secondary p-5 text-sm text-text-secondary">
          <p className="ag-metric-label">Target API origin</p>
          <p className="mt-1.5 font-mono text-xs text-gold-soft">
            {getApiBaseUrl() || (typeof window !== "undefined" ? window.location.origin : "")}
            /health
          </p>
        </div>
      </div>
    );
  }

  const info = health.data;

  return (
    <div className="space-y-6">
      <SplitScreenDemo defaultMode={info.mode} localOnlyMode={info.local_only_mode} />

      {/* Live backend status */}
      <section aria-label="Live backend status" className="ag-glass rounded-xl p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-2">
            <div className="inline-flex items-center gap-2 font-heading text-[10px] font-semibold tracking-[0.14em] text-success uppercase">
              <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
              Backend API Connected
            </div>
            <h2 className="font-display text-2xl font-normal tracking-tight text-ivory">
              AgentGuard Control Plane
            </h2>
            <p className="max-w-2xl text-sm leading-relaxed text-text-secondary">
              All 5 Customer and 5 Lab views are live. Metrics reflect real stored database runs —
              zero invented statistics.
            </p>
          </div>
          <div className="rounded-lg border border-border-subtle bg-surface-primary px-4 py-3 text-right">
            <div className="ag-metric-label">Version</div>
            <div className="mt-0.5 font-mono text-lg font-semibold text-gold-soft">
              {info.version}
            </div>
          </div>
        </div>

        <div className="mt-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <div className="ag-panel rounded-xl p-4">
            <div className="flex items-center gap-2 ag-metric-label">
              <ShieldCheck className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
              Execution Mode
            </div>
            <div className="mt-2.5 font-heading text-2xl font-semibold text-ivory">
              {info.mode}
            </div>
            <div className="mt-1 text-xs text-text-muted">
              {info.mode === "MOCK"
                ? "Deterministic offline agents (not real LLM calls)"
                : "Live LLM provider configured"}
            </div>
          </div>

          <div className="ag-panel rounded-xl p-4">
            <div className="flex items-center gap-2 ag-metric-label">
              <Lock className="h-3.5 w-3.5 text-info" aria-hidden="true" />
              Privacy &amp; Connectivity
            </div>
            <div className="mt-2.5 font-heading text-2xl font-semibold text-ivory">
              {info.local_only_mode ? "Local-Only" : "External Allowed"}
            </div>
            <div className="mt-1 text-xs text-text-muted">
              DB: {info.database_configured ? "Yes" : "No"} · Auth:{" "}
              {info.auth_configured ? "Yes" : "No"}
            </div>
          </div>

          <div className="ag-panel rounded-xl p-4">
            <div className="flex items-center gap-2 ag-metric-label">
              <ShieldCheck
                className={`h-3.5 w-3.5 ${info.kill_switch_active ? "text-error" : "text-success"}`}
                aria-hidden="true"
              />
              Kill Switch
            </div>
            <div className="mt-2.5 font-heading text-2xl font-semibold text-ivory">
              {info.kill_switch_active ? "ACTIVE" : "Armed (Off)"}
            </div>
            <div className="mt-1 text-xs text-text-muted">Environment: {info.environment}</div>
          </div>

          <div className="ag-panel rounded-xl p-4">
            <div className="flex items-center gap-2 ag-metric-label">
              <Clock className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
              Last Health Check
            </div>
            <div className="mt-2.5 font-mono text-base font-semibold text-ivory">
              {new Date(info.timestamp).toLocaleTimeString()}
            </div>
            <div className="mt-1 truncate font-mono text-[11px] text-text-muted">
              {getApiBaseUrl() || (typeof window !== "undefined" ? window.location.origin : "")}
            </div>
          </div>
        </div>
      </section>

      {overview ? (
        <div className="grid gap-6 lg:grid-cols-12">
          <section className="ag-glass space-y-5 rounded-xl p-5 lg:col-span-7">
            <h3 className="flex items-center gap-2 font-heading text-xs font-semibold tracking-[0.12em] text-ivory uppercase">
              <Activity className="h-4 w-4 text-gold" aria-hidden="true" />
              Organization Totals (Real DB)
            </h3>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
              {Object.entries(overview.totals).map(([k, v]) => (
                <div key={k} className="ag-panel rounded-lg p-3.5">
                  <div className="ag-metric-label text-[10px] leading-tight">
                    {TOTAL_LABELS[k] ?? k.replaceAll("_", " ")}
                  </div>
                  <div className="mt-1.5 font-heading text-2xl font-semibold tabular-nums text-gold-soft">
                    {v}
                  </div>
                </div>
              ))}
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border-subtle pt-4">
              <div>
                <h4 className="font-heading text-xs font-semibold tracking-[0.1em] text-ivory uppercase">
                  Agent Health
                </h4>
                <p className="mt-0.5 text-[11px] text-text-muted">
                  Live Beta-Laplace trust from real stored claims · Quarantined if &lt; 0.45, ≥ 2
                  rejected, or prompt injection.
                </p>
              </div>
              {canRecalculate ? (
                <button
                  type="button"
                  disabled={syncingHealth}
                  onClick={() => void handleRecalculateHealth()}
                  className="ag-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[11px] disabled:opacity-50"
                >
                  <RefreshCw
                    className={`h-3 w-3 text-gold ${syncingHealth ? "animate-spin" : ""}`}
                    aria-hidden="true"
                  />
                  {syncingHealth ? "Syncing…" : "Sync Scores"}
                </button>
              ) : null}
            </div>
            {syncError ? <p className="text-xs text-error">{syncError}</p> : null}
            {overview.agents.length === 0 ? (
              <p className="text-xs text-text-muted">No agent trust records stored yet.</p>
            ) : (
              <div className="grid gap-3 sm:grid-cols-2">
                {overview.agents.map((ag) => {
                  const pct = Math.round(Math.max(0, Math.min(1, ag.trust_score)) * 100);
                  const healthy = !ag.quarantined && ag.trust_score >= 0.7;
                  const statusLabel = ag.quarantined
                    ? "QUARANTINED"
                    : healthy
                      ? "HEALTHY"
                      : "WATCH";
                  const barColor = ag.quarantined
                    ? "bg-warning"
                    : healthy
                      ? "bg-success"
                      : "bg-info";
                  const badgeColor = ag.quarantined
                    ? "border-warning/45 bg-warning/10 text-warning"
                    : healthy
                      ? "border-success/45 bg-success/10 text-success"
                      : "border-info/45 bg-info/10 text-info";
                  const verified = ag.verified_count ?? 0;
                  const review = ag.needs_review_count ?? 0;
                  const rejected = ag.rejected_count ?? 0;
                  const total = ag.total_claims ?? verified + review + rejected;
                  return (
                    <div
                      key={ag.name}
                      className={`rounded-lg border p-3.5 text-xs ${
                        ag.quarantined
                          ? "border-warning/40 bg-warning/[0.04]"
                          : "border-border-subtle bg-obsidian"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-xs font-semibold text-ivory uppercase">
                          {ag.name}
                        </span>
                        <span
                          className={`rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold ${badgeColor}`}
                        >
                          {ag.trust_score.toFixed(2)} · {statusLabel}
                        </span>
                      </div>
                      <div className="mt-2.5 h-1.5 overflow-hidden rounded-full bg-surface-secondary">
                        <div
                          className={`h-full transition-all ${barColor}`}
                          style={{ width: `${pct}%` }}
                        />
                      </div>
                      <div className="mt-2.5 flex flex-wrap items-center gap-2 text-[11px]">
                        <span className="text-success">✓ {verified} verified</span>
                        <span className="text-border-strong">·</span>
                        <span className="text-warning">? {review} review</span>
                        <span className="text-border-strong">·</span>
                        <span className={rejected > 0 ? "text-error" : "text-text-muted"}>
                          ✗ {rejected} rejected
                        </span>
                        {total > 0 ? (
                          <span className="ml-auto font-mono text-[10px] text-text-muted">
                            {Math.round((verified / total) * 100)}% pass
                          </span>
                        ) : null}
                      </div>
                      {ag.quarantine_reason ? (
                        <p className="mt-1.5 text-[11px] text-warning">
                          Reason: {ag.quarantine_reason}
                        </p>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          <section className="ag-glass space-y-3 rounded-xl p-5 lg:col-span-5">
            <h3 className="font-heading text-xs font-semibold tracking-[0.12em] text-ivory uppercase">
              Recent Security &amp; Audit Events
            </h3>
            {overview.recent_events.length === 0 ? (
              <p className="text-xs text-text-muted">No audit events recorded yet.</p>
            ) : (
              <div className="divide-y divide-border-subtle/70 rounded-lg border border-border-subtle bg-obsidian text-xs">
                {overview.recent_events.map((ev) => (
                  <div
                    key={ev.sequence_number}
                    className="flex items-center justify-between gap-2 px-3 py-2.5 hover:bg-surface-primary"
                  >
                    <span className="truncate font-mono text-gold-soft">
                      #{ev.sequence_number} {ev.event_type}
                    </span>
                    <span className="shrink-0 font-mono text-[10px] text-text-muted">
                      {ev.actor_role}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      ) : (
        <EmptyState
          title="Sign in to view organization DB totals & agent health"
          description="Signed-out Live Demo previews run strictly in MOCK mode; signed-in runs follow your backend APP_MODE."
        />
      )}

      <section className="ag-glass rounded-xl p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-heading text-xs font-semibold tracking-[0.12em] text-ivory uppercase">
            Admin Showcase · Stored Run Replays
          </h3>
          <span className="rounded-full border border-border-strong bg-surface-primary px-2.5 py-0.5 font-heading text-[10px] font-semibold tracking-[0.08em] text-gold-soft uppercase">
            Replay Only · Real Runs
          </span>
        </div>
        {showcase.length === 0 ? (
          <p className="mt-2.5 text-xs text-text-muted">
            No stored runs available to replay yet (sign in as admin/analyst after running a Lab or
            Customer workflow).
          </p>
        ) : (
          <div className="mt-3.5 space-y-2 text-xs">
            {showcase.slice(0, 6).map((item) => (
              <div
                key={item.execution_id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border-subtle bg-obsidian px-3.5 py-2.5"
              >
                <span className="font-mono text-gold-soft">
                  {item.execution_id.slice(0, 8)} · {item.topology} · {item.mode}
                </span>
                <span className="rounded border border-border-subtle bg-surface-primary px-2 py-0.5 text-[10px] text-text-secondary uppercase">
                  Replay · {item.label}
                </span>
                <span className="text-text-muted">{item.protection_status}</span>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="ag-glass rounded-xl p-5">
        <div className="flex flex-wrap items-center gap-2">
          {PIPELINE_STAGES.map((stage, index) => (
            <div key={stage} className="flex items-center gap-2">
              <span className="rounded-md border border-border-strong bg-surface-primary px-3 py-1.5 font-heading text-[10px] font-semibold tracking-[0.12em] text-ivory">
                {stage}
              </span>
              {index < PIPELINE_STAGES.length - 1 ? (
                <span className="text-text-muted" aria-hidden="true">
                  →
                </span>
              ) : null}
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
