import { Building2, Mail, ShieldCheck, Sparkles, User } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { ApiClientError, fetchCustomerTelemetry, fetchCustomerUsage } from "../api/client";
import { EmptyState, ErrorState, LoadingState } from "../components/StatePanel";
import { useAuth } from "../contexts/AuthContext";
import { getCached, setCached } from "../lib/swrCache";
import type { CustomerQuotaResponse, CustomerTelemetryResponse } from "../types/api";

export function ProfilePage() {
  const auth = useAuth();
  const orgId = auth.selectedOrg?.org_id ?? null;
  const quotaKey = orgId ? `${orgId}:profile-quota` : null;
  const telemetryKey = orgId ? `${orgId}:profile-telemetry` : null;
  const [quota, setQuota] = useState<CustomerQuotaResponse | null>(() =>
    quotaKey ? getCached<CustomerQuotaResponse>(quotaKey, 60_000) : null,
  );
  const [telemetry, setTelemetry] = useState<CustomerTelemetryResponse | null>(() =>
    telemetryKey ? getCached<CustomerTelemetryResponse>(telemetryKey, 60_000) : null,
  );
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!auth.accessToken || !orgId || !quotaKey || !telemetryKey) return;
    const cachedQ = getCached<CustomerQuotaResponse>(quotaKey, 60_000);
    const cachedT = getCached<CustomerTelemetryResponse>(telemetryKey, 60_000);
    if (cachedQ) setQuota(cachedQ);
    if (cachedT) setTelemetry(cachedT);
    if (!cachedQ && !cachedT) setLoading(true);
    setError(null);
    try {
      const [q, t] = await Promise.all([
        fetchCustomerUsage(auth.accessToken, orgId),
        fetchCustomerTelemetry(auth.accessToken, orgId),
      ]);
      setQuota(q);
      setTelemetry(t);
      setCached(quotaKey, q);
      setCached(telemetryKey, t);
    } catch (err: unknown) {
      setError(err instanceof ApiClientError ? err.message : "Could not load profile details.");
    } finally {
      setLoading(false);
    }
  }, [auth.accessToken, orgId, quotaKey, telemetryKey]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!auth.accessToken || !auth.selectedOrg) {
    return (
      <EmptyState
        title="Sign in to view your profile"
        description="Your customer account details, total tokens used, and real run metrics appear here."
        phaseNote="Customer Mode"
      />
    );
  }

  if (loading && !quota && !telemetry) {
    return <LoadingState label="Loading profile..." />;
  }

  const displayName =
    auth.profile?.display_name?.trim() ||
    auth.profile?.email?.split("@")[0] ||
    "Customer Account";

  return (
    <div className="space-y-6">
      {error ? (
        <ErrorState title="Profile lookup failed" message={error} onRetry={load} />
      ) : null}

      {/* Customer Information + Total Tokens Used */}
      <div className="grid gap-4 lg:grid-cols-3">
        <section className="ag-glass rounded-2xl p-5 lg:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-teal-accent/35 bg-teal-accent/15 text-teal-200">
                <User className="h-5 w-5" aria-hidden="true" />
              </div>
              <div>
                <h2 className="text-sm font-semibold text-white">{displayName}</h2>
                <p className="text-xs text-slate-400">Customer &amp; Workspace Information</p>
              </div>
            </div>
            <span className="inline-flex items-center gap-1 rounded-full border border-teal-accent/35 bg-teal-accent/10 px-2.5 py-0.5 text-[11px] font-semibold text-teal-200 capitalize">
              <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
              {auth.selectedOrg.role}
            </span>
          </div>

          <dl className="mt-4 grid gap-3 text-xs sm:grid-cols-2">
            <div className="rounded-xl border border-border-subtle bg-navy-950 p-3">
              <dt className="flex items-center gap-1.5 text-slate-400">
                <Mail className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" />
                Email
              </dt>
              <dd className="mt-1 truncate font-medium text-white">
                {auth.profile?.email ?? "Unavailable"}
              </dd>
            </div>
            <div className="rounded-xl border border-border-subtle bg-navy-950 p-3">
              <dt className="flex items-center gap-1.5 text-slate-400">
                <Building2 className="h-3.5 w-3.5 text-teal-300" aria-hidden="true" />
                Workspace
              </dt>
              <dd className="mt-1 truncate font-medium text-white">
                {auth.selectedOrg.org_name}
              </dd>
            </div>
            <div className="rounded-xl border border-border-subtle bg-navy-950 p-3">
              <dt className="text-slate-400">User ID</dt>
              <dd
                className="mt-1 truncate font-mono text-[11px] text-slate-200"
                title={auth.profile?.user_id}
              >
                {auth.profile?.user_id ?? "—"}
              </dd>
            </div>
            <div className="rounded-xl border border-border-subtle bg-navy-950 p-3">
              <dt className="text-slate-400">Workspace Slug / ID</dt>
              <dd
                className="mt-1 truncate font-mono text-[11px] text-slate-200"
                title={auth.selectedOrg.org_id}
              >
                {auth.selectedOrg.org_slug} · {auth.selectedOrg.org_id.slice(0, 8)}
              </dd>
            </div>
          </dl>
        </section>

        <section className="ag-glass flex flex-col justify-between rounded-2xl border-purple-500/30 p-5">
          <div>
            <div className="flex items-center gap-2 text-xs font-medium text-slate-300">
              <Sparkles className="h-4 w-4 text-purple-300" aria-hidden="true" />
              Total Tokens Used
            </div>
            <div className="mt-3 text-3xl font-bold text-white">
              {quota ? quota.tokens_used_total.toLocaleString() : "—"}
            </div>
          </div>
          <p className="mt-4 text-xs text-slate-400">
            Cumulative tokens recorded across your workspace&apos;s stored runs.
          </p>
        </section>
      </div>

      {/* Real Customer Run Metrics (Lab Runs Excluded) */}
      {telemetry ? (
        <section className="ag-glass rounded-2xl p-5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-white">
              Real Customer Run Metrics (Lab Runs Excluded)
            </h2>
            <span className="rounded-full border border-border-subtle bg-navy-950 px-2.5 py-0.5 text-[10px] font-medium text-slate-300 uppercase">
              {telemetry.customer.total_runs} runs
            </span>
          </div>
          <dl className="mt-4 grid grid-cols-2 gap-x-8 gap-y-3 text-slate-300 sm:grid-cols-4">
            <div>
              <dt className="text-slate-400">Incidents</dt>
              <dd className="mt-0.5 font-semibold text-white">{telemetry.customer.incidents}</dd>
            </div>
            <div>
              <dt className="text-slate-400">Fix Success Rate</dt>
              <dd className="mt-0.5 font-semibold text-emerald-300">
                {telemetry.customer.fix_success_rate === null
                  ? "N/A (0 incidents)"
                  : `${(telemetry.customer.fix_success_rate * 100).toFixed(1)}%`}
              </dd>
            </div>
            <div>
              <dt className="text-slate-400">Avg Fix Attempts</dt>
              <dd className="mt-0.5 font-semibold text-white">
                {telemetry.customer.avg_fix_attempts}
              </dd>
            </div>
            <div>
              <dt className="text-slate-400">Avg Time to Fix</dt>
              <dd className="mt-0.5 font-semibold text-white">
                {telemetry.customer.avg_time_to_fix_ms.toFixed(1)} ms
              </dd>
            </div>
            <div>
              <dt className="text-slate-400">Fix Cost (tokens)</dt>
              <dd className="mt-0.5 font-semibold text-white">
                {telemetry.customer.fix_cost_tokens.toLocaleString()}
              </dd>
            </div>
            <div>
              <dt className="text-slate-400">Provisional Rate</dt>
              <dd className="mt-0.5 font-semibold text-orange-300">
                {(telemetry.customer.provisional_rate * 100).toFixed(1)}%
              </dd>
            </div>
            <div>
              <dt className="text-slate-400">False Positive Rate</dt>
              <dd className="mt-0.5 font-semibold text-white">
                {(telemetry.customer.false_positive_rate * 100).toFixed(1)}%
              </dd>
            </div>
            <div>
              <dt className="text-slate-400">Defense Overhead</dt>
              <dd className="mt-0.5 font-semibold text-white">
                {(telemetry.customer.defense_overhead_ratio * 100).toFixed(1)}%
              </dd>
            </div>
          </dl>
        </section>
      ) : null}
    </div>
  );
}
