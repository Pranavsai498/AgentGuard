import {
  ArrowLeft,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Copy,
  FileText,
  GitBranch,
  Layers,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  TriangleAlert,
  UserCheck,
  X,
  XCircle,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  ApiClientError,
  getCustomerRunDetail,
  resumeCustomerRun,
  reviewCustomerClaim,
} from "../api/client";
import { AgentRingLiveView } from "../components/agentRing/AgentRingLiveView";
import { buildEventsFromCustomerRun } from "../components/agentRing/ringReducer";
import type { RingTopology } from "../components/agentRing/ringTypes";
import { ClaimExplanationPanel } from "../components/ClaimExplanationPanel";
import { RunChatPanel } from "../components/RunChatPanel";
import { SpeakButton } from "../components/SpeakButton";
import { EmptyState, ErrorState, LoadingState } from "../components/StatePanel";
import { VoiceErrorReportPanel } from "../components/VoiceErrorReportPanel";
import { useAuth } from "../contexts/AuthContext";
import { nativeLanguageLabel } from "../lib/speech";
import type { CustomerRunDetailResponse } from "../types/api";

const ROLE_DESCRIPTIONS: Record<string, string> = {
  extractor: "Pulls key facts, numbers, and dates from your sources.",
  research: "Gathers relevant facts directly from attached sources.",
  analysis: "Compares findings and highlights patterns or conflicts.",
  verification: "Cross-checks figures and claims against raw source text.",
  synthesizer: "Combines verified points into a cohesive draft.",
  report: "Formats the final answer clearly for you.",
};

function formatDuration(ms: number): string {
  if (ms >= 1000) return `${(ms / 1000).toFixed(1)} s`;
  return `${ms.toFixed(0)} ms`;
}

function formatRoleLabel(role: string): string {
  return role.replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function formatTierLabel(tier: string): string {
  if (tier === "tier_1") return "Tier 1 · Local Rules & ML";
  if (tier === "tier_2") return "Tier 2 · Independent AI";
  if (tier === "human_review") return "Human Reviewed";
  return tier.replaceAll("_", " ");
}

function statusPillClasses(status: string): string {
  if (status === "verified" || status === "clean" || status === "fixed_and_verified") {
    return "border-success/45 bg-success/10 text-success";
  }
  if (status === "rejected") {
    return "border-error/45 bg-error/10 text-error";
  }
  return "border-warning/45 bg-warning/10 text-warning";
}

function humanProtectionTitle(status: string): string {
  if (status === "clean") return "All Clear";
  if (status === "verified") return "Verified";
  if (status === "fixed_and_verified") return "Fixed & Verified";
  if (status === "provisional") return "Needs Attention";
  return formatRoleLabel(status);
}

function summarizePlainRationale(
  verif: CustomerRunDetailResponse["verifications"][number] | undefined,
): string {
  if (!verif) return "Pending verification.";
  if (verif.tier === "human_review") return verif.rationale;
  const codes = verif.reason_codes || [];
  if (codes.some((c) => c.startsWith("injection:"))) {
    return "Hidden instructions were detected inside untrusted input and isolated as data.";
  }
  if (verif.status === "verified") {
    if (verif.tier === "tier_1") {
      return "Matched your attached source sentence — checked locally with zero LLM calls.";
    }
    return "Confirmed against your raw source evidence by the Tier 2 verifier.";
  }
  if (codes.includes("date_mismatch")) return "This date does not match your report.";
  if (codes.includes("currency_mismatch")) return "This currency does not match your report.";
  if (codes.includes("unit_mismatch")) {
    return "This unit or scale (e.g., B vs M, lakh vs crore) does not match your report.";
  }
  if (codes.includes("metric_mismatch")) {
    return "This figure belongs to a different metric in your report.";
  }
  if (codes.includes("period_mismatch")) {
    return "This figure is from a different period in your report.";
  }
  if (codes.includes("unsupported_entity")) {
    return "No source sentence mentions this named person or product.";
  }
  if (codes.includes("polarity_contradiction") || codes.includes("nli_contradiction")) {
    return "This claim contradicts your report.";
  }
  if (verif.status === "rejected" || verif.numeric_check_passed === false) {
    return "This number does not match your report.";
  }
  if (verif.status === "insufficient_evidence" || codes.includes("missing_evidence_pointer")) {
    return "No source sentence backs this claim.";
  }
  return verif.rationale;
}

function ClaimStatusIcon({ status }: { status: string }) {
  if (status === "verified" || status === "clean" || status === "fixed_and_verified") {
    return <CheckCircle2 className="h-3 w-3 shrink-0" aria-hidden="true" />;
  }
  if (status === "rejected") {
    return <XCircle className="h-3 w-3 shrink-0" aria-hidden="true" />;
  }
  return <TriangleAlert className="h-3 w-3 shrink-0" aria-hidden="true" />;
}

interface CustomerRunDetailPageProps {
  backPath?: string;
}

export function CustomerRunDetailPage({ backPath = "/my-runs" }: CustomerRunDetailPageProps) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { executionId } = useParams<{ executionId: string }>();
  const auth = useAuth();
  const [run, setRun] = useState<CustomerRunDetailResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reviewingClaimId, setReviewingClaimId] = useState<string | null>(null);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [resuming, setResuming] = useState(false);
  const [copiedAnswer, setCopiedAnswer] = useState(false);
  const [expandedSteps, setExpandedSteps] = useState<Record<string, boolean>>({});
  const [expandedClaims, setExpandedClaims] = useState<Record<string, boolean>>({});
  const [showSources, setShowSources] = useState(false);
  const loadReqIdRef = useRef(0);
  const loadAbortRef = useRef<AbortController | null>(null);

  const load = useCallback(async () => {
    if (!auth.accessToken || !auth.selectedOrg || !executionId) return;
    loadAbortRef.current?.abort();
    const controller = new AbortController();
    loadAbortRef.current = controller;
    const reqId = ++loadReqIdRef.current;
    setLoading(true);
    setError(null);
    try {
      const detail = await getCustomerRunDetail(
        auth.accessToken,
        auth.selectedOrg.org_id,
        executionId,
        controller.signal,
      );
      if (reqId !== loadReqIdRef.current) return;
      setRun(detail);
    } catch (err: unknown) {
      if (reqId !== loadReqIdRef.current || controller.signal.aborted) return;
      setError(err instanceof ApiClientError ? err.message : "Could not load run.");
    } finally {
      if (reqId === loadReqIdRef.current) {
        setLoading(false);
      }
    }
  }, [auth.accessToken, auth.selectedOrg, executionId]);

  useEffect(() => {
    void load();
    return () => {
      loadAbortRef.current?.abort();
    };
  }, [load]);

  const handleReviewGroup = async (claimIds: string[], decision: "verified" | "rejected") => {
    if (
      reviewingClaimId !== null ||
      !auth.accessToken ||
      !auth.selectedOrg ||
      !executionId ||
      claimIds.length === 0
    ) {
      return;
    }
    const orgId = auth.selectedOrg.org_id;
    setReviewingClaimId(claimIds[0]);
    setReviewError(null);
    let anySaved = false;
    try {
      for (const cid of claimIds) {
        await reviewCustomerClaim(auth.accessToken, orgId, executionId, cid, decision);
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
        await load();
      }
      setReviewingClaimId(null);
    }
  };

  const handleReview = (claimId: string, decision: "verified" | "rejected") =>
    handleReviewGroup([claimId], decision);

  const handleResumeRun = async () => {
    if (!auth.accessToken || !auth.selectedOrg || !executionId || resuming) return;
    setResuming(true);
    setReviewError(null);
    try {
      setRun(await resumeCustomerRun(auth.accessToken, auth.selectedOrg.org_id, executionId));
    } catch (err: unknown) {
      setReviewError(err instanceof ApiClientError ? err.message : "Could not resume run.");
    } finally {
      setResuming(false);
    }
  };

  const handleCopyAnswer = async () => {
    if (!run) return;
    try {
      await navigator.clipboard.writeText(run.answer_text);
      setCopiedAnswer(true);
      window.setTimeout(() => setCopiedAnswer(false), 1800);
    } catch {
      // Clipboard may be blocked in restricted browser contexts.
    }
  };

  if (!auth.accessToken || !auth.selectedOrg) {
    return (
      <EmptyState
        title="Sign in required"
        description="Sign in to inspect your run details."
        phaseNote="Protected Run"
      />
    );
  }
  if (loading && !run) return <LoadingState label="Loading run details..." />;
  if (error) return <ErrorState title="Run lookup failed" message={error} onRetry={load} />;
  if (!run) return null;

  const currentAccessToken = auth.accessToken;
  const currentOrgId = auth.selectedOrg.org_id;
  const canReview =
    auth.selectedOrg.role === "customer" ||
    auth.selectedOrg.role === "admin" ||
    auth.selectedOrg.role === "analyst";
  const isLabAdmin = auth.selectedOrg.role === "admin" || auth.selectedOrg.role === "analyst";

  const latestVerifByClaim = new Map<string, CustomerRunDetailResponse["verifications"][number]>();
  for (const v of run.verifications) {
    latestVerifByClaim.set(v.claim_id, v);
  }
  const sourceById = new Map<string, CustomerRunDetailResponse["sources"][number]>();
  for (const s of run.sources) {
    sourceById.set(s.id, s);
  }

  const isTrivialStub = (text: string): boolean => {
    const clean = text.replace(/\s+/g, " ").trim();
    if (!clean) return true;
    if (/\d/.test(clean)) return false;
    if (clean.length < 12) return true;
    return /^[A-Za-z\s/()&-]+:\s*$/.test(clean);
  };

  const normalizeClaimKey = (text: string): string =>
    text
      .toLowerCase()
      .replace(/["'`]/g, "")
      .replace(/^(?:[-*•]\s+|\d+[.)]\s+)/, "")
      .replace(/\s+/g, " ")
      .trim();

  const pendingRawClaims = run.claims.filter(
    (cl) =>
      ["needs_review", "insufficient_evidence", "pending"].includes(cl.verification_status) &&
      !isTrivialStub(cl.statement),
  );
  const groupedMap = new Map<
    string,
    {
      representative: CustomerRunDetailResponse["claims"][number];
      claimIds: string[];
    }
  >();
  for (const cl of pendingRawClaims) {
    const key = normalizeClaimKey(cl.statement);
    const existing = groupedMap.get(key);
    if (existing) {
      existing.claimIds.push(cl.id);
    } else {
      groupedMap.set(key, { representative: cl, claimIds: [cl.id] });
    }
  }
  const pendingApprovalGroups = Array.from(groupedMap.values());
  const isAllVerified =
    ["clean", "verified", "fixed_and_verified"].includes(run.protection_status) &&
    run.claims_flagged === 0 &&
    run.claims_total > 0 &&
    run.claims_verified === run.claims_total;
  const ringEvents = buildEventsFromCustomerRun(run);
  const ringTopology: RingTopology =
    run.topology === "star" || run.topology === "mesh" ? run.topology : "linear";
  const ringRoles = run.steps.map((s) => s.agent_role);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          to={backPath}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-gold-soft hover:underline"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          {t("runDetail.backToPastRuns")}
        </Link>
        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          <span className="rounded-full border border-border-subtle bg-obsidian-secondary px-2.5 py-0.5 font-mono text-text-secondary">
            Run {run.execution_id.slice(0, 8)}
          </span>
          <span className="rounded-full border border-border-subtle bg-obsidian-secondary px-2.5 py-0.5 text-text-secondary">
            {formatRoleLabel(run.complexity)} · {formatRoleLabel(run.topology)} ·{" "}
            {formatRoleLabel(run.protection_level)}
          </span>
          <span className="rounded-full border border-border-strong bg-surface-primary px-2.5 py-0.5 font-mono font-semibold text-gold-soft">
            {run.mode}
          </span>
          {run.models_used && run.models_used.length > 0 ? (
            <span className="rounded-full border border-border-subtle bg-obsidian-secondary px-2.5 py-0.5 font-mono text-text-secondary">
              Model: {run.models_used.join(", ")}
              {run.fallback_used ? " (fallback used)" : ""}
            </span>
          ) : null}
        </div>
      </div>

      {run.status === "failed" ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-error/50 bg-error/10 px-5 py-4"
        >
          <div className="flex items-start gap-3">
            <XCircle className="mt-0.5 h-5 w-5 shrink-0 text-error" aria-hidden="true" />
            <div>
              <p className="text-sm font-semibold text-ivory">
                Run stopped at step{" "}
                {typeof run.failed_at_step_order === "number" ? run.failed_at_step_order + 1 : "?"}{" "}
                — not verified
              </p>
              <p className="mt-0.5 text-xs text-text-secondary">
                {run.error_message ?? "Completed steps were saved safely. Resume when ready."}
              </p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <SpeakButton
              language="en"
              text={`Run stopped at step ${typeof run.failed_at_step_order === "number" ? run.failed_at_step_order + 1 : "unknown"} and is not verified. ${run.error_message ?? "Completed steps were saved safely."}`}
            />
            {canReview ? (
              <button
                type="button"
                disabled={resuming}
                onClick={() => void handleResumeRun()}
                className="ag-btn-primary rounded-lg px-4 py-2 text-xs disabled:opacity-60"
              >
                {resuming ? "Resuming…" : "Resume from failed step"}
              </button>
            ) : null}
          </div>
        </div>
      ) : null}

      {isAllVerified ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-success/40 bg-success/10 px-5 py-4">
          <div className="flex items-start gap-3">
            <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-success" aria-hidden="true" />
            <div>
              <p className="text-sm font-semibold text-ivory">
                {run.calm_message ??
                  (run.protection_status === "fixed_and_verified"
                    ? `Issue caught, repaired, and re-verified (${run.claims_verified}/${run.claims_total} claims verified).`
                    : run.claims_verified === run.claims_total
                      ? `Checked ${run.claims_total} claims against your sources: all verified.`
                      : `${run.claims_verified} of ${run.claims_total} claims verified.`)}
              </p>
              <p className="mt-0.5 text-xs text-text-secondary">
                No unsupported facts or unverified numbers remain in this answer.
              </p>
            </div>
          </div>
          {isLabAdmin ? (
            <Link
              to="/provenance-dag"
              className="ag-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs text-gold-soft"
            >
              <GitBranch className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
              Open Claim Map
            </Link>
          ) : null}
        </div>
      ) : run.claims_total === 0 && run.claims_flagged === 0 && run.status === "completed" ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-info/40 bg-info/10 px-5 py-4">
          <div className="flex items-start gap-3">
            <FileText className="mt-0.5 h-5 w-5 shrink-0 text-info" aria-hidden="true" />
            <div>
              <p className="text-sm font-semibold text-ivory">
                {run.calm_message ?? "No verifiable factual claims were extracted from your sources."}
              </p>
              <p className="mt-0.5 text-xs text-text-secondary">
                Inspect the answer and attached sources directly before relying on it.
              </p>
            </div>
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-warning/45 bg-warning/10 px-5 py-4">
          <div className="flex items-start gap-3">
            <TriangleAlert className="mt-0.5 h-5 w-5 shrink-0 text-warning" aria-hidden="true" />
            <div>
              <p className="text-sm font-semibold text-ivory">
                {pendingApprovalGroups.length > 0
                  ? `${pendingApprovalGroups.length} item(s) need your approval before treating this output as verified.`
                  : `${run.claims_flagged} of ${run.claims_total} claim(s) were rejected or remain unverified.`}
              </p>
              <p className="mt-0.5 text-xs text-text-secondary">
                Review flagged items below — AgentGuard never marks uncertain claims as verified
                automatically.
              </p>
            </div>
          </div>
          <SpeakButton
            language="en"
            text={
              pendingApprovalGroups.length > 0
                ? `Warning: ${pendingApprovalGroups.length} item(s) need your approval before treating this output as verified.`
                : `Warning: ${run.claims_flagged} of ${run.claims_total} claims were rejected or remain unverified.`
            }
          />
        </div>
      )}

      {reviewError ? (
        <div
          className="rounded-lg border border-error/45 bg-error/10 px-4 py-3 text-xs text-ivory"
          role="alert"
        >
          {reviewError}
        </div>
      ) : null}

      {pendingApprovalGroups.length > 0 ? (
        <section className="ag-glass rounded-xl border-warning/45 p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <UserCheck className="h-4.5 w-4.5 text-warning" aria-hidden="true" />
              <h2 className="font-heading text-sm font-semibold text-ivory">
                {t("runDetail.humanApprovalNeeded", { count: pendingApprovalGroups.length })}
              </h2>
            </div>
            <span className="text-[11px] text-text-muted">
              Only unique uncertain factual claims appear here — duplicates are grouped.
            </span>
          </div>
          <div className="mt-3.5 space-y-2.5">
            {pendingApprovalGroups.map(({ representative: cl, claimIds }) => {
              const latest = latestVerifByClaim.get(cl.id);
              const busy = reviewingClaimId !== null;
              return (
                <div
                  key={cl.id}
                  className="flex flex-col gap-3 rounded-lg border border-border-subtle bg-obsidian p-3.5 text-xs sm:flex-row sm:items-start sm:justify-between"
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2 text-[11px] text-text-muted">
                      <span className="font-mono">{cl.id.slice(0, 8)}</span>
                      <span>·</span>
                      <span>{formatRoleLabel(cl.origin_agent)}</span>
                      {claimIds.length > 1 ? (
                        <span className="rounded border border-border-subtle bg-surface-primary px-1.5 py-0.5 text-[10px] text-text-secondary">
                          ×{claimIds.length} copies
                        </span>
                      ) : null}
                      <span className="rounded border border-warning/45 bg-warning/10 px-1.5 py-0.5 text-[10px] font-semibold text-warning uppercase">
                        {cl.verification_status.replaceAll("_", " ")}
                      </span>
                    </div>
                    <p className="whitespace-pre-wrap text-sm text-ivory">{cl.statement}</p>
                    {latest ? (
                      <p className="text-[11px] text-text-muted">
                        {latest.reason_codes.length > 0 ? `${latest.reason_codes.join(", ")} — ` : ""}
                        {latest.rationale}
                      </p>
                    ) : null}
                  </div>
                  {canReview ? (
                    <div className="flex shrink-0 items-center gap-2">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleReviewGroup(claimIds, "verified")}
                        className="inline-flex items-center gap-1 rounded-lg border border-success/50 bg-success/15 px-3 py-1.5 text-xs font-semibold text-ivory transition hover:bg-success/25 disabled:opacity-60"
                      >
                        <Check className="h-3.5 w-3.5 text-success" aria-hidden="true" />
                        {busy ? "Saving…" : t("runDetail.approve")}
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleReviewGroup(claimIds, "rejected")}
                        className="inline-flex items-center gap-1 rounded-lg border border-error/50 bg-error/15 px-3 py-1.5 text-xs font-semibold text-ivory transition hover:bg-error/25 disabled:opacity-60"
                      >
                        <X className="h-3.5 w-3.5 text-error" aria-hidden="true" />
                        {t("runDetail.reject")}
                      </button>
                    </div>
                  ) : null}
                </div>
              );
            })}
          </div>
        </section>
      ) : null}

      <AgentRingLiveView
        events={ringEvents}
        topology={ringTopology}
        roles={ringRoles.length > 0 ? ringRoles : undefined}
        mode={run.mode === "LIVE" ? "LIVE" : "MOCK"}
        isCustomerRole={auth.selectedOrg.role === "customer"}
        autoPlay={true}
        title="AgentGuard Ring · Run Replay"
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <div className="ag-panel rounded-xl p-4">
          <div className="flex items-center gap-1.5 ag-metric-label">
            <ShieldCheck className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
            Status
          </div>
          <div className="mt-2">
            <span
              className={`inline-flex rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${statusPillClasses(run.protection_status)}`}
            >
              {humanProtectionTitle(run.protection_status)}
            </span>
          </div>
        </div>
        <div className="ag-panel rounded-xl p-4">
          <div className="flex items-center gap-1.5 ag-metric-label">
            <CheckCircle2 className="h-3.5 w-3.5 text-success" aria-hidden="true" />
            Claims Verified
          </div>
          <p className="mt-1.5 font-heading text-xl font-semibold tabular-nums text-ivory">
            {run.claims_verified}
            <span className="text-sm font-normal text-text-muted"> / {run.claims_total}</span>
          </p>
        </div>
        <div className="ag-panel rounded-xl p-4">
          <div className="flex items-center gap-1.5 ag-metric-label">
            <Clock className="h-3.5 w-3.5 text-info" aria-hidden="true" />
            Total Time
          </div>
          <p className="mt-1.5 font-heading text-xl font-semibold tabular-nums text-ivory">
            {formatDuration(run.latency_ms)}
          </p>
        </div>
        <div className="ag-panel rounded-xl p-4">
          <div className="flex items-center gap-1.5 ag-metric-label">
            <Sparkles className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
            Tokens Used
          </div>
          <p className="mt-1.5 font-heading text-xl font-semibold tabular-nums text-gold-soft">
            {run.tokens_used.toLocaleString()}
          </p>
        </div>
        <div className="ag-panel col-span-2 rounded-xl p-4 lg:col-span-1">
          <div className="flex items-center gap-1.5 ag-metric-label">
            <ShieldAlert className="h-3.5 w-3.5 text-error" aria-hidden="true" />
            Attacks Blocked
          </div>
          <p className="mt-1.5 font-heading text-xl font-semibold tabular-nums text-ivory">
            {run.injection_findings.length}
          </p>
        </div>
      </div>

      <section className="ag-glass rounded-xl p-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-display text-xl font-normal text-ivory">
            {t("runDetail.verifiedAnswer")}
          </h2>
          <div className="flex flex-wrap items-center gap-2">
            <SpeakButton text={run.answer_text} />
            <button
              type="button"
              onClick={() => void handleCopyAnswer()}
              className="ag-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs"
            >
              {copiedAnswer ? (
                <>
                  <Check className="h-3.5 w-3.5 text-success" aria-hidden="true" />
                  {t("runDetail.copied")}
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                  {t("runDetail.copyAnswer")}
                </>
              )}
            </button>
          </div>
        </div>
        <div className="mt-3 whitespace-pre-wrap rounded-lg border border-border-strong bg-obsidian p-4 text-sm leading-relaxed text-ivory">
          {run.answer_text}
        </div>
        <div className="mt-4 border-t border-border-subtle pt-3.5">
          <div className="ag-metric-label">{t("runDetail.yourRequest")}</div>
          <p className="mt-1 whitespace-pre-wrap text-xs leading-relaxed text-text-secondary">
            {run.task_text}
          </p>
        </div>
      </section>

      {run.injection_findings.length > 0 ? (
        <section className="rounded-xl border border-error/45 bg-error/[0.07] p-5 text-xs text-ivory">
          <div className="flex items-start gap-2.5">
            <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-error" aria-hidden="true" />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h2 className="font-heading text-sm font-semibold text-ivory">
                    Hidden Prompt-Injection Attempt Blocked ({run.injection_findings.length})
                  </h2>
                  <p className="mt-0.5 text-xs text-text-secondary">
                    AgentGuard isolated suspicious instructions inside your untrusted input as plain
                    data so they could not alter your answer. Logged safely to Security Log.
                  </p>
                </div>
                <SpeakButton
                  language="en"
                  text={`Warning: ${run.injection_findings.length} hidden prompt-injection attempt blocked and isolated as data.`}
                />
              </div>
              <div className="mt-3 space-y-2">
                {run.injection_findings.map((finding, idx) => {
                  const origin = String(finding.origin ?? "untrusted_input");
                  const styles = Array.isArray(finding.styles)
                    ? finding.styles.map((s) => String(s))
                    : [];
                  const reasons = Array.isArray(finding.reasons)
                    ? finding.reasons.map((r) => String(r))
                    : [];
                  return (
                    <div
                      key={`${origin}-${idx}`}
                      className="rounded-lg border border-error/30 bg-obsidian p-3"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-ivory">Source: {origin}</span>
                        {styles.map((st) => (
                          <span
                            key={st}
                            className="rounded border border-error/40 bg-error/15 px-1.5 py-0.5 font-mono text-[10px] text-ivory"
                          >
                            {st}
                          </span>
                        ))}
                      </div>
                      {reasons.length > 0 ? (
                        <p className="mt-1 text-[11px] text-text-secondary">
                          {reasons.join(" · ")}
                        </p>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </section>
      ) : null}

      {run.incident ? (
        <section
          aria-label="Repair Summary"
          className={`rounded-xl border p-5 text-xs text-ivory ${
            run.incident.final_status === "fixed_and_verified" && isAllVerified
              ? "border-success/40 bg-success/10"
              : "border-warning/45 bg-warning/10"
          }`}
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex items-start gap-2.5">
              {run.incident.final_status === "fixed_and_verified" && isAllVerified ? (
                <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-success" aria-hidden="true" />
              ) : (
                <TriangleAlert
                  className="mt-0.5 h-5 w-5 shrink-0 text-warning"
                  aria-hidden="true"
                />
              )}
              <div className="space-y-1">
                <h2 className="font-heading text-sm font-semibold text-ivory">
                  Mistake found in {formatRoleLabel(run.incident.root_cause_agent)} ·{" "}
                  {humanProtectionTitle(run.incident.final_status)}
                </h2>
                <p className="text-text-secondary">
                  Cause:{" "}
                  <strong className="text-ivory">
                    {run.incident.root_cause_kind.replaceAll("_", " ")}
                  </strong>{" "}
                  · Affected:{" "}
                  <strong className="text-ivory">
                    {run.incident.rerun_steps.length > 0
                      ? run.incident.rerun_steps.map(formatRoleLabel).join(" → ")
                      : formatRoleLabel(run.incident.root_cause_agent)}
                  </strong>{" "}
                  · Preserved:{" "}
                  <strong className="text-ivory">
                    {run.incident.preserved_steps.length > 0
                      ? run.incident.preserved_steps.map(formatRoleLabel).join(", ")
                      : "none"}
                  </strong>
                </p>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <SpeakButton text={run.incident.plain_summary} />
              <Link
                to="/incidents"
                className="rounded-md font-semibold text-gold-soft hover:underline focus-visible:ring-2 focus-visible:ring-gold focus-visible:outline-none"
              >
                View Issues &amp; Fixes →
              </Link>
            </div>
          </div>
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            <div className="rounded-lg border border-error/35 bg-obsidian p-3">
              <div className="font-heading text-[10px] font-semibold tracking-[0.08em] text-error uppercase">
                Before (Original Draft)
              </div>
              <p className="mt-1 whitespace-pre-wrap text-text-secondary line-through">
                {run.incident.before_text}
              </p>
            </div>
            <div className="rounded-lg border border-border-strong bg-obsidian p-3">
              <div
                className={`font-heading text-[10px] font-semibold tracking-[0.08em] uppercase ${
                  run.incident.final_status === "fixed_and_verified" && isAllVerified
                    ? "text-success"
                    : "text-warning"
                }`}
              >
                After (AgentGuard Result)
              </div>
              <p className="mt-1 whitespace-pre-wrap text-ivory">{run.incident.after_text}</p>
            </div>
          </div>
          {canReview && run.incident.root_cause_claim_id ? (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={reviewingClaimId !== null}
                onClick={() => void handleReview(run.incident!.root_cause_claim_id!, "verified")}
                className="inline-flex items-center gap-1 rounded-lg border border-success/50 bg-success/15 px-3 py-1.5 text-xs font-semibold text-ivory transition hover:bg-success/25 focus-visible:ring-2 focus-visible:ring-gold focus-visible:outline-none disabled:opacity-60"
              >
                <Check className="h-3.5 w-3.5 text-success" aria-hidden="true" />
                Accept Repair
              </button>
              <button
                type="button"
                disabled={reviewingClaimId !== null}
                onClick={() => void handleReview(run.incident!.root_cause_claim_id!, "rejected")}
                className="inline-flex items-center gap-1 rounded-lg border border-error/50 bg-error/15 px-3 py-1.5 text-xs font-semibold text-ivory transition hover:bg-error/25 focus-visible:ring-2 focus-visible:ring-gold focus-visible:outline-none disabled:opacity-60"
              >
                <X className="h-3.5 w-3.5 text-error" aria-hidden="true" />
                Reject &amp; Restore Original
              </button>
            </div>
          ) : null}
        </section>
      ) : null}

      <section className="ag-glass rounded-xl p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-gold" aria-hidden="true" />
            <h2 className="font-heading text-sm font-semibold text-ivory">
              {t("runDetail.howSolved", { count: run.steps.length })}
            </h2>
          </div>
          <span className="text-[11px] text-text-muted">
            Click any step to expand its full output
          </span>
        </div>
        <div className="mt-4 space-y-3">
          {run.steps.map((st, idx) => {
            const isOpen = Boolean(expandedSteps[st.id]);
            const fullText = st.text || st.preview;
            const roleDesc = ROLE_DESCRIPTIONS[st.agent_role] ?? "Processed your task safely.";
            return (
              <div
                key={st.id}
                className="rounded-lg border border-border-subtle bg-obsidian p-3.5 text-xs"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="flex items-start gap-2.5">
                    <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md border border-border-strong bg-surface-primary font-mono text-[11px] font-semibold text-gold-soft">
                      {idx + 1}
                    </span>
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-heading text-sm font-semibold text-ivory">
                          {formatRoleLabel(st.agent_role)}
                        </span>
                        <span className="rounded-full border border-success/40 bg-success/10 px-2 py-0.5 text-[10px] font-medium text-success capitalize">
                          {st.status}
                        </span>
                      </div>
                      <p className="mt-0.5 text-[11px] text-text-muted">{roleDesc}</p>
                    </div>
                  </div>
                  <div className="flex items-center gap-3 font-mono text-[11px] text-text-muted">
                    <span>{formatDuration(st.latency_ms)}</span>
                    <span>·</span>
                    <span>{st.tokens_used} tokens</span>
                    {fullText.length > 160 ? (
                      <button
                        type="button"
                        onClick={() =>
                          setExpandedSteps((prev) => ({ ...prev, [st.id]: !prev[st.id] }))
                        }
                        className="inline-flex items-center gap-0.5 font-sans text-gold-soft hover:underline"
                      >
                        {isOpen ? (
                          <>
                            Less <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
                          </>
                        ) : (
                          <>
                            Full <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                          </>
                        )}
                      </button>
                    ) : null}
                  </div>
                </div>
                <p className="mt-2.5 whitespace-pre-wrap rounded-lg border border-border-subtle/70 bg-obsidian-secondary p-3 text-xs leading-relaxed text-text-secondary">
                  {isOpen ? fullText : st.preview}
                </p>
              </div>
            );
          })}
        </div>
      </section>

      <section className="ag-glass rounded-xl p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            {isAllVerified ? (
              <ShieldCheck className="h-4 w-4 text-success" aria-hidden="true" />
            ) : (
              <TriangleAlert className="h-4 w-4 text-warning" aria-hidden="true" />
            )}
            <h2 className="font-heading text-sm font-semibold text-ivory">
              {t("runDetail.factVerification", { count: run.claims.length })}
            </h2>
          </div>
          <span className="text-[11px] text-text-muted">
            Every key claim checked directly against your sources
          </span>
        </div>
        <div className="mt-3.5 space-y-2.5">
          {run.claims.map((cl) => {
            const latest = latestVerifByClaim.get(cl.id);
            const busy = reviewingClaimId !== null;
            const humanReviewed = latest?.tier === "human_review";
            const showTech = Boolean(expandedClaims[cl.id]);
            const sourceLabels = cl.evidence_ids
              .map((eid) => sourceById.get(eid)?.label)
              .filter((lbl): lbl is string => Boolean(lbl));
            return (
              <div
                key={cl.id}
                className="rounded-lg border border-border-subtle bg-obsidian p-4 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase ${statusPillClasses(cl.verification_status)}`}
                    >
                      <ClaimStatusIcon status={cl.verification_status} />
                      {cl.verification_status.replaceAll("_", " ")}
                    </span>
                    <span className="text-[11px] text-text-muted">
                      From {formatRoleLabel(cl.origin_agent)}
                    </span>
                    {cl.detected_language ? (
                      <span className="rounded border border-border-subtle bg-surface-primary px-1.5 py-0.5 text-[10px] text-text-secondary">
                        {t("langBadge.detected", {
                          lang: nativeLanguageLabel(cl.detected_language),
                        })}
                      </span>
                    ) : null}
                    {latest ? (
                      <span className="rounded border border-border-subtle bg-surface-primary px-1.5 py-0.5 text-[10px] text-info">
                        {formatTierLabel(latest.tier)}
                      </span>
                    ) : null}
                    {humanReviewed ? (
                      <span className="rounded border border-info/40 bg-info/10 px-1.5 py-0.5 text-[10px] font-semibold text-info uppercase">
                        {latest?.status === "rejected" ? "Human Rejected" : "Human Approved"}
                      </span>
                    ) : null}
                  </div>
                  <button
                    type="button"
                    onClick={() =>
                      setExpandedClaims((prev) => ({ ...prev, [cl.id]: !prev[cl.id] }))
                    }
                    className="inline-flex items-center gap-0.5 text-[11px] text-text-muted hover:text-gold-soft"
                  >
                    {showTech ? "Hide technical details" : "Technical details"}
                    {showTech ? (
                      <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
                    ) : (
                      <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                    )}
                  </button>
                </div>

                <div className="mt-2.5 grid gap-3 md:grid-cols-2">
                  <div className="rounded-lg border border-border-subtle bg-obsidian-secondary p-3">
                    <div className="font-heading text-[10px] font-semibold tracking-[0.08em] text-text-muted uppercase">
                      Claim ({formatRoleLabel(cl.origin_agent)})
                    </div>
                    <p
                      lang={cl.detected_language || undefined}
                      className="mt-1 whitespace-pre-wrap text-sm font-medium text-ivory"
                    >
                      {cl.statement}
                    </p>
                    {cl.original_statement && cl.original_statement !== cl.statement ? (
                      <p className="mt-1.5 text-[11px] text-error line-through">
                        Before: {cl.original_statement}
                      </p>
                    ) : null}
                  </div>
                  <div className="rounded-lg border border-border-subtle bg-obsidian-secondary p-3">
                    <div className="font-heading text-[10px] font-semibold tracking-[0.08em] text-gold-soft uppercase">
                      Matched Source Sentence
                    </div>
                    <p className="mt-1 whitespace-pre-wrap text-xs leading-relaxed text-text-secondary">
                      {cl.matched_source_sentence ?? "No matching source sentence found."}
                    </p>
                  </div>
                </div>
                <p className="mt-2 text-xs text-text-secondary">
                  {summarizePlainRationale(latest)}
                </p>

                {latest ? (
                  <div className="mt-2.5 flex flex-wrap items-center gap-2 text-[10px]">
                    {latest.numeric_check_passed === true ? (
                      <span className="rounded border border-success/40 bg-success/10 px-1.5 py-0.5 text-success">
                        ✓ Numbers match
                      </span>
                    ) : latest.numeric_check_passed === false ? (
                      <span className="rounded border border-error/40 bg-error/10 px-1.5 py-0.5 text-error">
                        ✗ Number mismatch
                      </span>
                    ) : null}
                    {latest.evidence_anchored ? (
                      <span className="rounded border border-border-strong bg-surface-primary px-1.5 py-0.5 text-gold-soft">
                        ✓ Source linked{sourceLabels.length > 0 ? `: ${sourceLabels[0]}` : ""}
                      </span>
                    ) : (
                      <span className="rounded border border-warning/40 bg-warning/10 px-1.5 py-0.5 text-warning">
                        ! No source linked
                      </span>
                    )}
                    <span className="font-mono text-text-muted">
                      Checked in {formatDuration(latest.latency_ms)}
                    </span>
                  </div>
                ) : null}

                {showTech ? (
                  <div className="mt-2.5 rounded-lg border border-border-subtle bg-obsidian-secondary p-3 font-mono text-[11px] text-text-secondary">
                    <div>Claim ID: {cl.id}</div>
                    {latest ? (
                      <>
                        <div>
                          Verifier: {latest.verifier_model ?? "zero-llm (local CPU rules + ML)"} ·{" "}
                          {latest.latency_ms.toFixed(1)} ms
                        </div>
                        {latest.reason_codes.length > 0 ? (
                          <div>Reason codes: {latest.reason_codes.join(", ")}</div>
                        ) : null}
                        <div className="mt-1 whitespace-pre-wrap font-sans text-text-muted">
                          {latest.rationale}
                        </div>
                      </>
                    ) : null}
                  </div>
                ) : null}

                {canReview &&
                (cl.verification_status !== "verified" || Boolean(cl.original_statement)) ? (
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    {cl.verification_status !== "verified" ? (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleReview(cl.id, "verified")}
                        className="inline-flex items-center gap-1 rounded-md border border-success/45 bg-success/10 px-2.5 py-1 text-[11px] font-semibold text-ivory transition hover:bg-success/20 focus-visible:ring-2 focus-visible:ring-gold focus-visible:outline-none disabled:opacity-60"
                      >
                        <Check className="h-3 w-3 text-success" aria-hidden="true" />
                        Accept
                      </button>
                    ) : null}
                    {cl.verification_status !== "rejected" ? (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleReview(cl.id, "rejected")}
                        className="inline-flex items-center gap-1 rounded-md border border-error/45 bg-error/10 px-2.5 py-1 text-[11px] font-semibold text-ivory transition hover:bg-error/20 focus-visible:ring-2 focus-visible:ring-gold focus-visible:outline-none disabled:opacity-60"
                      >
                        <X className="h-3 w-3 text-error" aria-hidden="true" />
                        {cl.original_statement ? "Reject & Restore" : "Reject"}
                      </button>
                    ) : null}
                  </div>
                ) : null}

                <ClaimExplanationPanel
                  accessToken={currentAccessToken}
                  orgId={currentOrgId}
                  claimId={cl.id}
                />
              </div>
            );
          })}
        </div>
      </section>

      {run.sources.length > 0 ? (
        <section className="ag-glass rounded-xl p-5">
          <button
            type="button"
            onClick={() => setShowSources((prev) => !prev)}
            className="flex w-full items-center justify-between gap-2 text-left"
          >
            <div className="flex items-center gap-2">
              <FileText className="h-4 w-4 text-info" aria-hidden="true" />
              <h2 className="font-heading text-sm font-semibold text-ivory">
                {t("runDetail.sourcesChecked", { count: run.sources.length })}
              </h2>
            </div>
            <span className="inline-flex items-center gap-1 text-xs text-gold-soft">
              {showSources ? "Hide sources" : "Show sources"}
              {showSources ? (
                <ChevronUp className="h-4 w-4" aria-hidden="true" />
              ) : (
                <ChevronDown className="h-4 w-4" aria-hidden="true" />
              )}
            </span>
          </button>
          {showSources ? (
            <div className="mt-3 space-y-2.5">
              {run.sources.map((src) => (
                <div
                  key={src.id}
                  className="rounded-lg border border-border-subtle bg-obsidian p-3 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-ivory">{src.label}</span>
                    <span className="font-mono text-[10px] text-text-muted">
                      {src.source_type} · sha256:{src.raw_payload_sha256.slice(0, 12)}
                    </span>
                  </div>
                  <p className="mt-1.5 max-h-40 overflow-y-auto whitespace-pre-wrap text-[11px] text-text-secondary">
                    {src.snippet}
                  </p>
                </div>
              ))}
            </div>
          ) : null}
        </section>
      ) : null}

      <VoiceErrorReportPanel
        accessToken={auth.accessToken}
        orgId={auth.selectedOrg.org_id}
        executionId={run.execution_id}
        showHistory={false}
        onRerunComplete={(newExecId) => {
          navigate(`/my-runs/${newExecId}`);
        }}
      />

      <RunChatPanel executionId={run.execution_id} title="Ask AI about this run" />
    </div>
  );
}
