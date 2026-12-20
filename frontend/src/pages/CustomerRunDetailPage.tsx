import {
  ArrowLeft,
  Check,
  CheckCircle2,
  ShieldAlert,
  TriangleAlert,
  UserCheck,
  X,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiClientError, getCustomerRunDetail, reviewCustomerClaim } from "../api/client";
import { RunChatPanel } from "../components/RunChatPanel";
import { EmptyState, ErrorState, LoadingState } from "../components/StatePanel";
import { useAuth } from "../contexts/AuthContext";
import type { CustomerRunDetailResponse } from "../types/api";

export function CustomerRunDetailPage() {
  const { executionId } = useParams<{ executionId: string }>();
  const auth = useAuth();
  const [run, setRun] = useState<CustomerRunDetailResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reviewingClaimId, setReviewingClaimId] = useState<string | null>(null);
  const [reviewError, setReviewError] = useState<string | null>(null);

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
    if (!auth.accessToken || !auth.selectedOrg || !executionId || claimIds.length === 0) return;
    setReviewingClaimId(claimIds[0]);
    setReviewError(null);
    try {
      for (const cid of claimIds) {
        await reviewCustomerClaim(
          auth.accessToken,
          auth.selectedOrg.org_id,
          executionId,
          cid,
          decision,
        );
      }
      await load();
    } catch (err: unknown) {
      setReviewError(
        err instanceof ApiClientError ? err.message : "Could not save your review decision.",
      );
    } finally {
      setReviewingClaimId(null);
    }
  };

  const handleReview = (claimId: string, decision: "verified" | "rejected") =>
    handleReviewGroup([claimId], decision);

  if (!auth.accessToken || !auth.selectedOrg) {
    return (
      <EmptyState
        title="Sign in required"
        description="Sign in to inspect your run details."
        phaseNote="Protected Run"
      />
    );
  }
  if (loading && !run) return <LoadingState label="Loading run provenance..." />;
  if (error) return <ErrorState title="Run lookup failed" message={error} onRetry={load} />;
  if (!run) return null;

  const canReview =
    auth.selectedOrg.role === "customer" ||
    auth.selectedOrg.role === "admin" ||
    auth.selectedOrg.role === "analyst";

  const latestVerifByClaim = new Map<string, CustomerRunDetailResponse["verifications"][number]>();
  for (const v of run.verifications) {
    latestVerifByClaim.set(v.claim_id, v);
  }

  const isTrivialStub = (text: string): boolean => {
    const clean = text.replace(/\s+/g, " ").trim();
    if (clean.length < 12) return true;
    return /^[A-Za-z0-9\s/()&-]+:\s*(?:\d+[.)]?)?$/.test(clean);
  };

  const normalizeClaimKey = (text: string): string =>
    text
      .toLowerCase()
      .replace(/["'`]/g, "")
      .replace(/^[-*•\d.)\s]+/, "")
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
  const isAllVerified = ["clean", "verified", "fixed_and_verified"].includes(run.protection_status);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          to="/my-runs"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-teal-300 hover:underline"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          Back to Past Runs
        </Link>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="rounded-full border border-border-subtle bg-navy-900 px-2.5 py-0.5 text-slate-300">
            {run.complexity} · {run.topology} · {run.mode}
          </span>
        </div>
      </div>

      {isAllVerified ? (
        <div className="flex items-center gap-2.5 rounded-xl border border-status-healed/30 bg-status-healed/10 px-4 py-3 text-sm text-emerald-200">
          <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-400" aria-hidden="true" />
          <span>
            {run.calm_message ??
              `Checked ${run.claims_total} claims against your sources: all verified.`}
          </span>
        </div>
      ) : (
        <div className="flex items-center gap-2.5 rounded-xl border border-status-quarantined/40 bg-status-quarantined/10 px-4 py-3 text-sm text-orange-200">
          <TriangleAlert className="h-5 w-5 shrink-0 text-orange-400" aria-hidden="true" />
          <span>
            {pendingApprovalGroups.length > 0
              ? `${pendingApprovalGroups.length} item(s) need your approval below before treating this output as verified.`
              : `${run.claims_flagged} of ${run.claims_total} claim(s) were rejected or remain unverified.`}
          </span>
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
              Only unique uncertain factual claims appear here — duplicates and headings are
              grouped.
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
                    <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-slate-400">
                      <span>{cl.id.slice(0, 8)}</span>
                      <span>·</span>
                      <span>{cl.origin_agent}</span>
                      {claimIds.length > 1 ? (
                        <span className="rounded bg-navy-850 px-1.5 py-0.5 text-[10px] text-slate-300">
                          ×{claimIds.length} copies
                        </span>
                      ) : null}
                      <span className="rounded bg-status-quarantined/15 px-1.5 py-0.5 text-orange-300 uppercase">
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

      {run.injection_findings.length > 0 ? (
        <div className="rounded-xl border border-red-500/40 bg-red-500/10 p-4 text-xs text-red-200">
          <div className="flex items-center gap-2 font-semibold">
            <ShieldAlert className="h-4 w-4 text-red-400" aria-hidden="true" />
            Untrusted input contained prompt-injection patterns (isolated as data)
          </div>
          <p className="mt-1 text-red-100/80">
            {run.injection_findings.length} finding(s) logged safely to audit records.
          </p>
        </div>
      ) : null}

      <div className="rounded-2xl border border-border-subtle bg-navy-900 p-5">
        <div className="text-xs font-semibold tracking-wider text-slate-400 uppercase">Task</div>
        <p className="mt-1 whitespace-pre-wrap text-sm text-slate-100">{run.task_text}</p>
        <div className="mt-4 text-xs font-semibold tracking-wider text-slate-400 uppercase">
          Result ({run.tokens_used} tokens · {run.latency_ms.toFixed(1)} ms)
        </div>
        <div className="mt-1 whitespace-pre-wrap rounded-xl border border-border-subtle bg-navy-950 p-4 text-sm text-white">
          {run.answer_text}
        </div>
      </div>

      <div className="rounded-2xl border border-border-subtle bg-navy-900 p-5">
        <h2 className="text-sm font-semibold text-white">Agent Execution Plan &amp; Steps</h2>
        <div className="mt-3 space-y-2.5">
          {run.steps.map((st) => (
            <div
              key={st.id}
              className="rounded-xl border border-border-subtle bg-navy-950 p-3 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-teal-300 uppercase">
                  Hop {st.hop_index} · {st.agent_role}
                </span>
                <span className="text-slate-400">
                  {st.status} · {st.latency_ms.toFixed(1)} ms · {st.tokens_used} tok
                </span>
              </div>
              <p className="mt-1.5 whitespace-pre-wrap text-slate-200">{st.preview}</p>
            </div>
          ))}
        </div>
      </div>

      {run.incident ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-xs text-emerald-100">
          <span>
            Incident report available ({run.incident.root_cause_kind} · {run.incident.final_status})
          </span>
          <Link to="/incidents" className="font-semibold text-teal-300 hover:underline">
            View Issues &amp; Fixes
          </Link>
        </div>
      ) : null}

      <div className="rounded-2xl border border-border-subtle bg-navy-900 p-5">
        <h2 className="text-sm font-semibold text-white">
          Claims &amp; Verification ({run.claims.length})
        </h2>
        <div className="mt-3 space-y-2">
          {run.claims.map((cl) => {
            const latest = latestVerifByClaim.get(cl.id);
            const busy = reviewingClaimId === cl.id;
            const humanReviewed = latest?.tier === "human_review";
            return (
              <div
                key={cl.id}
                className="rounded-xl border border-border-subtle bg-navy-950 p-3 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono text-[11px] text-slate-400">
                    {cl.id.slice(0, 8)} · {cl.origin_agent}
                  </span>
                  <div className="flex flex-wrap items-center gap-2">
                    {humanReviewed ? (
                      <span className="rounded bg-blue-accent/15 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300 uppercase">
                        Human reviewed
                      </span>
                    ) : null}
                    <span
                      className={
                        cl.verification_status === "verified"
                          ? "font-semibold text-emerald-300"
                          : cl.verification_status === "rejected"
                            ? "font-semibold text-red-300"
                            : "font-semibold text-orange-300"
                      }
                    >
                      {cl.verification_status}
                    </span>
                  </div>
                </div>
                <p className="mt-1 whitespace-pre-wrap text-slate-100">{cl.statement}</p>
                {latest ? (
                  <p className="mt-1 text-[11px] text-slate-400">{latest.rationale}</p>
                ) : null}
                {canReview && cl.verification_status !== "verified" ? (
                  <div className="mt-2 flex items-center gap-2">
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
      </div>

      <RunChatPanel executionId={run.execution_id} title="Ask AI about this run" />
    </div>
  );
}
