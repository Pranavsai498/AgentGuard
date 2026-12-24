import {
  Check,
  CheckCircle2,
  Copy,
  FileUp,
  Globe,
  Loader2,
  Plus,
  ShieldCheck,
  Sparkles,
  Trash2,
  TriangleAlert,
  UserCheck,
  X,
} from "lucide-react";
import { useMemo, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import {
  ApiClientError,
  createCustomerRun,
  fetchCustomerUrl,
  getCustomerRunDetail,
  reviewCustomerClaim,
  uploadCustomerFile,
} from "../api/client";
import { AgentRingLiveView } from "../components/agentRing/AgentRingLiveView";
import { buildEventsFromCustomerRun } from "../components/agentRing/ringReducer";
import type { RingTopology } from "../components/agentRing/ringTypes";
import { EmptyState, LoadingState } from "../components/StatePanel";
import { useAuth } from "../contexts/AuthContext";
import type {
  CustomerRunDetailResponse,
  RuntimeMode,
  UploadedFileResponse,
  UrlFetchResponse,
} from "../types/api";

interface MyWorkspacePageProps {
  onOpenAuth: () => void;
  defaultMode?: RuntimeMode | null;
  localOnlyMode?: boolean;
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

export function MyWorkspacePage({
  onOpenAuth,
  defaultMode = null,
  localOnlyMode = false,
}: MyWorkspacePageProps) {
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

  const [submitting, setSubmitting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [fetchingUrl, setFetchingUrl] = useState(false);
  const [bootstrapping, setBootstrapping] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copiedAnswer, setCopiedAnswer] = useState(false);
  const [reviewingClaimId, setReviewingClaimId] = useState<string | null>(null);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [reviewRevision, setReviewRevision] = useState(0);
  const answerRef = useRef<HTMLElement | null>(null);
  const [latestRun, setLatestRun] = useState<CustomerRunDetailResponse | null>(null);
  const ringEvents = useMemo(
    () => (latestRun ? buildEventsFromCustomerRun(latestRun) : []),
    [latestRun],
  );
  const ringTopology: RingTopology =
    latestRun?.topology === "star" || latestRun?.topology === "mesh"
      ? latestRun.topology
      : "linear";
  const ringRoles = useMemo(
    () => (latestRun && latestRun.steps.length > 0 ? latestRun.steps.map((s) => s.agent_role) : undefined),
    [latestRun],
  );

  const handleReviewGroup = async (claimIds: string[], decision: "verified" | "rejected") => {
    if (
      reviewingClaimId !== null ||
      !auth.accessToken ||
      !auth.selectedOrg ||
      !latestRun ||
      claimIds.length === 0
    ) {
      return;
    }
    const orgId = auth.selectedOrg.org_id;
    const targetExecId = latestRun.execution_id;
    setReviewingClaimId(claimIds[0]);
    setReviewError(null);
    let anySaved = false;
    try {
      for (const cid of claimIds) {
        await reviewCustomerClaim(auth.accessToken, orgId, targetExecId, cid, decision);
        anySaved = true;
      }
    } catch (err: unknown) {
      setReviewError(
        err instanceof ApiClientError ? err.message : "Could not save your review decision.",
      );
    } finally {
      if (anySaved) {
        const { invalidatePrefix } = await import("../lib/swrCache");
        invalidatePrefix(`${orgId}:customer-runs`);
        invalidatePrefix(`${orgId}:profile-`);
        invalidatePrefix(`${orgId}:overview`);
        invalidatePrefix(`${orgId}:showcase`);
        try {
          const updated = await getCustomerRunDetail(auth.accessToken, orgId, targetExecId);
          setLatestRun(updated);
          setReviewRevision((prev) => prev + 1);
        } catch {
          // Non-fatal; review was already persisted.
        }
      }
      setReviewingClaimId(null);
    }
  };

  const pendingApprovalGroups = useMemo(() => {
    if (!latestRun) return [];
    const isTrivialStub = (text: string): boolean => {
      const clean = text.replace(/\s+/g, " ").trim();
      if (!clean) return true;
      // Never hide short factual claims that carry numbers, currency, or percentages.
      if (/\d/.test(clean)) return false;
      if (clean.length < 12) return true;
      return /^[A-Za-z\s/()&-]+:\s*$/.test(clean);
    };
    // Strip only bullet/list markers, NEVER bare leading digits like "12%" vs "18%".
    const normalizeKey = (text: string): string =>
      text
        .toLowerCase()
        .replace(/["'`]/g, "")
        .replace(/^(?:[-*•]\s+|\d+[.)]\s+)/, "")
        .replace(/\s+/g, " ")
        .trim();

    const groups = new Map<
      string,
      { representative: CustomerRunDetailResponse["claims"][number]; claimIds: string[] }
    >();
    for (const cl of latestRun.claims) {
      if (
        !["needs_review", "insufficient_evidence", "pending"].includes(cl.verification_status) ||
        isTrivialStub(cl.statement)
      ) {
        continue;
      }
      const k = normalizeKey(cl.statement);
      const existing = groups.get(k);
      if (existing) {
        existing.claimIds.push(cl.id);
      } else {
        groups.set(k, { representative: cl, claimIds: [cl.id] });
      }
    }
    return Array.from(groups.values());
  }, [latestRun]);

  const latestVerifByClaim = useMemo(() => {
    const map = new Map<string, CustomerRunDetailResponse["verifications"][number]>();
    if (!latestRun) return map;
    for (const v of latestRun.verifications) {
      map.set(v.claim_id, v);
    }
    return map;
  }, [latestRun]);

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
          disabled={bootstrapping}
          onClick={() => {
            if (bootstrapping) return;
            setError(null);
            setBootstrapping(true);
            void auth
              .bootstrapCustomer()
              .catch((err: unknown) => {
                setError(err instanceof Error ? err.message : "Could not initialize workspace.");
              })
              .finally(() => setBootstrapping(false));
          }}
          className="mt-5 rounded-lg bg-teal-accent px-5 py-2.5 text-sm font-semibold text-navy-950 transition hover:bg-teal-300 disabled:opacity-50"
        >
          {bootstrapping ? "Creating..." : "Create Workspace"}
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
    if (submitting || uploading || fetchingUrl || !auth.accessToken || !auth.selectedOrg || taskText.trim().length < 5) {
      return;
    }
    const orgId = auth.selectedOrg.org_id;
    setSubmitting(true);
    setError(null);
    try {
      const pendingSources = pastedText.trim()
        ? [...pastedSources, { label: pastedLabel.trim() || "Notes", text: pastedText.trim() }]
        : pastedSources;
      const run = await createCustomerRun(auth.accessToken, orgId, {
        task_text: taskText.trim(),
        protection_level: protectionLevel,
        sources: pendingSources,
        fetched_sources: fetchedSources,
        uploaded_files: uploadedFiles,
      });
      const { invalidatePrefix } = await import("../lib/swrCache");
      invalidatePrefix(`${orgId}:customer-runs`);
      invalidatePrefix(`${orgId}:profile-`);
      invalidatePrefix(`${orgId}:overview`);
      invalidatePrefix(`${orgId}:showcase`);
      setLatestRun(run);
      setReviewRevision(0);
      setReviewError(null);
      window.setTimeout(() => {
        answerRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }, 120);
    } catch (err: unknown) {
      setError(err instanceof ApiClientError ? err.message : "Failed to start run.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-6">
      {auth.selectedOrg ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border-subtle bg-navy-900 px-4 py-2.5 text-xs text-slate-300">
          <span>
            Workspace: <strong className="text-white">{auth.selectedOrg.org_name}</strong>
          </span>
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
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-status-tainted/45 bg-status-tainted/10 px-4 py-3 text-xs text-red-200"
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={() => setError(null)}
            className="rounded-md border border-red-400/40 px-2.5 py-1 text-[11px] font-medium hover:bg-red-500/20"
          >
            Dismiss
          </button>
        </div>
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
            maxLength={16000}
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
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  handleAddSource();
                }
              }}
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
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    void handleFetchUrl();
                  }
                }}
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
            {fetchedSources.map((u, idx) => (
              <div
                key={`${u.final_url}-${u.raw_sha256}-${idx}`}
                className="flex items-center justify-between gap-2 rounded-lg border border-border-subtle bg-navy-900 px-3 py-1.5 text-xs"
              >
                <span className="truncate text-slate-200">
                  {u.final_url}
                  {u.injection_flagged ? " · Injection flagged" : ""}
                </span>
                <button
                  type="button"
                  onClick={() => setFetchedSources((p) => p.filter((_, i) => i !== idx))}
                  className="shrink-0 text-slate-400 hover:text-red-300"
                  aria-label="Remove fetched URL"
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-border-subtle pt-4">
          <div className="min-w-0 flex-1 space-y-1">
            <span className="block text-xs text-slate-400">
              {protectionLevel === "strict"
                ? "Strict mode: Tier 1 local check + Tier 2 independent verifier on flagged claims."
                : "Standard mode: fast Tier 1 local rules & ML check (escalates flagged complex claims)."}
            </span>
          </div>
          <button
            type="submit"
            disabled={submitting || uploading || fetchingUrl || taskText.trim().length < 5}
            className="ag-btn-press inline-flex shrink-0 items-center gap-2 rounded-lg bg-teal-accent px-5 py-2.5 text-sm font-semibold text-navy-950 hover:bg-teal-300 disabled:opacity-50"
          >
            {submitting ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                Running &amp; verifying...
              </>
            ) : (
              "Start Run"
            )}
          </button>
        </div>
      </form>

      {submitting ? (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center gap-3 rounded-xl border border-sky-400/40 bg-sky-500/10 px-4 py-3 text-xs text-sky-100"
        >
          <Loader2 className="h-4 w-4 shrink-0 animate-spin text-sky-300" aria-hidden="true" />
          <span>
            Your AI team is running and AgentGuard is verifying claims against your sources. Complex
            LIVE tasks can take 30–120 seconds — stay on this page to see the ring replay and final
            answer below.
          </span>
        </div>
      ) : null}

      {/* Shared AgentGuard Ring right on Customer New Task (idle walkthrough or live run result) */}
      <div>
        <AgentRingLiveView
          key={latestRun ? `${latestRun.execution_id}-${reviewRevision}` : "idle"}
          events={ringEvents}
          topology={ringTopology}
          roles={ringRoles}
          mode={latestRun ? (latestRun.mode === "LIVE" ? "LIVE" : "MOCK") : defaultMode}
          localOnlyMode={localOnlyMode}
          isCustomerRole={true}
          autoPlay={Boolean(latestRun)}
          title="AgentGuard Ring · Customer View"
        />
      </div>

      {/* Final Answer anchored clearly at the bottom of the page */}
      {latestRun ? (
        <section
          id="final-answer"
          ref={answerRef}
          aria-label="Final Answer"
          className="ag-glass space-y-4 rounded-2xl border border-teal-accent/35 p-6"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-base font-bold text-white">Final Answer</h2>
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="rounded-full border border-border-subtle bg-navy-950 px-2.5 py-0.5 text-slate-300">
                {latestRun.claims_verified}/{latestRun.claims_total} claims verified
              </span>
              <span className="rounded-full border border-border-subtle bg-navy-950 px-2.5 py-0.5 text-slate-300">
                {latestRun.latency_ms >= 1000
                  ? `${(latestRun.latency_ms / 1000).toFixed(1)} s`
                  : `${latestRun.latency_ms.toFixed(0)} ms`}
              </span>
              <span className="rounded-full border border-border-subtle bg-navy-950 px-2.5 py-0.5 text-slate-300">
                {latestRun.tokens_used.toLocaleString()} tok
              </span>
              <button
                type="button"
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(latestRun.answer_text);
                    setCopiedAnswer(true);
                    window.setTimeout(() => setCopiedAnswer(false), 1800);
                  } catch {
                    // Clipboard may be restricted in headless contexts.
                  }
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-border-subtle bg-navy-950 px-2.5 py-1 font-medium text-slate-200 hover:border-teal-accent/50"
              >
                {copiedAnswer ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                    Copied
                  </>
                ) : (
                  <>
                    <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                    Copy
                  </>
                )}
              </button>
            </div>
          </div>

          {["clean", "verified", "fixed_and_verified"].includes(latestRun.protection_status) ? (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-status-healed/30 bg-status-healed/10 px-4 py-3">
              <div className="flex items-center gap-2.5 text-sm text-emerald-200">
                <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-400" aria-hidden="true" />
                <span>
                  {latestRun.calm_message ??
                    (latestRun.protection_status === "fixed_and_verified"
                      ? `Issue caught, repaired, and re-verified (${latestRun.claims_verified}/${latestRun.claims_total} claims verified).`
                      : latestRun.claims_verified === latestRun.claims_total
                        ? `Checked ${latestRun.claims_total} claims against your sources: all verified.`
                        : `${latestRun.claims_verified} of ${latestRun.claims_total} claims verified.`)}
                </span>
              </div>
              <button
                type="button"
                onClick={() => navigate(`/my-runs/${latestRun.execution_id}`)}
                className="text-xs font-semibold text-teal-300 hover:underline"
              >
                View full details
              </button>
            </div>
          ) : (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-status-quarantined/40 bg-status-quarantined/10 px-4 py-3">
              <div className="flex items-center gap-2.5 text-sm text-orange-200">
                <TriangleAlert className="h-5 w-5 shrink-0 text-orange-400" aria-hidden="true" />
                <span>
                  {pendingApprovalGroups.length > 0
                    ? `${pendingApprovalGroups.length} item(s) need your approval right below before treating this output as verified.`
                    : `${latestRun.claims_flagged} claim(s) flagged during verification — inspect before relying on this output.`}
                </span>
              </div>
              <button
                type="button"
                onClick={() => navigate(`/my-runs/${latestRun.execution_id}`)}
                className="text-xs font-medium text-slate-300 hover:text-teal-300 hover:underline"
              >
                Open in Past Runs
              </button>
            </div>
          )}

          {reviewError ? (
            <div
              role="alert"
              className="rounded-xl border border-red-500/40 bg-red-500/10 px-4 py-2.5 text-xs text-red-200"
            >
              {reviewError}
            </div>
          ) : null}

          {pendingApprovalGroups.length > 0 ? (
            <div className="rounded-xl border border-status-quarantined/45 bg-navy-950/90 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-sm font-semibold text-white">
                  <UserCheck className="h-4.5 w-4.5 text-orange-400" aria-hidden="true" />
                  Human Approval Needed ({pendingApprovalGroups.length})
                </div>
                <span className="text-[11px] text-orange-200/80">
                  Approve or reject here — the AgentGuard Ring replays automatically after saving.
                </span>
              </div>
              <div className="mt-3 space-y-2.5">
                {pendingApprovalGroups.map(({ representative: cl, claimIds }) => {
                  const latestV = latestVerifByClaim.get(cl.id);
                  const busy = reviewingClaimId !== null;
                  return (
                    <div
                      key={cl.id}
                      className="flex flex-col gap-3 rounded-xl border border-border-subtle bg-navy-900 p-3.5 text-xs sm:flex-row sm:items-start sm:justify-between"
                    >
                      <div className="min-w-0 flex-1 space-y-1">
                        <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-slate-400">
                          <span>{cl.id.slice(0, 8)}</span>
                          <span>·</span>
                          <span>{cl.origin_agent}</span>
                          {claimIds.length > 1 ? (
                            <span className="rounded bg-navy-850 px-1.5 py-0.5 text-[10px] text-slate-300">
                              ×{claimIds.length} copies
                            </span>
                          ) : null}
                        </div>
                        <p className="whitespace-pre-wrap text-sm text-slate-100">{cl.statement}</p>
                        {latestV ? (
                          <p className="text-[11px] text-slate-400">{latestV.rationale}</p>
                        ) : null}
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleReviewGroup(claimIds, "verified")}
                          className="inline-flex items-center gap-1 rounded-lg bg-status-healed/20 px-3 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-status-healed/30 disabled:opacity-60"
                        >
                          <Check className="h-3.5 w-3.5" aria-hidden="true" />
                          {busy ? "Saving..." : "Approve"}
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleReviewGroup(claimIds, "rejected")}
                          className="inline-flex items-center gap-1 rounded-lg bg-status-tainted/20 px-3 py-1.5 text-xs font-semibold text-red-200 hover:bg-status-tainted/30 disabled:opacity-60"
                        >
                          <X className="h-3.5 w-3.5" aria-hidden="true" />
                          Reject
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          ) : null}

          <div className="whitespace-pre-wrap rounded-xl border border-teal-accent/25 bg-navy-950 p-5 text-sm leading-relaxed text-white">
            {latestRun.answer_text}
          </div>
        </section>
      ) : null}
    </div>
  );
}
