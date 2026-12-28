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
        [
          "Local-Only Privacy Mode",
          settings.local_only_mode ? "Enabled (No External Calls)" : "Disabled",
        ],
        ["Global Kill Switch", settings.kill_switch_active ? "ACTIVE" : "Off"],
        [
          "Producer Provider / Model",
          `${settings.llm_default_provider} · ${settings.llm_default_model}`,
        ],
        [
          "Tier 2 Verifier Provider / Model",
          `${settings.llm_verifier_provider} · ${settings.llm_verifier_model}`,
        ],
        [
          "Verifier Independence",
          settings.allow_same_provider_verifier
            ? "Single-Key (Same Provider, Different Model — weaker independence)"
            : "Cross-Provider Independent",
        ],
        [
          "Tier 1 ML Status",
          settings.enable_tier1_ml
            ? settings.tier1_ml_loaded
              ? "Enabled & Loaded (MiniLM + DeBERTa CPU)"
              : "Enabled (warming up or unavailable — rules-only fallback active)"
            : "Disabled (rules-only mode; ML unavailable)",
        ],
        ["LLM Key Configured", settings.llm_key_configured ? "Yes (hidden)" : "No"],
        ["Database Configured", settings.database_configured ? "Yes (hidden)" : "No"],
        ["Auth Configured", settings.auth_configured ? "Yes (hidden)" : "No"],
        ["Max Hops / Max Retries", `${settings.default_max_hops} / ${settings.default_max_retries}`],
        [
          "Token Budget / Time Limit",
          `${settings.default_max_token_budget} tok / ${settings.default_max_time_seconds} s`,
        ],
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
      <section className="ag-glass flex flex-wrap items-center justify-between gap-4 rounded-xl p-5">
        <div>
          <h2 className="font-heading text-lg font-semibold text-ivory">
            Runtime Settings &amp; Safety Guardrails
          </h2>
          <p className="mt-0.5 text-xs text-text-muted">
            Secrets, API keys, JWT secrets, and database URLs are strictly backend-only and are
            never transmitted to the browser.
          </p>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-success/45 bg-success/10 px-3 py-1 font-heading text-[10px] font-semibold tracking-[0.1em] text-success uppercase">
          <Lock className="h-3.5 w-3.5" aria-hidden="true" />
          Secrets Exposed: False
        </span>
      </section>

      {health.data ? (
        <section
          aria-label="Deployment Runtime Health"
          className="rounded-xl border border-border-strong bg-obsidian p-4 text-xs text-ivory"
        >
          <div className="font-heading text-xs font-semibold tracking-[0.06em] text-gold-soft uppercase">
            Live Host Status (/health)
          </div>
          <div className="mt-2 grid gap-2 sm:grid-cols-3">
            <div>
              <span className="text-text-muted">LLM Configured:</span>{" "}
              <strong className={health.data.llm_key_configured ? "text-success" : "text-warning"}>
                {health.data.llm_key_configured ? "Yes" : "No (MOCK only)"}
              </strong>
              {health.data.llm_model ? (
                <div className="font-mono text-[10px] text-text-muted">
                  {health.data.llm_model}
                  {health.data.llm_fallback_configured
                    ? ` → fallback: ${health.data.llm_verifier_model}`
                    : ""}
                </div>
              ) : null}
            </div>
            <div>
              <span className="text-text-muted">ML Models (MiniLM + DeBERTa):</span>{" "}
              <strong className={health.data.ml_loaded ? "text-success" : "text-warning"}>
                {health.data.ml_loaded
                  ? "Loaded on host"
                  : health.data.ml_enabled === false
                    ? "Disabled on this host (rules-only)"
                    : "Not loaded / unavailable"}
              </strong>
              {health.data.ml_load_error ? (
                <div className="font-mono text-[10px] text-error">{health.data.ml_load_error}</div>
              ) : null}
            </div>
            <div>
              <span className="text-text-muted">Mode:</span>{" "}
              <strong className="font-mono text-ivory">{health.data.mode}</strong>
            </div>
          </div>
        </section>
      ) : null}

      {settings?.allow_same_provider_verifier ||
      settings?.enable_tier1_ml === false ||
      (settings && !settings.tier1_ml_loaded) ? (
        <section
          aria-label="Honest System Disclosures"
          className="rounded-xl border border-warning/45 bg-warning/10 p-4 text-xs text-ivory"
        >
          <div className="font-heading text-xs font-semibold tracking-[0.06em] text-warning uppercase">
            Active Disclosures
          </div>
          <ul className="mt-1.5 list-disc space-y-1 pl-5 text-text-secondary">
            {settings.allow_same_provider_verifier ? (
              <li>
                Producer and Tier 2 verifier share the same provider ({settings.llm_default_provider}
                ) using different models — weaker independence than cross-provider verification.
              </li>
            ) : null}
            {settings.enable_tier1_ml === false || !settings.tier1_ml_loaded ? (
              <li>
                Local Tier 1 ML models (MiniLM + DeBERTa) are currently unavailable or disabled;
                Tier 1 is running deterministic unit/metric/period/date/entity rules only and flags{" "}
                <code>ml_backend_unavailable</code> honestly.
              </li>
            ) : null}
          </ul>
        </section>
      ) : null}

      {entries.length === 0 ? (
        <EmptyState
          title="Settings unavailable"
          description="Confirm the backend API is running and reachable."
        />
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {entries.map(([k, v]) => (
            <div key={k} className="ag-panel rounded-xl p-4">
              <div className="flex items-center gap-1.5 ag-metric-label">
                <ShieldCheck className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
                {k}
              </div>
              <div className="mt-2 font-mono text-sm font-semibold text-ivory">{v}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
