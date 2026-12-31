import { Building2, Mail, ShieldCheck, Sparkles, User } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiClientError, fetchCustomerTelemetry, fetchCustomerUsage } from "../api/client";
import { LanguageSelector } from "../components/LanguageSelector";
import { EmptyState, ErrorState, LoadingState } from "../components/StatePanel";
import { useAuth } from "../contexts/AuthContext";
import { getCached, setCached } from "../lib/swrCache";
import type { CustomerQuotaResponse, CustomerTelemetryResponse } from "../types/api";

export function ProfilePage() {
  const { t } = useTranslation();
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
  const [langSync, setLangSync] = useState<"idle" | "saving" | "synced" | "error">("idle");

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

      <div className="grid gap-4 lg:grid-cols-3">
        <section className="ag-glass rounded-xl p-6 lg:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-3.5">
              <div className="flex h-11 w-11 items-center justify-center rounded-lg border border-border-strong bg-surface-primary text-gold">
                <User className="h-5 w-5" strokeWidth={1.75} aria-hidden="true" />
              </div>
              <div>
                <h2 className="font-display text-xl font-normal text-ivory">{displayName}</h2>
                <p className="text-xs text-text-muted">{t("profile.accountSubtitle")}</p>
              </div>
            </div>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-border-strong bg-surface-primary px-3 py-0.5 font-heading text-[10px] font-semibold tracking-[0.1em] text-gold-soft uppercase">
              <ShieldCheck className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
              {t(`roles.${auth.selectedOrg.role}`, { defaultValue: auth.selectedOrg.role })}
            </span>
          </div>

          <dl className="mt-5 grid gap-3 text-xs sm:grid-cols-2">
            <div className="ag-panel rounded-lg p-3.5">
              <dt className="flex items-center gap-1.5 ag-metric-label">
                <Mail className="h-3.5 w-3.5 text-info" aria-hidden="true" />
                {t("profile.email")}
              </dt>
              <dd className="mt-1.5 truncate font-medium text-ivory">
                {auth.profile?.email ?? "Unavailable"}
              </dd>
            </div>
            <div className="ag-panel rounded-lg p-3.5">
              <dt className="flex items-center gap-1.5 ag-metric-label">
                <Building2 className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
                {t("profile.workspace")}
              </dt>
              <dd className="mt-1.5 truncate font-medium text-ivory">
                {auth.selectedOrg.org_name}
              </dd>
            </div>
            <div className="ag-panel rounded-lg p-3.5">
              <dt className="ag-metric-label">{t("profile.userId")}</dt>
              <dd
                className="mt-1.5 truncate font-mono text-[11px] text-text-secondary"
                title={auth.profile?.user_id}
              >
                {auth.profile?.user_id ?? "—"}
              </dd>
            </div>
            <div className="ag-panel flex flex-col justify-between gap-2 rounded-lg p-3.5">
              <dt className="ag-metric-label">{t("profile.languageTitle")}</dt>
              <dd className="flex flex-wrap items-center justify-between gap-2">
                <LanguageSelector compact onSyncStateChange={setLangSync} />
                {langSync === "synced" ? (
                  <span className="text-[11px] text-success">{t("profile.languageSaved")}</span>
                ) : langSync === "error" ? (
                  <span className="text-[11px] text-warning">{t("header.languageSaveError")}</span>
                ) : null}
              </dd>
            </div>
            <div className="ag-panel rounded-lg p-3.5">
              <dt className="ag-metric-label">Workspace Slug / ID</dt>
              <dd
                className="mt-1.5 truncate font-mono text-[11px] text-text-secondary"
                title={auth.selectedOrg.org_id}
              >
                {auth.selectedOrg.org_slug} · {auth.selectedOrg.org_id.slice(0, 8)}
              </dd>
            </div>
          </dl>
        </section>

        <section className="ag-glass flex flex-col justify-between rounded-xl border-border-strong p-6">
          <div>
            <div className="flex items-center gap-2 ag-metric-label">
              <Sparkles className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
              Total Tokens Used
            </div>
            <div className="mt-3.5 font-heading text-4xl font-semibold tabular-nums text-gold-soft">
              {quota ? quota.tokens_used_total.toLocaleString() : "—"}
            </div>
          </div>
          <p className="mt-5 border-t border-border-subtle pt-3 text-xs leading-relaxed text-text-muted">
            Cumulative tokens recorded across your workspace&apos;s stored runs.
          </p>
        </section>
      </div>

      {telemetry ? (
        <section className="ag-glass rounded-xl p-6 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-heading text-sm font-semibold text-ivory">
              Real Customer Run Metrics (Lab Runs Excluded)
            </h2>
            <span className="rounded-full border border-border-subtle bg-obsidian px-2.5 py-0.5 font-mono text-[10px] font-medium text-gold-soft uppercase">
              {telemetry.customer.total_runs} runs
            </span>
          </div>
          <dl className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="ag-panel rounded-lg p-3.5">
              <dt className="ag-metric-label">Incidents</dt>
              <dd className="mt-1.5 font-heading text-xl font-semibold tabular-nums text-ivory">
                {telemetry.customer.incidents}
              </dd>
            </div>
            <div className="ag-panel rounded-lg p-3.5">
              <dt className="ag-metric-label">Fix Success Rate</dt>
              <dd className="mt-1.5 font-heading text-xl font-semibold tabular-nums text-success">
                {telemetry.customer.fix_success_rate === null
                  ? "N/A (0)"
                  : `${(telemetry.customer.fix_success_rate * 100).toFixed(1)}%`}
              </dd>
            </div>
            <div className="ag-panel rounded-lg p-3.5">
              <dt className="ag-metric-label">Avg Fix Attempts</dt>
              <dd className="mt-1.5 font-heading text-xl font-semibold tabular-nums text-ivory">
                {telemetry.customer.avg_fix_attempts}
              </dd>
            </div>
            <div className="ag-panel rounded-lg p-3.5">
              <dt className="ag-metric-label">Avg Time to Fix</dt>
              <dd className="mt-1.5 font-heading text-xl font-semibold tabular-nums text-ivory">
                {telemetry.customer.avg_time_to_fix_ms.toFixed(1)} ms
              </dd>
            </div>
            <div className="ag-panel rounded-lg p-3.5">
              <dt className="ag-metric-label">Fix Cost (tokens)</dt>
              <dd className="mt-1.5 font-heading text-xl font-semibold tabular-nums text-gold-soft">
                {telemetry.customer.fix_cost_tokens.toLocaleString()}
              </dd>
            </div>
            <div className="ag-panel rounded-lg p-3.5">
              <dt className="ag-metric-label">Provisional Rate</dt>
              <dd className="mt-1.5 font-heading text-xl font-semibold tabular-nums text-warning">
                {(telemetry.customer.provisional_rate * 100).toFixed(1)}%
              </dd>
            </div>
            <div className="ag-panel rounded-lg p-3.5">
              <dt className="ag-metric-label">False Positive Rate</dt>
              <dd className="mt-1.5 font-heading text-xl font-semibold tabular-nums text-ivory">
                {(telemetry.customer.false_positive_rate * 100).toFixed(1)}%
              </dd>
            </div>
            <div className="ag-panel rounded-lg p-3.5">
              <dt className="ag-metric-label">Defense Overhead</dt>
              <dd className="mt-1.5 font-heading text-xl font-semibold tabular-nums text-ivory">
                {(telemetry.customer.defense_overhead_ratio * 100).toFixed(1)}%
              </dd>
            </div>
          </dl>
        </section>
      ) : null}
    </div>
  );
}
