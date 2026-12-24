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
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiClientError, getCustomerRunDetail, reviewCustomerClaim } from "../api/client";
import { AgentRingLiveView } from "../components/agentRing/AgentRingLiveView";
import { buildEventsFromCustomerRun } from "../components/agentRing/ringReducer";
import type { RingTopology } from "../components/agentRing/ringTypes";
import { RunChatPanel } from "../components/RunChatPanel";
import { EmptyState, ErrorState, LoadingState } from "../components/StatePanel";
import { useAuth } from "../contexts/AuthContext";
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
    return "border-status-healed/35 bg-status-healed/15 text-emerald-200";
  }
  if (status === "rejected") {
    return "border-status-tainted/40 bg-status-tainted/15 text-red-200";
  }
  return "border-status-quarantined/40 bg-status-quarantined/15 text-orange-200";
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
  if (verif.status === "verified") {
    if (verif.tier === "tier_1") {
      return "Matched your attached source text — numbers, wording, and meaning align (checked locally with zero LLM calls).";
    }
    return "Confirmed against your raw source evidence by the independent Tier 2 verifier.";
  }
  if (verif.status === "rejected") {
    if (verif.numeric_check_passed === false) {
      return "A number in this claim did not match the attached source evidence.";
    }
    return "This claim conflicted with your attached source evidence.";
  }
  return verif.rationale;
}

interface CustomerRunDetailPageProps {
  backPath?: string;
}

export function CustomerRunDetailPage({ backPath = "/my-runs" }: CustomerRunDetailPageProps) {
  const { executionId } = useParams<{ executionId: string }>();
  const auth = useAuth();
  const [run, setRun] = useState<CustomerRunDetailResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reviewingClaimId, setReviewingClaimId] = useState<string | null>(null);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [copiedAnswer, setCopiedAnswer] = useState(false);
  const [expandedSteps, setExpandedSteps] = useState<Record<string, boolean>>({});
  const [expandedClaims, setExpandedClaims] = useState<Record<string, boolean>>({});
  const [showSources, setShowSources] = useState(false);

  const load = useCallback(async () => {
    if (!auth.accessToken || !auth.selectedOrg || !executionId) return;
    setLoading(true);
    setError(null);
    try {
      setRun(await getCustomerRunDetail(auth.accessToken, auth.selectedOrg.org_id, executionId));
    } catch (err: unknown) {
      setError(err instanceof ApiClientError ? err.message : "Could not load run.");
    } finally {
      setLoading(false);
    }
  }, [auth.accessToken, auth.selectedOrg, executionId]);

  useEffect(() => {
    void load();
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
    // Never hide short factual claims that carry numbers, currency, or percentages.
    if (/\d/.test(clean)) return false;
    if (clean.length < 12) return true;
    return /^[A-Za-z\s/()&-]+:\s*$/.test(clean);
  };

  // Strip only bullet/list markers, NEVER bare leading digits like "12%" vs "18%".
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
      {/* Top breadcrumb & quick metadata */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          to={backPath}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-teal-300 hover:underline"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          Back to Past Runs
        </Link>
        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          <span className="rounded-full border border-border-subtle bg-navy-900 px-2.5 py-0.5 font-mono text-slate-300">
            Run {run.execution_id.slice(0, 8)}
          </span>
          <span className="rounded-full border border-border-subtle bg-navy-900 px-2.5 py-0.5 text-slate-300">
            {formatRoleLabel(run.complexity)} · {formatRoleLabel(run.topology)} ·{" "}
            {formatRoleLabel(run.protection_level)}
          </span>
          <span className="rounded-full border border-border-subtle bg-navy-900 px-2.5 py-0.5 font-semibold text-teal-200">
            {run.mode}
          </span>
        </div>
      </div>

      {/* Status verdict banner */}
      {isAllVerified ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-status-healed/35 bg-status-healed/10 px-5 py-4">
          <div className="flex items-start gap-3">
            <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-400" aria-hidden="true" />
            <div>
              <p className="text-sm font-semibold text-emerald-100">
                {run.calm_message ??
                  (run.protection_status === "fixed_and_verified"
                    ? `Issue caught, repaired, and re-verified (${run.claims_verified}/${run.claims_total} claims verified).`
                    : run.claims_verified === run.claims_total
                      ? `Checked ${run.claims_total} claims against your sources: all verified.`
                      : `${run.claims_verified} of ${run.claims_total} claims verified.`)}
              </p>
              <p className="mt-0.5 text-xs text-emerald-200/80">
                No unsupported facts or unverified numbers remain in this answer.
              </p>
            </div>
          </div>
          {isLabAdmin ? (
            <Link
              to="/provenance-dag"
              className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-400/30 bg-navy-950/60 px-3 py-1.5 text-xs font-medium text-emerald-200 hover:border-emerald-300/60"
            >
              <GitBranch className="h-3.5 w-3.5" aria-hidden="true" />
              Open Claim Map
            </Link>
          ) : null}
        </div>
      ) : (
        <div className="flex items-start gap-3 rounded-2xl border border-status-quarantined/45 bg-status-quarantined/10 px-5 py-4">
          <TriangleAlert className="mt-0.5 h-5 w-5 shrink-0 text-orange-400" aria-hidden="true" />
          <div>
            <p className="text-sm font-semibold text-orange-100">
              {pendingApprovalGroups.length > 0
                ? `${pendingApprovalGroups.length} item(s) need your approval before treating this output as verified.`
                : `${run.claims_flagged} of ${run.claims_total} claim(s) were rejected or remain unverified.`}
            </p>
            <p className="mt-0.5 text-xs text-orange-200/80">
              Review flagged items below — AgentGuard never marks uncertain claims as verified
              automatically.
            </p>
          </div>
        </div>
      )}

      {reviewError ? (
        <div
          className="rounded-xl border border-red-500/40 bg-red-500/10 px-4 py-3 text-xs text-red-200"
          role="alert"
        >
          {reviewError}
        </div>
      ) : null}

      {/* Inline Human Approval queue (shown FIRST whenever human review is needed) */}
      {pendingApprovalGroups.length > 0 ? (
        <section className="rounded-2xl border border-status-quarantined/50 bg-navy-900 p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <UserCheck className="h-5 w-5 text-orange-400" aria-hidden="true" />
              <h2 className="text-sm font-semibold text-white">
                Human Approval Needed ({pendingApprovalGroups.length})
              </h2>
            </div>
            <span className="text-[11px] text-orange-200/80">
              Only unique uncertain factual claims appear here — duplicates are grouped.
            </span>
          </div>
          <div className="mt-3 space-y-2.5">
            {pendingApprovalGroups.map(({ representative: cl, claimIds }) => {
              const latest = latestVerifByClaim.get(cl.id);
              const busy = reviewingClaimId === claimIds[0];
              return (
                <div
                  key={cl.id}
                  className="flex flex-col gap-3 rounded-xl border border-border-subtle bg-navy-950 p-3.5 text-xs sm:flex-row sm:items-start sm:justify-between"
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
                      <span className="font-mono">{cl.id.slice(0, 8)}</span>
                      <span>·</span>
                      <span>{formatRoleLabel(cl.origin_agent)}</span>
                      {claimIds.length > 1 ? (
                        <span className="rounded bg-navy-850 px-1.5 py-0.5 text-[10px] text-slate-300">
                          ×{claimIds.length} copies
                        </span>
                      ) : null}
                      <span className="rounded border border-status-quarantined/40 bg-status-quarantined/15 px-1.5 py-0.5 text-[10px] font-semibold text-orange-300 uppercase">
                        {cl.verification_status.replaceAll("_", " ")}
                      </span>
                    </div>
                    <p className="whitespace-pre-wrap text-sm text-slate-100">{cl.statement}</p>
                    {latest ? (
                      <p className="text-[11px] text-slate-400">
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
                  ) : null}
                </div>
              );
            })}
          </div>
        </section>
      ) : null}

      {/* Shared AgentGuard Ring Live / Replay View (strictly from real stored run events) */}
      <AgentRingLiveView
        events={ringEvents}
        topology={ringTopology}
        roles={ringRoles.length > 0 ? ringRoles : undefined}
        mode={run.mode === "LIVE" ? "LIVE" : "MOCK"}
        isCustomerRole={auth.selectedOrg.role === "customer"}
        autoPlay={true}
        title="AgentGuard Ring · Run Replay"
      />

      {/* At-a-glance KPI summary */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <div className="rounded-xl border border-border-subtle bg-navy-900 p-3.5">
          <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
            <ShieldCheck className="h-3.5 w-3.5 text-teal-300" aria-hidden="true" />
            Status
          </div>
          <div className="mt-1.5">
            <span
              className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-semibold ${statusPillClasses(run.protection_status)}`}
            >
              {humanProtectionTitle(run.protection_status)}
            </span>
          </div>
        </div>
        <div className="rounded-xl border border-border-subtle bg-navy-900 p-3.5">
          <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
            Claims Verified
          </div>
          <p className="mt-1 text-lg font-bold text-white">
            {run.claims_verified}
            <span className="text-sm font-normal text-slate-400"> / {run.claims_total}</span>
          </p>
        </div>
        <div className="rounded-xl border border-border-subtle bg-navy-900 p-3.5">
          <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
            <Clock className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" />
            Total Time
          </div>
          <p className="mt-1 text-lg font-bold text-white">{formatDuration(run.latency_ms)}</p>
        </div>
        <div className="rounded-xl border border-border-subtle bg-navy-900 p-3.5">
          <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
            <Sparkles className="h-3.5 w-3.5 text-purple-300" aria-hidden="true" />
            Tokens Used
          </div>
          <p className="mt-1 text-lg font-bold text-white">{run.tokens_used.toLocaleString()}</p>
        </div>
        <div className="col-span-2 rounded-xl border border-border-subtle bg-navy-900 p-3.5 lg:col-span-1">
          <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
            <ShieldAlert className="h-3.5 w-3.5 text-red-400" aria-hidden="true" />
            Attacks Blocked
          </div>
          <p className="mt-1 text-lg font-bold text-white">{run.injection_findings.length}</p>
        </div>
      </div>

      {/* Main Answer & Task Card */}
      <section className="rounded-2xl border border-border-subtle bg-navy-900 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-white">Verified Answer</h2>
          <button
            type="button"
            onClick={() => void handleCopyAnswer()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border-subtle bg-navy-950 px-2.5 py-1 text-[11px] font-medium text-slate-200 transition hover:border-teal-accent/50 hover:text-white"
          >
            {copiedAnswer ? (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                Copied
              </>
            ) : (
              <>
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                Copy Answer
              </>
            )}
          </button>
        </div>
        <div className="mt-2.5 whitespace-pre-wrap rounded-xl border border-teal-accent/25 bg-navy-950 p-4 text-sm leading-relaxed text-white">
          {run.answer_text}
        </div>
        <div className="mt-4 border-t border-border-subtle pt-3">
          <div className="text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
            Your Request
          </div>
          <p className="mt-1 whitespace-pre-wrap text-xs text-slate-200">{run.task_text}</p>
        </div>
      </section>

      {/* Detailed Prompt-Injection Guard Card */}
      {run.injection_findings.length > 0 ? (
        <section className="rounded-2xl border border-red-500/40 bg-red-500/10 p-5 text-xs text-red-100">
          <div className="flex items-start gap-2.5">
            <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-red-400" aria-hidden="true" />
            <div className="min-w-0 flex-1">
              <h2 className="text-sm font-semibold text-red-100">
                Hidden Prompt-Injection Attempt Blocked ({run.injection_findings.length})
              </h2>
              <p className="mt-0.5 text-xs text-red-200/85">
                AgentGuard isolated suspicious instructions inside your untrusted input as plain
                data so they could not alter your answer. Logged safely to Security Log.
              </p>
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
                      className="rounded-xl border border-red-500/30 bg-navy-950/75 p-3"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-red-200">Source: {origin}</span>
                        {styles.map((st) => (
                          <span
                            key={st}
                            className="rounded bg-red-500/20 px-1.5 py-0.5 font-mono text-[10px] text-red-200"
                          >
                            {st}
                          </span>
                        ))}
                      </div>
                      {reasons.length > 0 ? (
                        <p className="mt-1 text-[11px] text-slate-300">{reasons.join(" · ")}</p>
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
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-xs text-emerald-100">
          <span>
            Issue caught and recorded:{" "}
            <strong>{run.incident.root_cause_kind.replaceAll("_", " ")}</strong> (
            {humanProtectionTitle(run.incident.final_status)})
          </span>
          <Link to="/incidents" className="font-semibold text-teal-300 hover:underline">
            View Issues &amp; Fixes →
          </Link>
        </div>
      ) : null}

      {/* Visual Step-by-Step Pipeline Timeline */}
      <section className="rounded-2xl border border-border-subtle bg-navy-900 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Layers className="h-4.5 w-4.5 text-teal-accent" aria-hidden="true" />
            <h2 className="text-sm font-semibold text-white">
              How Your AI Team Solved It ({run.steps.length} steps)
            </h2>
          </div>
          <span className="text-[11px] text-slate-400">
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
                className="rounded-xl border border-border-subtle bg-navy-950 p-3.5 text-xs"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="flex items-start gap-2.5">
                    <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-teal-accent/40 bg-teal-accent/15 text-[11px] font-bold text-teal-200">
                      {idx + 1}
                    </span>
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-semibold text-white">
                          {formatRoleLabel(st.agent_role)}
                        </span>
                        <span className="rounded-full border border-status-healed/30 bg-status-healed/10 px-2 py-0.5 text-[10px] font-medium text-emerald-200 capitalize">
                          {st.status}
                        </span>
                      </div>
                      <p className="mt-0.5 text-[11px] text-slate-400">{roleDesc}</p>
                    </div>
                  </div>
                  <div className="flex items-center gap-3 text-[11px] text-slate-400">
                    <span>{formatDuration(st.latency_ms)}</span>
                    <span>·</span>
                    <span>{st.tokens_used} tokens</span>
                    {fullText.length > 160 ? (
                      <button
                        type="button"
                        onClick={() =>
                          setExpandedSteps((prev) => ({ ...prev, [st.id]: !prev[st.id] }))
                        }
                        className="inline-flex items-center gap-0.5 text-teal-300 hover:underline"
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
                <p className="mt-2.5 whitespace-pre-wrap rounded-lg border border-border-subtle/70 bg-navy-900/70 p-2.5 text-xs text-slate-200">
                  {isOpen ? fullText : st.preview}
                </p>
              </div>
            );
          })}
        </div>
      </section>

      {/* Fact-Check Breakdown */}
      <section className="rounded-2xl border border-border-subtle bg-navy-900 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4.5 w-4.5 text-emerald-400" aria-hidden="true" />
            <h2 className="text-sm font-semibold text-white">
              Fact-by-Fact Verification ({run.claims.length})
            </h2>
          </div>
          <span className="text-[11px] text-slate-400">
            Every key claim checked directly against your sources
          </span>
        </div>
        <div className="mt-3 space-y-2.5">
          {run.claims.map((cl) => {
            const latest = latestVerifByClaim.get(cl.id);
            const busy = reviewingClaimId === cl.id;
            const humanReviewed = latest?.tier === "human_review";
            const showTech = Boolean(expandedClaims[cl.id]);
            const sourceLabels = cl.evidence_ids
              .map((eid) => sourceById.get(eid)?.label)
              .filter((lbl): lbl is string => Boolean(lbl));
            return (
              <div
                key={cl.id}
                className="rounded-xl border border-border-subtle bg-navy-950 p-3.5 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase ${statusPillClasses(cl.verification_status)}`}
                    >
                      {cl.verification_status.replaceAll("_", " ")}
                    </span>
                    <span className="text-[11px] text-slate-400">
                      From {formatRoleLabel(cl.origin_agent)}
                    </span>
                    {latest ? (
                      <span className="rounded bg-navy-900 px-1.5 py-0.5 text-[10px] text-sky-300">
                        {formatTierLabel(latest.tier)}
                      </span>
                    ) : null}
                    {humanReviewed ? (
                      <span className="rounded bg-blue-accent/15 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300 uppercase">
                        {latest?.status === "rejected" ? "Human Rejected" : "Human Approved"}
                      </span>
                    ) : null}
                  </div>
                  <button
                    type="button"
                    onClick={() =>
                      setExpandedClaims((prev) => ({ ...prev, [cl.id]: !prev[cl.id] }))
                    }
                    className="inline-flex items-center gap-0.5 text-[11px] text-slate-400 hover:text-teal-300"
                  >
                    {showTech ? "Hide technical details" : "Technical details"}
                    {showTech ? (
                      <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
                    ) : (
                      <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                    )}
                  </button>
                </div>

                <p className="mt-2 whitespace-pre-wrap text-sm font-medium text-white">
                  {cl.statement}
                </p>
                <p className="mt-1 text-xs text-slate-300">{summarizePlainRationale(latest)}</p>

                {latest ? (
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-[10px]">
                    {latest.numeric_check_passed === true ? (
                      <span className="rounded border border-status-healed/30 bg-status-healed/10 px-1.5 py-0.5 text-emerald-200">
                        ✓ Numbers match
                      </span>
                    ) : latest.numeric_check_passed === false ? (
                      <span className="rounded border border-status-tainted/40 bg-status-tainted/15 px-1.5 py-0.5 text-red-200">
                        ✗ Number mismatch
                      </span>
                    ) : null}
                    {latest.evidence_anchored ? (
                      <span className="rounded border border-teal-accent/30 bg-teal-accent/10 px-1.5 py-0.5 text-teal-200">
                        ✓ Source linked{sourceLabels.length > 0 ? `: ${sourceLabels[0]}` : ""}
                      </span>
                    ) : (
                      <span className="rounded border border-status-quarantined/35 bg-status-quarantined/10 px-1.5 py-0.5 text-orange-200">
                        ! No source linked
                      </span>
                    )}
                    <span className="text-slate-400">
                      Checked in {formatDuration(latest.latency_ms)}
                    </span>
                  </div>
                ) : null}

                {showTech ? (
                  <div className="mt-2.5 rounded-lg border border-border-subtle bg-navy-900 p-2.5 font-mono text-[11px] text-slate-300">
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
                        <div className="mt-1 whitespace-pre-wrap font-sans text-slate-400">
                          {latest.rationale}
                        </div>
                      </>
                    ) : null}
                  </div>
                ) : null}

                {canReview && cl.verification_status !== "verified" ? (
                  <div className="mt-2.5 flex items-center gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleReview(cl.id, "verified")}
                      className="inline-flex items-center gap-1 rounded-md border border-status-healed/40 bg-status-healed/10 px-2.5 py-1 text-[11px] font-semibold text-emerald-200 hover:bg-status-healed/20 disabled:opacity-60"
                    >
                      <Check className="h-3 w-3" aria-hidden="true" />
                      Approve
                    </button>
                    {cl.verification_status !== "rejected" ? (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleReview(cl.id, "rejected")}
                        className="inline-flex items-center gap-1 rounded-md border border-status-tainted/40 bg-status-tainted/10 px-2.5 py-1 text-[11px] font-semibold text-red-200 hover:bg-status-tainted/20 disabled:opacity-60"
                      >
                        <X className="h-3 w-3" aria-hidden="true" />
                        Reject
                      </button>
                    ) : null}
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      </section>

      {/* Collapsible Attached Sources Checked Against */}
      {run.sources.length > 0 ? (
        <section className="rounded-2xl border border-border-subtle bg-navy-900 p-5">
          <button
            type="button"
            onClick={() => setShowSources((prev) => !prev)}
            className="flex w-full items-center justify-between gap-2 text-left"
          >
            <div className="flex items-center gap-2">
              <FileText className="h-4.5 w-4.5 text-sky-400" aria-hidden="true" />
              <h2 className="text-sm font-semibold text-white">
                Sources Checked Against ({run.sources.length})
              </h2>
            </div>
            <span className="inline-flex items-center gap-1 text-xs text-teal-300">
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
                  className="rounded-xl border border-border-subtle bg-navy-950 p-3 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-white">{src.label}</span>
                    <span className="font-mono text-[10px] text-slate-400">
                      {src.source_type} · sha256:{src.raw_payload_sha256.slice(0, 12)}
                    </span>
                  </div>
                  <p className="mt-1.5 max-h-40 overflow-y-auto whitespace-pre-wrap text-[11px] text-slate-300">
                    {src.snippet}
                  </p>
                </div>
              ))}
            </div>
          ) : null}
        </section>
      ) : null}

      <RunChatPanel executionId={run.execution_id} title="Ask AI about this run" />
    </div>
  );
}
