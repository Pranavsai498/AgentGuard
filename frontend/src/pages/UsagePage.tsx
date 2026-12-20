import { useCallback, useEffect, useState } from "react";
import {
  ApiClientError,
  fetchCustomerTelemetry,
  fetchCustomerUsage,
} from "../api/client";
import { EmptyState, ErrorState, LoadingState } from "../components/StatePanel";
import { useAuth } from "../contexts/AuthContext";
import type { CustomerQuotaResponse, CustomerTelemetryResponse } from "../types/api";

export function UsagePage() {
  const auth = useAuth();
  const [quota, setQuota] = useState<CustomerQuotaResponse | null>(null);
  const [telemetry, setTelemetry] = useState<CustomerTelemetryResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!auth.accessToken || !auth.selectedOrg) return;
    setLoading(true);
    setError(null);
    try {
      const [q, t] = await Promise.all([
        fetchCustomerUsage(auth.accessToken, auth.selectedOrg.org_id),
        fetchCustomerTelemetry(auth.accessToken, auth.selectedOrg.org_id),
      ]);
      setQuota(q);
      setTelemetry(t);
    } catch (err: unknown) {
      setError(err instanceof ApiClientError ? err.message : "Could not load quota usage.");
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
        title="Sign in to view usage"
        description="Daily run limits, token caps, and upload quotas are tracked per workspace."
        phaseNote="Customer Mode"
      />
    );
  }

  if (loading && !quota) return <LoadingState label="Loading workspace quota..." />;
  if (error) return <ErrorState title="Usage lookup failed" message={error} onRetry={load} />;
  if (!quota) return null;

  const runsUnlimited = Boolean(quota.runs_unlimited || quota.runs_per_day >= 1_000_000);
  const runPct = runsUnlimited
    ? 100
    : Math.min(100, Math.round((quota.runs_used_today / quota.runs_per_day) * 100));
  const urlPct = Math.min(
    100,
    Math.round((quota.url_fetches_used_today / quota.max_url_fetches_per_day) * 100),
  );

  return (
    <div className="space-y-6">
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        <div className="rounded-xl border border-border-subtle bg-navy-900 p-5">
          <div className="text-xs text-slate-400">Daily Runs ({quota.usage_date} UTC)</div>
          <div className="mt-1 text-2xl font-bold text-white">
            {runsUnlimited
              ? `${quota.runs_used_today} / Unlimited`
              : `${quota.runs_used_today} / ${quota.runs_per_day}`}
          </div>
          <div className="mt-3 h-2 overflow-hidden rounded-full bg-navy-950">
            <div
              className={`h-full ${runsUnlimited ? "bg-emerald-400/50" : "bg-teal-accent"}`}
              style={{ width: `${runPct}%` }}
            />
          </div>
          <div className="mt-2 text-xs text-teal-300">
            {runsUnlimited ? "No daily run limit" : `${quota.runs_remaining_today} remaining today`}
          </div>
        </div>

        <div className="rounded-xl border border-border-subtle bg-navy-900 p-5">
          <div className="text-xs text-slate-400">Daily Safe URL Fetches</div>
          <div className="mt-1 text-2xl font-bold text-white">
            {quota.url_fetches_used_today} / {quota.max_url_fetches_per_day}
          </div>
          <div className="mt-3 h-2 overflow-hidden rounded-full bg-navy-950">
            <div className="h-full bg-blue-accent" style={{ width: `${urlPct}%` }} />
          </div>
          <div className="mt-2 text-xs text-slate-400">SSRF protection active on all fetches</div>
        </div>

        <div className="rounded-xl border border-border-subtle bg-navy-900 p-5">
          <div className="text-xs text-slate-400">Tokens Used (Cumulative)</div>
          <div className="mt-1 text-2xl font-bold text-white">
            {quota.tokens_used_total.toLocaleString()}
          </div>
          <div className="mt-3 text-xs text-slate-400">
            Per-run token cap: <strong className="text-white">{quota.tokens_per_run.toLocaleString()}</strong>
          </div>
          <div className="mt-1 text-xs text-slate-400">
            Max file upload:{" "}
            <strong className="text-white">{(quota.max_file_bytes / 1048576).toFixed(1)} MB</strong>
            {" · "}Rate limit: <strong className="text-white">{quota.rate_limit_per_minute}/min</strong>
          </div>
        </div>
      </div>

      {telemetry ? (
        <div className="rounded-xl border border-border-subtle bg-navy-900 p-5 text-xs">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">
              Real Customer Run Metrics (Lab Runs Excluded)
            </h2>
            <span className="rounded-full border border-border-subtle bg-navy-950 px-2 py-0.5 text-[10px] text-slate-300 uppercase">
              {telemetry.customer.total_runs} runs
            </span>
          </div>
          <dl className="mt-3 grid grid-cols-2 gap-x-8 gap-y-2 text-slate-300 sm:grid-cols-4">
            <div>
              <dt className="text-slate-400">Incidents</dt>
              <dd className="font-semibold text-white">{telemetry.customer.incidents}</dd>
            </div>
            <div>
              <dt className="text-slate-400">Fix Success Rate</dt>
              <dd className="font-semibold text-emerald-300">
                {telemetry.customer.fix_success_rate === null
                  ? "N/A (0 incidents)"
                  : `${(telemetry.customer.fix_success_rate * 100).toFixed(1)}%`}
              </dd>
            </div>
            <div>
              <dt className="text-slate-400">Avg Fix Attempts</dt>
              <dd className="text-white">{telemetry.customer.avg_fix_attempts}</dd>
            </div>
            <div>
              <dt className="text-slate-400">Avg Time to Fix</dt>
              <dd className="text-white">{telemetry.customer.avg_time_to_fix_ms.toFixed(1)} ms</dd>
            </div>
            <div>
              <dt className="text-slate-400">Fix Cost (tokens)</dt>
              <dd className="text-white">{telemetry.customer.fix_cost_tokens}</dd>
            </div>
            <div>
              <dt className="text-slate-400">Provisional Rate</dt>
              <dd className="text-orange-300">
                {(telemetry.customer.provisional_rate * 100).toFixed(1)}%
              </dd>
            </div>
            <div>
              <dt className="text-slate-400">False Positive Rate</dt>
              <dd className="text-white">
                {(telemetry.customer.false_positive_rate * 100).toFixed(1)}%
              </dd>
            </div>
            <div>
              <dt className="text-slate-400">Defense Overhead</dt>
              <dd className="text-white">
                {(telemetry.customer.defense_overhead_ratio * 100).toFixed(1)}%
              </dd>
            </div>
          </dl>
        </div>
      ) : null}
    </div>
  );
}
