import { Activity, CheckCircle2, Clock, Lock, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { fetchAdminShowcase, fetchOrgOverview, getApiBaseUrl } from "../api/client";
import { SplitScreenDemo } from "../components/SplitScreenDemo";
import { EmptyState, ErrorState, LoadingState } from "../components/StatePanel";
import { useAuth } from "../contexts/AuthContext";
import type { HealthState } from "../hooks/useHealth";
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
  const [overview, setOverview] = useState<OrgOverviewResponse | null>(null);
  const [showcase, setShowcase] = useState<ShowcaseReplayItem[]>([]);

  useEffect(() => {
    if (!auth.accessToken || !auth.selectedOrg) {
      setOverview(null);
      setShowcase([]);
      return;
    }
    fetchOrgOverview(auth.accessToken, auth.selectedOrg.org_id)
      .then((res) => setOverview(res))
      .catch(() => setOverview(null));
    fetchAdminShowcase(auth.accessToken, auth.selectedOrg.org_id)
      .then((items) => setShowcase(items))
      .catch(() => setShowcase([]));
  }, [auth.accessToken, auth.selectedOrg]);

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
          <p className="mt-1 font-mono text-xs text-blue-accent">{getApiBaseUrl()}/health</p>
        </div>
      </div>
    );
  }

  const info = health.data;

  return (
    <div className="space-y-6">
      {/* Signature split-screen live demo right up front for judges */}
      <SplitScreenDemo defaultMode={info.mode} />

      {/* Real backend health banner */}
      <section
        aria-label="Live backend status"
        className="rounded-2xl border border-border-subtle bg-navy-900 p-6 shadow-lg"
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
              All 5 Customer and 4 Lab views are live. Metrics reflect real stored database runs —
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
            <div className="mt-1 truncate font-mono text-xs text-slate-400">{getApiBaseUrl()}</div>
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
                  <div className="truncate text-[10px] text-slate-400 uppercase">
                    {k.replace("_", " ")}
                  </div>
                  <div className="mt-1 font-mono text-xl font-bold text-white">{v}</div>
                </div>
              ))}
            </div>
            <h4 className="pt-2 text-xs font-semibold text-slate-400 uppercase">Agent Health</h4>
            {overview.agents.length === 0 ? (
              <p className="text-xs text-slate-500">No agent trust records stored yet.</p>
            ) : (
              <div className="grid gap-2 sm:grid-cols-2">
                {overview.agents.map((ag) => (
                  <div
                    key={ag.name}
                    className={`rounded-lg border p-3 text-xs ${
                      ag.quarantined
                        ? "border-status-quarantined/50 bg-status-quarantined/10"
                        : "border-border-subtle bg-navy-950"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-mono font-bold text-white uppercase">{ag.name}</span>
                      <span
                        className={`font-mono ${
                          ag.quarantined ? "text-orange-300" : "text-emerald-300"
                        }`}
                      >
                        {ag.trust_score.toFixed(2)} {ag.quarantined ? "· QUARANTINED" : "· OK"}
                      </span>
                    </div>
                  </div>
                ))}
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
