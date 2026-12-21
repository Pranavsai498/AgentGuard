import {
  CheckCircle2,
  FileUp,
  Globe,
  Plus,
  ShieldCheck,
  Sparkles,
  Trash2,
  TriangleAlert,
} from "lucide-react";
import { useCallback, useEffect, useState, type ChangeEvent, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import {
  ApiClientError,
  createCustomerRun,
  fetchCustomerUrl,
  fetchCustomerUsage,
  uploadCustomerFile,
} from "../api/client";
import { EmptyState, ErrorState, LoadingState } from "../components/StatePanel";
import { useAuth } from "../contexts/AuthContext";
import type {
  CustomerQuotaResponse,
  CustomerRunDetailResponse,
  UploadedFileResponse,
  UrlFetchResponse,
} from "../types/api";

interface MyWorkspacePageProps {
  onOpenAuth: () => void;
}

const EXAMPLE_TASKS = [
  {
    title: "Summarize a policy document",
    task: "Summarize the key compliance obligations, deadlines, and dollar thresholds stated in the attached policy notes.",
    sourceLabel: "Policy notes",
    sourceText:
      "Vendors must complete annual SOC 2 Type II audits by December 15. Security incidents affecting customer data must be reported within 24 hours. Contracts above $50,000 require legal review.",
  },
  {
    title: "Check metrics against a report",
    task: "Extract exact revenue, growth percentage, and customer count from the provided earnings note and flag anything not stated.",
    sourceLabel: "Earnings note",
    sourceText:
      "Quarterly revenue reached $12.4 million, up 18% year-over-year. Active enterprise customers increased to 142. Net retention rate was 114%.",
  },
  {
    title: "Compare two vendor quotes",
    task: "Compare Quote A and Quote B pricing and SLA uptime guarantees in a short table-style summary.",
    sourceLabel: "Vendor quotes",
    sourceText:
      "Quote A costs $4,200 per month with 99.9% uptime SLA and email support. Quote B costs $5,800 per month with 99.95% uptime SLA and 24/7 phone support.",
  },
];

export function MyWorkspacePage({ onOpenAuth }: MyWorkspacePageProps) {
  const auth = useAuth();
  const navigate = useNavigate();

  const [taskText, setTaskText] = useState("");
  const [protectionLevel, setProtectionLevel] = useState<"standard" | "strict">("standard");
  const [pastedLabel, setPastedLabel] = useState("My notes");
  const [pastedText, setPastedText] = useState("");
  const [pastedSources, setPastedSources] = useState<Array<{ label: string; text: string }>>([]);
  const [urlInput, setUrlInput] = useState("");
  const [fetchedSources, setFetchedSources] = useState<UrlFetchResponse[]>([]);
  const [uploadedFiles, setUploadedFiles] = useState<UploadedFileResponse[]>([]);

  const [quota, setQuota] = useState<CustomerQuotaResponse | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [fetchingUrl, setFetchingUrl] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [latestRun, setLatestRun] = useState<CustomerRunDetailResponse | null>(null);

  const loadQuota = useCallback(async () => {
    if (!auth.accessToken || !auth.selectedOrg) return;
    try {
      const q = await fetchCustomerUsage(auth.accessToken, auth.selectedOrg.org_id);
      setQuota(q);
    } catch {
      // Usage page surfaces quota errors cleanly.
    }
  }, [auth.accessToken, auth.selectedOrg]);

  useEffect(() => {
    void loadQuota();
  }, [loadQuota]);

  if (!auth.configured) {
    return (
      <EmptyState
        title="Sign in service not configured"
        description="Configure Supabase Auth in .env and frontend/.env to create a personal customer workspace."
        phaseNote="Customer Mode · Ready"
      />
    );
  }

  if (auth.loading) {
    return <LoadingState label="Checking your workspace session..." />;
  }

  if (!auth.accessToken) {
    return (
      <div className="space-y-4">
        <EmptyState
          title="Welcome to AgentGuard Customer Mode"
          description="Sign in or sign up to run tasks against your own documents with zero forced faults, real verification, and active fixing."
          phaseNote="Protected Workspace"
        />
        <div className="flex justify-center">
          <button
            type="button"
            onClick={onOpenAuth}
            className="rounded-lg bg-teal-accent px-5 py-2.5 text-sm font-semibold text-navy-950 transition hover:bg-teal-300"
          >
            Sign In / Create Account
          </button>
        </div>
      </div>
    );
  }

  if (!auth.selectedOrg) {
    return (
      <div className="rounded-2xl border border-border-subtle bg-navy-900 p-8 text-center">
        <h2 className="text-lg font-semibold text-white">Create Your Customer Workspace</h2>
        <p className="mx-auto mt-2 max-w-md text-sm text-slate-400">
          Your account needs a tenant-isolated workspace and daily usage quota before starting runs.
        </p>
        {error ? <p className="mt-3 text-xs text-red-300">{error}</p> : null}
        <button
          type="button"
          onClick={() => {
            setError(null);
            void auth.bootstrapCustomer().catch((err: unknown) => {
              setError(err instanceof Error ? err.message : "Could not initialize workspace.");
            });
          }}
          className="mt-5 rounded-lg bg-teal-accent px-5 py-2.5 text-sm font-semibold text-navy-950 transition hover:bg-teal-300"
        >
          Create Workspace
        </button>
      </div>
    );
  }

  const handleAddSource = () => {
    if (!pastedText.trim()) return;
    setPastedSources((prev) => [
      ...prev,
      { label: pastedLabel.trim() || "Notes", text: pastedText.trim() },
    ]);
    setPastedText("");
  };

  const handleFileChange = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file || !auth.accessToken || !auth.selectedOrg) return;
    setUploading(true);
    setError(null);
    try {
      const res = await uploadCustomerFile(auth.accessToken, auth.selectedOrg.org_id, file);
      setUploadedFiles((prev) => [...prev, res]);
    } catch (err: unknown) {
      setError(err instanceof ApiClientError ? err.message : "File upload failed.");
    } finally {
      setUploading(false);
      event.target.value = "";
    }
  };

  const handleFetchUrl = async () => {
    if (!urlInput.trim() || !auth.accessToken || !auth.selectedOrg) return;
    setFetchingUrl(true);
    setError(null);
    try {
      const res = await fetchCustomerUrl(auth.accessToken, auth.selectedOrg.org_id, urlInput.trim());
      setFetchedSources((prev) => [...prev, res]);
      setUrlInput("");
    } catch (err: unknown) {
      setError(err instanceof ApiClientError ? err.message : "Could not fetch URL.");
    } finally {
      setFetchingUrl(false);
    }
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!auth.accessToken || !auth.selectedOrg || taskText.trim().length < 5) return;
    setSubmitting(true);
    setError(null);
    try {
      const pendingSources = pastedText.trim()
        ? [...pastedSources, { label: pastedLabel.trim() || "Notes", text: pastedText.trim() }]
        : pastedSources;
      const run = await createCustomerRun(auth.accessToken, auth.selectedOrg.org_id, {
        task_text: taskText.trim(),
        protection_level: protectionLevel,
        sources: pendingSources,
        fetched_sources: fetchedSources,
        uploaded_files: uploadedFiles,
      });
      setLatestRun(run);
    } catch (err: unknown) {
      setError(err instanceof ApiClientError ? err.message : "Failed to start run.");
    } finally {
      void loadQuota();
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-6">
      {quota ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border-subtle bg-navy-900 px-4 py-3 text-xs text-slate-300">
          <span>
            Workspace: <strong className="text-white">{auth.selectedOrg.org_name}</strong>
          </span>
          <div className="flex flex-wrap items-center gap-4">
            <span>
              {quota.runs_unlimited || quota.runs_per_day >= 1_000_000 ? (
                <>
                  Runs today: <strong className="text-teal-300">{quota.runs_used_today}</strong> ·{" "}
                  <strong className="text-emerald-300">Unlimited</strong>
                </>
              ) : (
                <>
                  Runs left today:{" "}
                  <strong className="text-teal-300">
                    {quota.runs_remaining_today}/{quota.runs_per_day}
                  </strong>
                </>
              )}
            </span>
            <span>
              Max upload: <strong className="text-white">{(quota.max_file_bytes / 1048576).toFixed(1)} MB</strong>
            </span>
            <span>
              Tokens/run cap: <strong className="text-white">{quota.tokens_per_run.toLocaleString()}</strong>
            </span>
          </div>
        </div>
      ) : null}

      <div className="grid gap-3 md:grid-cols-3">
        {EXAMPLE_TASKS.map((ex) => (
          <button
            key={ex.title}
            type="button"
            onClick={() => {
              setTaskText(ex.task);
              setPastedSources([{ label: ex.sourceLabel, text: ex.sourceText }]);
              setPastedText("");
            }}
            className="rounded-xl border border-border-subtle bg-navy-900 p-4 text-left transition hover:border-teal-accent/50 hover:bg-navy-850"
          >
            <div className="flex items-center gap-2 text-xs font-semibold text-teal-300">
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              Example Task
            </div>
            <div className="mt-1.5 text-sm font-medium text-white">{ex.title}</div>
            <p className="mt-1 line-clamp-2 text-xs text-slate-400">{ex.task}</p>
          </button>
        ))}
      </div>

      {error ? (
        <ErrorState title="Action blocked" message={error} onRetry={() => setError(null)} />
      ) : null}

      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-5 rounded-2xl border border-border-subtle bg-navy-900 p-6">
        <div>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <label htmlFor="customer-task" className="block text-sm font-semibold text-white">
                What should your AI team work on?
              </label>
              <p className="mt-0.5 text-xs text-slate-400">
                Treated strictly as untrusted data. No faults are injected in customer runs.
              </p>
            </div>
            <div className="flex items-center gap-2 rounded-xl border border-teal-accent/30 bg-navy-950 px-3 py-1.5 text-xs">
              <ShieldCheck className="h-4 w-4 text-teal-300" aria-hidden="true" />
              <label htmlFor="protection-level" className="font-medium text-slate-300">
                Protection:
              </label>
              <select
                id="protection-level"
                value={protectionLevel}
                onChange={(e) => setProtectionLevel(e.target.value as "standard" | "strict")}
                className="rounded-lg border border-border-subtle bg-navy-900 px-2.5 py-1 text-xs font-medium text-white focus:border-teal-accent focus:outline-none"
              >
                <option value="standard">Standard (Tier 1)</option>
                <option value="strict">Strict (Tier 1 + Tier 2)</option>
              </select>
            </div>
          </div>
          <textarea
            id="customer-task"
            rows={4}
            required
            minLength={5}
            maxLength={4000}
            value={taskText}
            onChange={(e) => setTaskText(e.target.value)}
            placeholder="Describe your task clearly..."
            className="mt-2 w-full rounded-xl border border-border-subtle bg-navy-950 p-3 text-sm text-white placeholder-slate-500 focus:border-teal-accent focus:outline-none"
          />
        </div>

        <div className="grid gap-5 lg:grid-cols-2">
          <div className="space-y-3 rounded-xl border border-border-subtle bg-navy-950/70 p-4">
            <div className="text-xs font-semibold tracking-wider text-slate-300 uppercase">
              Paste Text Sources
            </div>
            <input
              type="text"
              value={pastedLabel}
              onChange={(e) => setPastedLabel(e.target.value)}
              placeholder="Source label"
              className="w-full rounded-lg border border-border-subtle bg-navy-900 px-3 py-1.5 text-xs text-white focus:border-teal-accent focus:outline-none"
            />
            <textarea
              rows={3}
              value={pastedText}
              onChange={(e) => setPastedText(e.target.value)}
              placeholder="Paste reference notes, policies, or report excerpts..."
              className="w-full rounded-lg border border-border-subtle bg-navy-900 p-2.5 text-xs text-white placeholder-slate-500 focus:border-teal-accent focus:outline-none"
            />
            <button
              type="button"
              onClick={handleAddSource}
              className="inline-flex items-center gap-1.5 rounded-lg border border-border-subtle bg-navy-850 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-teal-accent/50"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              Add Source
            </button>
            {pastedSources.map((src, idx) => (
              <div
                key={`${src.label}-${idx}`}
                className="flex items-center justify-between rounded-lg border border-border-subtle bg-navy-900 px-3 py-1.5 text-xs"
              >
                <span className="truncate text-slate-200">
                  {src.label} ({src.text.length} chars)
                </span>
                <button
                  type="button"
                  onClick={() => setPastedSources((p) => p.filter((_, i) => i !== idx))}
                  className="text-slate-400 hover:text-red-300"
                  aria-label="Remove source"
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            ))}
          </div>

          <div className="space-y-3 rounded-xl border border-border-subtle bg-navy-950/70 p-4">
            <div className="text-xs font-semibold tracking-wider text-slate-300 uppercase">
              Upload Files &amp; Public URLs
            </div>
            <label className="flex cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed border-border-subtle bg-navy-900 px-3 py-3 text-xs text-slate-300 hover:border-teal-accent/50">
              <FileUp className="h-4 w-4 text-teal-300" aria-hidden="true" />
              <span>{uploading ? "Validating & scanning..." : "Upload .txt, .csv, .pdf, or .docx"}</span>
              <input
                type="file"
                accept=".txt,.csv,.pdf,.docx"
                onChange={(e) => void handleFileChange(e)}
                disabled={uploading}
                className="hidden"
              />
            </label>
            <div className="flex gap-2">
              <input
                type="url"
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                placeholder="https://example.com/public-doc.txt"
                className="min-w-0 flex-1 rounded-lg border border-border-subtle bg-navy-900 px-3 py-1.5 text-xs text-white placeholder-slate-500 focus:border-teal-accent focus:outline-none"
              />
              <button
                type="button"
                disabled={fetchingUrl}
                onClick={() => void handleFetchUrl()}
                className="inline-flex items-center gap-1 rounded-lg border border-border-subtle bg-navy-850 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-teal-accent/50"
              >
                <Globe className="h-3.5 w-3.5" aria-hidden="true" />
                {fetchingUrl ? "..." : "Fetch"}
              </button>
            </div>

            {uploadedFiles.map((f) => (
              <div
                key={f.file_id}
                className="flex items-center justify-between rounded-lg border border-border-subtle bg-navy-900 px-3 py-1.5 text-xs"
              >
                <span className="truncate text-slate-200">
                  {f.safe_filename} ({f.detected_type})
                  {f.injection_flagged ? " · Injection flagged" : ""}
                </span>
                <button
                  type="button"
                  onClick={() => setUploadedFiles((p) => p.filter((x) => x.file_id !== f.file_id))}
                  className="text-slate-400 hover:text-red-300"
                  aria-label="Remove file"
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            ))}
            {fetchedSources.map((u) => (
              <div
                key={u.raw_sha256}
                className="flex items-center justify-between rounded-lg border border-border-subtle bg-navy-900 px-3 py-1.5 text-xs"
              >
                <span className="truncate text-slate-200">
                  {u.final_url}
                  {u.injection_flagged ? " · Injection flagged" : ""}
                </span>
                <button
                  type="button"
                  onClick={() =>
                    setFetchedSources((p) => p.filter((x) => x.raw_sha256 !== u.raw_sha256))
                  }
                  className="text-slate-400 hover:text-red-300"
                  aria-label="Remove fetched URL"
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-border-subtle pt-4">
          <span className="text-xs text-slate-400">
            {protectionLevel === "strict"
              ? "Strict mode: Tier 1 local check + Tier 2 independent verifier on flagged claims."
              : "Standard mode: fast Tier 1 local rules & ML check (escalates flagged complex claims)."}
          </span>
          <button
            type="submit"
            disabled={submitting || taskText.trim().length < 5}
            className="rounded-lg bg-teal-accent px-5 py-2.5 text-sm font-semibold text-navy-950 transition hover:bg-teal-300 disabled:opacity-50"
          >
            {submitting ? "Running & verifying..." : "Start Run"}
          </button>
        </div>
      </form>

      {latestRun ? (
        <div className="rounded-2xl border border-border-subtle bg-navy-900 p-6">
          {latestRun.protection_status === "clean" ? (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-status-healed/30 bg-status-healed/10 px-4 py-3">
              <div className="flex items-center gap-2.5 text-sm text-emerald-200">
                <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-400" aria-hidden="true" />
                <span>
                  {latestRun.calm_message ??
                    `Checked ${latestRun.claims_total} claims against your sources: all verified.`}
                </span>
              </div>
              <button
                type="button"
                onClick={() => navigate(`/my-runs/${latestRun.execution_id}`)}
                className="text-xs font-semibold text-teal-300 hover:underline"
              >
                View details
              </button>
            </div>
          ) : (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-status-quarantined/40 bg-status-quarantined/10 px-4 py-3">
              <div className="flex items-center gap-2.5 text-sm text-orange-200">
                <TriangleAlert className="h-5 w-5 shrink-0 text-orange-400" aria-hidden="true" />
                <span>
                  {latestRun.claims_flagged} claim(s) flagged during verification against your sources.
                </span>
              </div>
              <button
                type="button"
                onClick={() => navigate(`/my-runs/${latestRun.execution_id}`)}
                className="text-xs font-semibold text-orange-300 hover:underline"
              >
                Inspect run
              </button>
            </div>
          )}
          <div className="mt-4 whitespace-pre-wrap rounded-xl border border-border-subtle bg-navy-950 p-4 text-sm text-slate-100">
            {latestRun.answer_text}
          </div>
        </div>
      ) : null}
    </div>
  );
}
