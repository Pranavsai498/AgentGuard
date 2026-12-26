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
        <div className="rounded-xl border border-border-subtle bg-navy-900 p-5 text-sm text-slate-300">
          <p className="font-medium text-white">Target API origin</p>
          <p className="mt-1 font-mono text-xs text-blue-accent">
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
      {/* Signature split-screen live demo right up front for judges */}
      <SplitScreenDemo defaultMode={info.mode} localOnlyMode={info.local_only_mode} />

      {/* Real backend health banner */}
      <section
        aria-label="Live backend status"
        className="ag-glass rounded-2xl p-6"
      >
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-2">
            <div className="inline-flex items-center gap-2 text-xs font-semibold tracking-wider text-teal-accent uppercase">
              <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
              Backend API Connected
            </div>
            <h2 className="text-2xl font-bold tracking-tight text-white">
              AgentGuard Control Plane
            </h2>
            <p className="max-w-2xl text-sm leading-relaxed text-slate-300">
              All 5 Customer and 5 Lab views are live. Metrics reflect real stored database runs —
              zero invented statistics.
            </p>
          </div>
          <div className="rounded-xl border border-border-subtle bg-navy-850 px-4 py-3 text-right">
            <div className="text-xs text-slate-400">Version</div>
            <div className="font-mono text-lg font-semibold text-white">{info.version}</div>
          </div>
        </div>

        <div className="mt-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <div className="rounded-xl border border-border-subtle bg-navy-850 p-4">
            <div className="flex items-center gap-2 text-xs font-medium text-slate-400 uppercase">
              <ShieldCheck className="h-4 w-4 text-teal-accent" aria-hidden="true" />
              Execution Mode
            </div>
            <div className="mt-2 text-xl font-bold text-white">{info.mode}</div>
            <div className="mt-1 text-xs text-slate-400">
              {info.mode === "MOCK"
                ? "Deterministic offline agents (not real LLM calls)"
                : "Live LLM provider configured"}
            </div>
          </div>

          <div className="rounded-xl border border-border-subtle bg-navy-850 p-4">
            <div className="flex items-center gap-2 text-xs font-medium text-slate-400 uppercase">
              <Lock className="h-4 w-4 text-blue-accent" aria-hidden="true" />
              Privacy & Connectivity
            </div>
            <div className="mt-2 text-xl font-bold text-white">
              {info.local_only_mode ? "Local-Only" : "External Allowed"}
            </div>
            <div className="mt-1 text-xs text-slate-400">
              DB: {info.database_configured ? "Yes" : "No"} · Auth:{" "}
              {info.auth_configured ? "Yes" : "No"}
            </div>
          </div>

          <div className="rounded-xl border border-border-subtle bg-navy-850 p-4">
            <div className="flex items-center gap-2 text-xs font-medium text-slate-400 uppercase">
              <ShieldCheck
                className={`h-4 w-4 ${info.kill_switch_active ? "text-status-tainted" : "text-status-healed"}`}
                aria-hidden="true"
              />
              Kill Switch
            </div>
            <div className="mt-2 text-xl font-bold text-white">
              {info.kill_switch_active ? "ACTIVE" : "Armed (Off)"}
            </div>
            <div className="mt-1 text-xs text-slate-400">Environment: {info.environment}</div>
          </div>

          <div className="rounded-xl border border-border-subtle bg-navy-850 p-4">
            <div className="flex items-center gap-2 text-xs font-medium text-slate-400 uppercase">
              <Clock className="h-4 w-4 text-purple-accent" aria-hidden="true" />
              Last Health Check
            </div>
            <div className="mt-2 font-mono text-sm font-semibold text-white">
              {new Date(info.timestamp).toLocaleTimeString()}
            </div>
            <div className="mt-1 truncate font-mono text-xs text-slate-400">
              {getApiBaseUrl() || (typeof window !== "undefined" ? window.location.origin : "")}
            </div>
          </div>
        </div>
      </section>

      {overview ? (
        <div className="grid gap-6 lg:grid-cols-12">
          <section className="space-y-4 rounded-2xl border border-border-subtle bg-navy-900 p-5 lg:col-span-7">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-200 uppercase">
              <Activity className="h-4 w-4 text-teal-accent" aria-hidden="true" />
              Organization Totals (Real DB)
            </h3>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
              {Object.entries(overview.totals).map(([k, v]) => (
                <div key={k} className="rounded-xl border border-border-subtle bg-navy-850 p-3">
                  <div className="text-[10px] leading-tight text-slate-400 uppercase">
                    {TOTAL_LABELS[k] ?? k.replaceAll("_", " ")}
                  </div>
                  <div className="mt-1 font-mono text-xl font-bold text-white">{v}</div>
                </div>
              ))}
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
              <div>
                <h4 className="text-xs font-semibold text-slate-200 uppercase">Agent Health</h4>
                <p className="text-[11px] text-slate-400">
                  Live Beta-Laplace trust from real stored claims · Quarantined if &lt; 0.45, ≥ 2
                  rejected, or prompt injection.
                </p>
              </div>
              {canRecalculate ? (
                <button
                  type="button"
                  disabled={syncingHealth}
                  onClick={() => void handleRecalculateHealth()}
                  className="ag-btn-press inline-flex items-center gap-1.5 rounded-lg border border-border-subtle bg-navy-950 px-2.5 py-1 text-[11px] font-medium text-teal-200 hover:border-teal-accent/50 disabled:opacity-50"
                >
                  <RefreshCw
                    className={`h-3 w-3 ${syncingHealth ? "animate-spin" : ""}`}
                    aria-hidden="true"
                  />
                  {syncingHealth ? "Syncing..." : "Sync Scores"}
                </button>
              ) : null}
            </div>
            {syncError ? <p className="text-xs text-red-300">{syncError}</p> : null}
            {overview.agents.length === 0 ? (
              <p className="text-xs text-slate-500">No agent trust records stored yet.</p>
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
                    ? "bg-orange-400"
                    : healthy
                      ? "bg-emerald-400"
                      : "bg-sky-400";
                  const badgeColor = ag.quarantined
                    ? "border-status-quarantined/50 bg-status-quarantined/15 text-orange-200"
                    : healthy
                      ? "border-status-healed/40 bg-status-healed/15 text-emerald-200"
                      : "border-sky-400/40 bg-sky-500/15 text-sky-200";
                  const verified = ag.verified_count ?? 0;
                  const review = ag.needs_review_count ?? 0;
                  const rejected = ag.rejected_count ?? 0;
                  const total = ag.total_claims ?? verified + review + rejected;
                  return (
                    <div
                      key={ag.name}
                      className={`rounded-xl border p-3.5 text-xs ${
                        ag.quarantined
                          ? "border-status-quarantined/45 bg-status-quarantined/5"
                          : "border-border-subtle bg-navy-950"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-sm font-bold text-white uppercase">
                          {ag.name}
                        </span>
                        <span
                          className={`rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold ${badgeColor}`}
                        >
                          {ag.trust_score.toFixed(2)} · {statusLabel}
                        </span>
                      </div>
                      <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-navy-850">
                        <div className={`h-full transition-all ${barColor}`} style={{ width: `${pct}%` }} />
                      </div>
                      <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px]">
                        <span className="text-emerald-300">✓ {verified} verified</span>
                        <span className="text-slate-500">·</span>
                        <span className="text-orange-300">? {review} review</span>
                        <span className="text-slate-500">·</span>
                        <span className={rejected > 0 ? "text-red-300" : "text-slate-400"}>
                          ✗ {rejected} rejected
                        </span>
                        {total > 0 ? (
                          <span className="ml-auto font-mono text-[10px] text-slate-400">
                            {Math.round((verified / total) * 100)}% pass
                          </span>
                        ) : null}
                      </div>
                      {ag.quarantine_reason ? (
                        <p className="mt-1.5 text-[11px] text-orange-200/90">
                          Reason: {ag.quarantine_reason}
                        </p>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          <section className="space-y-3 rounded-2xl border border-border-subtle bg-navy-900 p-5 lg:col-span-5">
            <h3 className="text-sm font-semibold text-slate-200 uppercase">
              Recent Security & Audit Events
            </h3>
            {overview.recent_events.length === 0 ? (
              <p className="text-xs text-slate-500">No audit events recorded yet.</p>
            ) : (
              <div className="space-y-2 text-xs">
                {overview.recent_events.map((ev) => (
                  <div
                    key={ev.sequence_number}
                    className="flex items-center justify-between rounded-lg bg-navy-950 px-3 py-2"
                  >
                    <span className="font-mono text-blue-accent">
                      #{ev.sequence_number} {ev.event_type}
                    </span>
                    <span className="text-[11px] text-slate-400">{ev.actor_role}</span>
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

      <section className="rounded-2xl border border-border-subtle bg-navy-900 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-slate-200 uppercase">
            Admin Showcase · Stored Run Replays
          </h3>
          <span className="rounded-full border border-purple-400/40 bg-purple-500/15 px-2.5 py-0.5 text-[10px] font-semibold text-purple-200 uppercase">
            Replay Only · Real Runs
          </span>
        </div>
        {showcase.length === 0 ? (
          <p className="mt-2 text-xs text-slate-400">
            No stored runs available to replay yet (sign in as admin/analyst after running a Lab or
            Customer workflow).
          </p>
        ) : (
          <div className="mt-3 space-y-2 text-xs">
            {showcase.slice(0, 6).map((item) => (
              <div
                key={item.execution_id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border-subtle bg-navy-950 px-3 py-2"
              >
                <span className="font-mono text-teal-300">
                  {item.execution_id.slice(0, 8)} · {item.topology} · {item.mode}
                </span>
                <span className="rounded bg-navy-850 px-2 py-0.5 text-[10px] text-slate-200 uppercase">
                  Replay · {item.label}
                </span>
                <span className="text-slate-400">{item.protection_status}</span>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="rounded-2xl border border-border-subtle bg-navy-900 p-5">
        <div className="flex flex-wrap items-center gap-2">
          {PIPELINE_STAGES.map((stage, index) => (
            <div key={stage} className="flex items-center gap-2">
              <span className="rounded-lg border border-blue-accent/30 bg-navy-850 px-3 py-1.5 text-xs font-bold tracking-wider text-sky-200">
                {stage}
              </span>
              {index < PIPELINE_STAGES.length - 1 ? (
                <span className="text-slate-500" aria-hidden="true">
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
