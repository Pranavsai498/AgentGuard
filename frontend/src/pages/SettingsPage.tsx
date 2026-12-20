import { Lock, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { ApiClientError, fetchSafeSettings } from "../api/client";
import { EmptyState, ErrorState, LoadingState } from "../components/StatePanel";
import { useAuth } from "../contexts/AuthContext";
import type { HealthState } from "../hooks/useHealth";
import type { SafeSettingsResponse } from "../types/api";

interface SettingsPageProps {
  health: HealthState;
}

export function SettingsPage({ health }: SettingsPageProps) {
  const auth = useAuth();
  const [settings, setSettings] = useState<SafeSettingsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!auth.accessToken || !auth.selectedOrg) return;
    setLoading(true);
    setError(null);
    fetchSafeSettings(auth.accessToken, auth.selectedOrg.org_id)
      .then((res) => setSettings(res))
      .catch((err: unknown) =>
        setError(err instanceof ApiClientError ? err.message : "Unable to load settings."),
      )
      .finally(() => setLoading(false));
  }, [auth.accessToken, auth.selectedOrg]);

  if (loading) return <LoadingState label="Loading non-secret runtime settings..." />;
  if (error) return <ErrorState title="Settings error" message={error} />;

  const entries: Array<[string, string]> = settings
    ? [
        ["Execution Mode", settings.mode],
        ["Environment", settings.environment],
        ["Local-Only Privacy Mode", settings.local_only_mode ? "Enabled (No External Calls)" : "Disabled"],
        ["Global Kill Switch", settings.kill_switch_active ? "ACTIVE" : "Off"],
        ["Producer Provider / Model", `${settings.llm_default_provider} · ${settings.llm_default_model}`],
        ["Tier 2 Verifier Provider / Model", `${settings.llm_verifier_provider} · ${settings.llm_verifier_model}`],
        [
          "Verifier Independence",
          settings.allow_same_provider_verifier
            ? "Single-Key (Same Provider, Different Model)"
            : "Cross-Provider Independent",
        ],
        ["LLM Key Configured", settings.llm_key_configured ? "Yes (hidden)" : "No"],
        ["Database Configured", settings.database_configured ? "Yes (hidden)" : "No"],
        ["Auth Configured", settings.auth_configured ? "Yes (hidden)" : "No"],
        ["Max Hops / Max Retries", `${settings.default_max_hops} / ${settings.default_max_retries}`],
        ["Token Budget / Time Limit", `${settings.default_max_token_budget} tok / ${settings.default_max_time_seconds} s`],
        ["Default Rate Limit", settings.rate_limit_default],
      ]
    : health.data
      ? [
          ["Execution Mode", health.data.mode],
          ["Environment", health.data.environment],
          ["Local-Only Privacy Mode", health.data.local_only_mode ? "Enabled" : "Disabled"],
          ["Global Kill Switch", health.data.kill_switch_active ? "ACTIVE" : "Off"],
          ["LLM Key Configured", health.data.llm_key_configured ? "Yes (hidden)" : "No"],
          ["Database Configured", health.data.database_configured ? "Yes (hidden)" : "No"],
          ["Auth Configured", health.data.auth_configured ? "Yes (hidden)" : "No"],
        ]
      : [];

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-border-subtle bg-navy-900 p-5">
        <div>
          <h2 className="text-lg font-bold text-white">Runtime Settings & Safety Guardrails</h2>
          <p className="text-xs text-slate-400">
            Secrets, API keys, JWT secrets, and database URLs are strictly backend-only and are
            never transmitted to the browser.
          </p>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-status-healed/50 bg-status-healed/15 px-3 py-1 text-xs font-semibold text-emerald-300">
          <Lock className="h-3.5 w-3.5" aria-hidden="true" />
          Secrets Exposed: False
        </span>
      </section>

      {entries.length === 0 ? (
        <EmptyState
          title="Settings unavailable"
          description="Confirm the backend API is running on localhost:8000."
        />
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {entries.map(([k, v]) => (
            <div key={k} className="rounded-xl border border-border-subtle bg-navy-900 p-4">
              <div className="flex items-center gap-1.5 text-[11px] font-medium text-slate-400 uppercase">
                <ShieldCheck className="h-3.5 w-3.5 text-teal-accent" aria-hidden="true" />
                {k}
              </div>
              <div className="mt-1.5 font-mono text-sm font-semibold text-white">{v}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
