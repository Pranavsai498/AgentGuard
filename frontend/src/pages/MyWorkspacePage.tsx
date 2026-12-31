import {
  Check,
  CheckCircle2,
  Copy,
  FileUp,
  Globe,
  Loader2,
  Mic,
  Plus,
  ShieldCheck,
  Sparkles,
  Trash2,
  TriangleAlert,
  UserCheck,
  X,
} from "lucide-react";
import { useMemo, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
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
import { SpeakButton } from "../components/SpeakButton";
import { EmptyState, LoadingState } from "../components/StatePanel";
import { VoiceErrorReportPanel } from "../components/VoiceErrorReportPanel";
import { useAuth } from "../contexts/AuthContext";
import { nativeLanguageLabel } from "../lib/speech";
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
  const { t } = useTranslation();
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
  const [showVoiceReport, setShowVoiceReport] = useState(false);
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
    () =>
      latestRun && latestRun.steps.length > 0
        ? latestRun.steps.map((s) => s.agent_role)
        : undefined,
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
      if (/\d/.test(clean)) return false;
      if (clean.length < 12) return true;
      return /^[A-Za-z\s/()&-]+:\s*$/.test(clean);
    };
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
        title={t("workspace.authNotConfiguredTitle")}
        description={t("workspace.authNotConfiguredDesc")}
        phaseNote="Customer Mode · Ready"
      />
    );
  }

  if (auth.loading) {
    return <LoadingState label={t("workspace.checkingSession")} />;
  }

  if (!auth.accessToken) {
    return (
      <div className="space-y-5">
        <EmptyState
          title={t("workspace.authTitle")}
          description={t("workspace.authDescription")}
          phaseNote="Protected Workspace"
        />
        <div className="flex justify-center">
          <button
            type="button"
            onClick={onOpenAuth}
            className="ag-btn-primary rounded-lg px-5 py-2.5 text-sm"
          >
            {t("workspace.authButton")}
          </button>
        </div>
      </div>
    );
  }

  if (!auth.selectedOrg) {
    if (auth.profileError) {
      return (
        <div
          role="alert"
          className="ag-glass rounded-xl border-error/45 p-8 text-center"
        >
          <h2 className="font-display text-2xl font-normal text-ivory">
            {t("state.errorTitle")}
          </h2>
          <p className="mx-auto mt-2 max-w-md text-sm text-text-secondary">{auth.profileError}</p>
          <button
            type="button"
            onClick={() => void auth.refreshProfile()}
            className="ag-btn-primary mt-5 rounded-lg px-5 py-2.5 text-sm"
          >
            {t("state.retry")}
          </button>
        </div>
      );
    }
    return (
      <div className="ag-glass rounded-xl p-8 text-center">
        <h2 className="font-display text-2xl font-normal text-ivory">
          {t("workspace.createWorkspaceTitle")}
        </h2>
        <p className="mx-auto mt-2 max-w-md text-sm text-text-secondary">
          {t("workspace.createWorkspaceDescription")}
        </p>
        {error ? <p className="mt-3 text-xs text-error">{error}</p> : null}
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
          className="ag-btn-primary mt-5 rounded-lg px-5 py-2.5 text-sm disabled:opacity-50"
        >
          {bootstrapping ? t("workspace.creating") : t("workspace.createWorkspaceButton")}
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
    if (
      submitting ||
      uploading ||
      fetchingUrl ||
      !auth.accessToken ||
      !auth.selectedOrg ||
      taskText.trim().length < 5
    ) {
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
        fetched_source_ids: fetchedSources.map((u) => u.source_id),
        uploaded_file_ids: uploadedFiles.map((f) => f.source_id),
      });
      const { invalidatePrefix } = await import("../lib/swrCache");
      invalidatePrefix(`${orgId}:customer-runs`);
      invalidatePrefix(`${orgId}:profile-`);
      invalidatePrefix(`${orgId}:overview`);
      invalidatePrefix(`${orgId}:showcase`);
      setLatestRun(run);
      setShowVoiceReport(false);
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
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border-subtle bg-obsidian-secondary px-4 py-2.5 text-xs text-text-secondary">
          <span>
            {t("workspace.workspaceLabel")}{" "}
            <strong className="font-semibold text-ivory">{auth.selectedOrg.org_name}</strong>
          </span>
          <span className="font-heading text-[10px] font-semibold tracking-[0.12em] text-text-muted uppercase">
            {t("workspace.tenantBadge")}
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
            className="ag-panel group rounded-xl p-4 text-left transition-colors hover:bg-surface-secondary"
          >
            <div className="flex items-center gap-2 font-heading text-[10px] font-semibold tracking-[0.12em] text-gold uppercase">
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              {t("workspace.exampleTask")}
            </div>
            <div className="mt-2 font-heading text-sm font-semibold text-ivory group-hover:text-gold-soft">
              {ex.title}
            </div>
            <p className="mt-1 line-clamp-2 text-xs leading-relaxed text-text-muted">{ex.task}</p>
          </button>
        ))}
      </div>

      {error ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-error/45 bg-error/10 px-4 py-3 text-xs text-ivory"
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={() => setError(null)}
            className="ag-btn-secondary rounded-md border-error/40 px-2.5 py-1 text-[11px]"
          >
            {t("state.dismiss")}
          </button>
        </div>
      ) : null}

      <form
        onSubmit={(e) => void handleSubmit(e)}
        className="ag-glass space-y-5 rounded-xl p-6"
      >
        <div>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <label
                htmlFor="customer-task"
                className="block font-heading text-sm font-semibold text-ivory"
              >
                {t("workspace.taskHeading")}
              </label>
              <p className="mt-0.5 text-xs text-text-muted">{t("workspace.taskHint")}</p>
            </div>
            <div className="flex items-center gap-2 rounded-lg border border-border-strong bg-obsidian px-3 py-1.5 text-xs">
              <ShieldCheck className="h-4 w-4 text-gold" aria-hidden="true" />
              <label htmlFor="protection-level" className="font-medium text-text-secondary">
                {t("workspace.protectionLabel")}
              </label>
              <select
                id="protection-level"
                value={protectionLevel}
                onChange={(e) => setProtectionLevel(e.target.value as "standard" | "strict")}
                className="ag-input rounded-md px-2.5 py-1 text-xs font-medium"
              >
                <option value="standard">{t("workspace.protectionStandard")}</option>
                <option value="strict">{t("workspace.protectionStrict")}</option>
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
            placeholder={t("workspace.taskPlaceholder")}
            className="ag-input mt-2.5 w-full rounded-lg p-3.5 text-sm"
          />
        </div>

        <div className="grid gap-5 lg:grid-cols-2">
          <div className="space-y-3 rounded-lg border border-border-subtle bg-obsidian p-4">
            <div className="ag-metric-label">{t("workspace.pasteSources")}</div>
            <input
              type="text"
              aria-label={t("workspace.sourceLabelPlaceholder")}
              value={pastedLabel}
              onChange={(e) => setPastedLabel(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  handleAddSource();
                }
              }}
              placeholder={t("workspace.sourceLabelPlaceholder")}
              className="ag-input w-full rounded-lg px-3 py-2 text-xs"
            />
            <textarea
              rows={3}
              aria-label={t("workspace.sourceTextPlaceholder")}
              value={pastedText}
              onChange={(e) => setPastedText(e.target.value)}
              placeholder={t("workspace.sourceTextPlaceholder")}
              className="ag-input w-full rounded-lg p-2.5 text-xs"
            />
            <button
              type="button"
              onClick={handleAddSource}
              className="ag-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs"
            >
              <Plus className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
              {t("workspace.addSource")}
            </button>
            {pastedSources.map((src, idx) => (
              <div
                key={`${src.label}-${idx}`}
                className="flex items-center justify-between rounded-lg border border-border-subtle bg-surface-primary px-3 py-1.5 text-xs"
              >
                <span className="truncate text-ivory">
                  {src.label}{" "}
                  <span className="text-text-muted">
                    ({src.text.length} {t("workspace.chars")})
                  </span>
                </span>
                <button
                  type="button"
                  onClick={() => setPastedSources((p) => p.filter((_, i) => i !== idx))}
                  className="text-text-muted transition hover:text-error"
                  aria-label={t("workspace.removeSource")}
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            ))}
          </div>

          <div className="space-y-3 rounded-lg border border-border-subtle bg-obsidian p-4">
            <div className="ag-metric-label">{t("workspace.uploadSection")}</div>
            <label className="flex cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed border-border-strong bg-surface-primary px-3 py-3.5 text-xs text-text-secondary transition-colors focus-within:border-gold focus-within:ring-2 focus-within:ring-gold hover:border-gold hover:text-ivory">
              <FileUp className="h-4 w-4 text-gold" aria-hidden="true" />
              <span>
                {uploading ? t("workspace.uploading") : t("workspace.uploadLabel")}
              </span>
              <input
                type="file"
                accept=".txt,.csv,.pdf,.docx"
                onChange={(e) => void handleFileChange(e)}
                disabled={uploading}
                className="sr-only"
              />
            </label>
            <div className="flex gap-2">
              <input
                type="url"
                aria-label="Public document URL"
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    void handleFetchUrl();
                  }
                }}
                placeholder="https://example.com/public-doc.txt"
                className="ag-input min-w-0 flex-1 rounded-lg px-3 py-2 text-xs"
              />
              <button
                type="button"
                disabled={fetchingUrl}
                onClick={() => void handleFetchUrl()}
                className="ag-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs"
              >
                <Globe className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
                {fetchingUrl ? "…" : t("workspace.fetch")}
              </button>
            </div>

            {uploadedFiles.map((f) => (
              <div
                key={f.file_id}
                className="flex items-center justify-between rounded-lg border border-border-subtle bg-surface-primary px-3 py-1.5 text-xs"
              >
                <span className="truncate text-ivory">
                  {f.safe_filename} <span className="text-text-muted">({f.detected_type})</span>
                  {f.detected_language ? (
                    <span className="ml-1.5 rounded border border-border-subtle bg-obsidian px-1.5 py-0.5 text-[10px] text-gold-soft">
                      {f.is_mixed_language && f.detected_languages && f.detected_languages.length > 1
                        ? t("langBadge.mixed", {
                            langs: f.detected_languages.map(nativeLanguageLabel).join(", "),
                          })
                        : t("langBadge.detected", {
                            lang: nativeLanguageLabel(f.detected_language),
                          })}
                    </span>
                  ) : null}
                  {f.injection_flagged ? (
                    <span className="ml-1.5 text-error">{t("workspace.injectionFlagged")}</span>
                  ) : null}
                </span>
                <button
                  type="button"
                  onClick={() => setUploadedFiles((p) => p.filter((x) => x.file_id !== f.file_id))}
                  className="text-text-muted transition hover:text-error"
                  aria-label={t("workspace.removeFile")}
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            ))}
            {fetchedSources.map((u, idx) => (
              <div
                key={`${u.final_url}-${u.raw_sha256}-${idx}`}
                className="flex items-center justify-between gap-2 rounded-lg border border-border-subtle bg-surface-primary px-3 py-1.5 text-xs"
              >
                <span className="truncate text-ivory">
                  {u.final_url}
                  {u.detected_language ? (
                    <span className="ml-1.5 rounded border border-border-subtle bg-obsidian px-1.5 py-0.5 text-[10px] text-gold-soft">
                      {u.is_mixed_language && u.detected_languages && u.detected_languages.length > 1
                        ? t("langBadge.mixed", {
                            langs: u.detected_languages.map(nativeLanguageLabel).join(", "),
                          })
                        : t("langBadge.detected", {
                            lang: nativeLanguageLabel(u.detected_language),
                          })}
                    </span>
                  ) : null}
                  {u.injection_flagged ? (
                    <span className="ml-1.5 text-error">{t("workspace.injectionFlagged")}</span>
                  ) : null}
                </span>
                <button
                  type="button"
                  onClick={() => setFetchedSources((p) => p.filter((_, i) => i !== idx))}
                  className="shrink-0 text-text-muted transition hover:text-error"
                  aria-label={t("workspace.removeUrl")}
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-border-subtle pt-4">
          <span className="min-w-0 flex-1 text-xs text-text-muted">
            {protectionLevel === "strict"
              ? t("workspace.protectionStrictNote")
              : t("workspace.protectionStandardNote")}
          </span>
          <button
            type="submit"
            disabled={submitting || uploading || fetchingUrl || taskText.trim().length < 5}
            className="ag-btn-primary inline-flex shrink-0 items-center gap-2 rounded-lg px-6 py-2.5 text-sm disabled:opacity-50"
          >
            {submitting ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                {t("workspace.runningButton")}
              </>
            ) : (
              t("workspace.startRun")
            )}
          </button>
        </div>
      </form>

      {submitting ? (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center gap-3 rounded-lg border border-info/45 bg-info/10 px-4 py-3 text-xs text-ivory"
        >
          <Loader2 className="h-4 w-4 shrink-0 animate-spin text-info" aria-hidden="true" />
          <span>{t("workspace.runningBanner")}</span>
        </div>
      ) : null}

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
          title={t("workspace.ringTitle")}
        />
      </div>

      {latestRun ? (
        <section
          id="final-answer"
          ref={answerRef}
          aria-label="Final Answer"
          className="ag-glass space-y-4 rounded-xl border-border-strong p-6"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="font-display text-xl font-normal text-ivory">Final Answer</h2>
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="rounded-full border border-border-subtle bg-obsidian px-2.5 py-0.5 font-mono text-[11px] text-gold-soft">
                {latestRun.claims_verified}/{latestRun.claims_total} claims verified
              </span>
              <span className="rounded-full border border-border-subtle bg-obsidian px-2.5 py-0.5 font-mono text-[11px] text-text-secondary">
                {latestRun.latency_ms >= 1000
                  ? `${(latestRun.latency_ms / 1000).toFixed(1)} s`
                  : `${latestRun.latency_ms.toFixed(0)} ms`}
              </span>
              <span className="rounded-full border border-border-subtle bg-obsidian px-2.5 py-0.5 font-mono text-[11px] text-text-secondary">
                {latestRun.tokens_used.toLocaleString()} tok
              </span>
              <SpeakButton text={latestRun.answer_text} />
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
                className="ag-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs"
              >
                {copiedAnswer ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-success" aria-hidden="true" />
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
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-success/40 bg-success/10 px-4 py-3">
              <div className="flex items-center gap-2.5 text-sm text-ivory">
                <CheckCircle2 className="h-4.5 w-4.5 shrink-0 text-success" aria-hidden="true" />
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
                className="text-xs font-semibold text-gold-soft hover:underline"
              >
                View full details
              </button>
            </div>
          ) : (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-warning/45 bg-warning/10 px-4 py-3">
              <div className="flex items-center gap-2.5 text-sm text-ivory">
                <TriangleAlert className="h-4.5 w-4.5 shrink-0 text-warning" aria-hidden="true" />
                <span>
                  {pendingApprovalGroups.length > 0
                    ? `${pendingApprovalGroups.length} item(s) need your approval right below before treating this output as verified.`
                    : `${latestRun.claims_flagged} claim(s) flagged during verification — inspect before relying on this output.`}
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <SpeakButton
                  language="en"
                  text={
                    pendingApprovalGroups.length > 0
                      ? `Warning: ${pendingApprovalGroups.length} item(s) need your approval before treating this output as verified.`
                      : `Warning: ${latestRun.claims_flagged} claim(s) flagged during verification.`
                  }
                />
                <button
                  type="button"
                  onClick={() => navigate(`/my-runs/${latestRun.execution_id}`)}
                  className="text-xs font-medium text-text-secondary hover:text-gold-soft hover:underline"
                >
                  Open in Past Runs
                </button>
              </div>
            </div>
          )}

          {reviewError ? (
            <div
              role="alert"
              className="rounded-lg border border-error/45 bg-error/10 px-4 py-2.5 text-xs text-ivory"
            >
              {reviewError}
            </div>
          ) : null}

          {pendingApprovalGroups.length > 0 ? (
            <div className="rounded-lg border border-warning/40 bg-obsidian p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 font-heading text-sm font-semibold text-ivory">
                  <UserCheck className="h-4.5 w-4.5 text-warning" aria-hidden="true" />
                  Human Approval Needed ({pendingApprovalGroups.length})
                </div>
                <span className="text-[11px] text-text-muted">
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
                      className="flex flex-col gap-3 rounded-lg border border-border-subtle bg-surface-primary p-3.5 text-xs sm:flex-row sm:items-start sm:justify-between"
                    >
                      <div className="min-w-0 flex-1 space-y-1">
                        <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-text-muted">
                          <span>{cl.id.slice(0, 8)}</span>
                          <span>·</span>
                          <span>{cl.origin_agent}</span>
                          {claimIds.length > 1 ? (
                            <span className="rounded border border-border-subtle bg-obsidian px-1.5 py-0.5 text-[10px] text-text-secondary">
                              ×{claimIds.length} copies
                            </span>
                          ) : null}
                        </div>
                        <p className="whitespace-pre-wrap text-sm text-ivory">{cl.statement}</p>
                        {latestV ? (
                          <p className="text-[11px] text-text-muted">{latestV.rationale}</p>
                        ) : null}
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleReviewGroup(claimIds, "verified")}
                          className="inline-flex items-center gap-1 rounded-lg border border-success/50 bg-success/15 px-3 py-1.5 text-xs font-semibold text-ivory transition hover:bg-success/25 disabled:opacity-60"
                        >
                          <Check className="h-3.5 w-3.5 text-success" aria-hidden="true" />
                          {busy ? "Saving…" : "Approve"}
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleReviewGroup(claimIds, "rejected")}
                          className="inline-flex items-center gap-1 rounded-lg border border-error/50 bg-error/15 px-3 py-1.5 text-xs font-semibold text-ivory transition hover:bg-error/25 disabled:opacity-60"
                        >
                          <X className="h-3.5 w-3.5 text-error" aria-hidden="true" />
                          Reject
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          ) : null}

          <div className="whitespace-pre-wrap rounded-lg border border-border-strong bg-obsidian p-5 text-sm leading-relaxed text-ivory">
            {latestRun.answer_text}
          </div>
        </section>
      ) : null}

      {latestRun ? (
        <div className="space-y-3">
          <button
            type="button"
            aria-expanded={showVoiceReport}
            onClick={() => setShowVoiceReport((prev) => !prev)}
            className="ag-btn-secondary inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs"
          >
            <Mic className="h-4 w-4 text-gold" aria-hidden="true" />
            <span>
              {showVoiceReport ? t("voice.hideFromWorkspace") : t("voice.openFromWorkspace")}
            </span>
          </button>
          {showVoiceReport ? (
            <VoiceErrorReportPanel
              accessToken={auth.accessToken}
              orgId={auth.selectedOrg.org_id}
              executionId={latestRun.execution_id}
              showHistory={false}
              onRerunComplete={async (newExecId) => {
                if (!auth.accessToken || !auth.selectedOrg) return;
                try {
                  const updated = await getCustomerRunDetail(
                    auth.accessToken,
                    auth.selectedOrg.org_id,
                    newExecId,
                  );
                  setLatestRun(updated);
                  setReviewRevision((prev) => prev + 1);
                  window.setTimeout(() => {
                    answerRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
                  }, 120);
                } catch {
                  navigate(`/my-runs/${newExecId}`);
                }
              }}
            />
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
