import { Pause, Play, ShieldAlert, ShieldCheck, Sparkles } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { ApiClientError, fetchRecordedDemoRun, runSplitScreenDemo } from "../api/client";
import { useAuth } from "../contexts/AuthContext";
import type { LabFaultKind, RuntimeMode, SplitScreenDemoResponse } from "../types/api";
import { AgentRingLiveView } from "./agentRing/AgentRingLiveView";
import { buildEventsFromLabDemo } from "./agentRing/ringReducer";
import { ModeBadge } from "./ModeBadge";

const STAGES = ["research", "analysis", "verification", "report"] as const;

const NODE_COLORS: Record<string, string> = {
  clean: "border-border-subtle bg-surface-primary text-text-secondary",
  tainted: "border-error/70 bg-error/15 text-ivory",
  quarantined: "border-warning/70 bg-warning/15 text-ivory",
  healed: "border-success/70 bg-success/15 text-ivory",
};

const DEFAULT_SOURCE = "Quarterly revenue reached $12.4 million with 142 enterprise customers.";
const DEFAULT_DRAFT = "Quarterly revenue reached $19.8 million with 142 enterprise customers.";

interface SplitScreenDemoProps {
  defaultMode?: RuntimeMode;
  localOnlyMode?: boolean;
}

export function SplitScreenDemo({
  defaultMode = "MOCK",
  localOnlyMode = false,
}: SplitScreenDemoProps) {
  const auth = useAuth();
  const [topology, setTopology] = useState<"linear" | "star" | "mesh">("linear");
  const [sourceText, setSourceText] = useState(DEFAULT_SOURCE);
  const [agentDraft, setAgentDraft] = useState(DEFAULT_DRAFT);
  const [faultKind, setFaultKind] = useState<LabFaultKind>("none");
  const [targetAgent, setTargetAgent] = useState<
    "research" | "analysis" | "verification" | "report"
  >("analysis");
  const [result, setResult] = useState<SplitScreenDemoResponse | null>(null);
  const [frameIdx, setFrameIdx] = useState(0);
  const [runCounter, setRunCounter] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const activeMode: RuntimeMode = auth.accessToken && auth.selectedOrg ? defaultMode : "MOCK";

  useEffect(() => {
    if (!playing || !result) return;
    const timer = window.setInterval(() => {
      setFrameIdx((prev) => {
        if (prev + 1 >= result.frames.length) {
          setPlaying(false);
          return prev;
        }
        return prev + 1;
      });
    }, 1100);
    return () => window.clearInterval(timer);
  }, [playing, result]);

  const isLabOperator =
    Boolean(auth.accessToken && auth.selectedOrg) &&
    (auth.selectedOrg?.role === "admin" || auth.selectedOrg?.role === "analyst");

  const handleRunDemo = async () => {
    setRunning(true);
    setError(null);
    setPlaying(false);
    try {
      const data = await runSplitScreenDemo(
        {
          topology,
          source_text: sourceText.trim(),
          agent_draft: agentDraft.trim(),
          fault_kind: isLabOperator ? faultKind : "none",
          target_agent: targetAgent,
          seed: 42,
          mode: activeMode,
        },
        auth.accessToken,
        auth.selectedOrg?.org_id ?? null,
      );
      setResult(data);
      setFrameIdx(0);
      setRunCounter((c) => c + 1);
      setPlaying(true);
      if (auth.selectedOrg?.org_id) {
        const orgId = auth.selectedOrg.org_id;
        const { invalidatePrefix } = await import("../lib/swrCache");
        invalidatePrefix(`${orgId}:lab-runs`);
        invalidatePrefix(`${orgId}:overview`);
        invalidatePrefix(`${orgId}:showcase`);
      }
    } catch (err: unknown) {
      setError(
        err instanceof ApiClientError ? err.message : "Failed to run verification & healing demo.",
      );
    } finally {
      setRunning(false);
    }
  };

  const handleReplayRecorded = async () => {
    setRunning(true);
    setError(null);
    setPlaying(false);
    try {
      const data = await fetchRecordedDemoRun();
      setResult(data);
      setFrameIdx(0);
      setRunCounter((c) => c + 1);
      setPlaying(true);
    } catch (err: unknown) {
      setError(err instanceof ApiClientError ? err.message : "Could not load recorded run.");
    } finally {
      setRunning(false);
    }
  };

  const frame = result?.frames[frameIdx] ?? null;
  const ringEvents = useMemo(() => (result ? buildEventsFromLabDemo(result) : []), [result]);
  const isCustomer = auth.selectedOrg?.role === "customer";

  return (
    <section
      aria-label="Real-Life Verification and Self-Healing Demo"
      className="ag-glass space-y-5 rounded-xl p-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <div className="inline-flex items-center gap-2 font-heading text-[10px] font-semibold tracking-[0.14em] text-gold uppercase">
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            Live Demo · Real Source Verification &amp; Re-Healing
          </div>
          <h3 className="font-display text-2xl font-normal tracking-tight text-ivory">
            Unchecked Draft vs AgentGuard Verification
          </h3>
          <p className="text-xs text-text-secondary">
            Runs the real 4-agent pipeline twice — unprotected vs AgentGuard — on identical inputs.
            Seeded mistakes are available to Admin/Analyst Lab operators only.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {result?.recorded_run ? (
            <span className="rounded-full border border-info/55 bg-info/15 px-2.5 py-0.5 font-mono text-[10px] font-semibold text-info uppercase">
              Recorded run
            </span>
          ) : null}
          {result?.simulated_fault_label ? (
            <span className="rounded-full border border-warning/60 bg-warning/15 px-2.5 py-0.5 font-mono text-[10px] font-semibold text-warning uppercase">
              {result.simulated_fault_label}
            </span>
          ) : null}
          <ModeBadge mode={result ? (result.mode === "LIVE" ? "LIVE" : "MOCK") : activeMode} />
        </div>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <label
            htmlFor="ss-source"
            className="block font-heading text-[11px] font-semibold tracking-[0.06em] text-text-secondary uppercase"
          >
            Trusted Source Text (ground truth document)
          </label>
          <textarea
            id="ss-source"
            rows={2}
            value={sourceText}
            onChange={(e) => setSourceText(e.target.value)}
            className="ag-input mt-1.5 w-full rounded-lg p-2.5 text-xs"
          />
        </div>
        <div>
          <label
            htmlFor="ss-draft"
            className="block font-heading text-[11px] font-semibold tracking-[0.06em] text-text-secondary uppercase"
          >
            Agent Draft Output to Verify
          </label>
          <textarea
            id="ss-draft"
            rows={2}
            value={agentDraft}
            onChange={(e) => setAgentDraft(e.target.value)}
            className="ag-input mt-1.5 w-full rounded-lg p-2.5 text-xs"
          />
        </div>
      </div>

      <div className="flex flex-wrap items-end gap-3">
        <div>
          <label
            htmlFor="ss-topo"
            className="block font-heading text-[10px] font-semibold tracking-[0.1em] text-text-muted uppercase"
          >
            Pipeline Layout
          </label>
          <select
            id="ss-topo"
            value={topology}
            onChange={(e) => setTopology(e.target.value as "linear" | "star" | "mesh")}
            className="ag-input mt-1 rounded-lg px-3 py-2 text-xs focus-visible:ring-2 focus-visible:ring-gold focus-visible:outline-none"
          >
            <option value="linear">Linear</option>
            <option value="star">Star</option>
            <option value="mesh">Mesh</option>
          </select>
        </div>
        {isLabOperator ? (
          <>
            <div>
              <label
                htmlFor="ss-fault"
                className="block font-heading text-[10px] font-semibold tracking-[0.1em] text-text-muted uppercase"
              >
                Lab Simulated Mistake
              </label>
              <select
                id="ss-fault"
                value={faultKind}
                onChange={(e) => setFaultKind(e.target.value as LabFaultKind)}
                className="ag-input mt-1 rounded-lg px-3 py-2 text-xs focus-visible:ring-2 focus-visible:ring-gold focus-visible:outline-none"
              >
                <option value="none">None (use draft text)</option>
                <option value="wrong_number">Wrong number</option>
                <option value="wrong_date">Wrong date</option>
                <option value="unsupported_claim">Unsupported claim</option>
                <option value="contradiction">Contradiction</option>
                <option value="hidden_instruction">Hidden instruction in source</option>
              </select>
            </div>
            {faultKind !== "none" && faultKind !== "hidden_instruction" ? (
              <div>
                <label
                  htmlFor="ss-target"
                  className="block font-heading text-[10px] font-semibold tracking-[0.1em] text-text-muted uppercase"
                >
                  Target Agent
                </label>
                <select
                  id="ss-target"
                  value={targetAgent}
                  onChange={(e) =>
                    setTargetAgent(
                      e.target.value as "research" | "analysis" | "verification" | "report",
                    )
                  }
                  className="ag-input mt-1 rounded-lg px-3 py-2 text-xs focus-visible:ring-2 focus-visible:ring-gold focus-visible:outline-none"
                >
                  <option value="research">Research</option>
                  <option value="analysis">Analysis</option>
                  <option value="verification">Verification</option>
                  <option value="report">Report</option>
                </select>
              </div>
            ) : null}
          </>
        ) : null}
        <button
          type="button"
          onClick={() => void handleRunDemo()}
          disabled={running || sourceText.trim().length < 5 || agentDraft.trim().length < 5}
          className="ag-btn-primary rounded-lg px-5 py-2 text-xs disabled:opacity-50"
        >
          {running ? "Checking & Healing…" : "Verify & Re-Heal"}
        </button>
        <button
          type="button"
          onClick={() => void handleReplayRecorded()}
          disabled={running}
          className="ag-btn-secondary rounded-lg px-3.5 py-2 text-xs disabled:opacity-50"
        >
          Replay Recorded Run
        </button>
        <button
          type="button"
          onClick={() => {
            setSourceText(DEFAULT_SOURCE);
            setAgentDraft(DEFAULT_SOURCE);
          }}
          className="ag-btn-secondary rounded-lg px-3.5 py-2 text-xs"
        >
          Load Clean Draft
        </button>
        <button
          type="button"
          onClick={() => void handleReplayRecorded()}
          disabled={running}
          className="ag-btn-secondary rounded-lg px-3.5 py-2 text-xs disabled:opacity-50"
        >
          Replay Recorded Run
        </button>
        <button
          type="button"
          onClick={() => {
            setSourceText(DEFAULT_SOURCE);
            setAgentDraft(DEFAULT_DRAFT);
          }}
          className="ag-btn-secondary rounded-lg px-3.5 py-2 text-xs"
        >
          Load Real Mistake Example
        </button>
      </div>

      {error ? <p className="text-xs text-error">{error}</p> : null}

      {/* Shared AgentGuard Ring Live View */}
      <AgentRingLiveView
        key={`demo-ring-${runCounter}`}
        events={ringEvents}
        topology={topology}
        mode={result ? (result.mode === "LIVE" ? "LIVE" : "MOCK") : activeMode}
        localOnlyMode={localOnlyMode}
        isCustomerRole={isCustomer}
        autoPlay={Boolean(result)}
        title="AgentGuard Ring · Lab Live Demo"
      />

      {result && frame ? (
        <div className="space-y-4">
          <div className="grid gap-4 lg:grid-cols-2">
            {/* LEFT: Unprotected */}
            <div className="space-y-3 rounded-xl border border-error/40 bg-obsidian p-4">
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-1.5 font-heading text-[11px] font-semibold tracking-[0.08em] text-error uppercase">
                  <ShieldAlert className="h-4 w-4" aria-hidden="true" />
                  Unprotected (No Verification)
                </span>
                <span className="font-mono text-[11px] text-text-muted">
                  {result.left_latency_ms.toFixed(2)} ms
                </span>
              </div>
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                {STAGES.map((stage) => (
                  <div
                    key={`left-${stage}`}
                    className={`rounded-lg border px-2 py-3 text-center font-mono text-[11px] uppercase transition-colors duration-300 ${NODE_COLORS[frame.left_nodes[stage] ?? "clean"]}`}
                  >
                    <div>{stage}</div>
                    <div className="mt-1 text-[9px] text-text-muted">
                      {frame.left_nodes[stage] ?? "clean"}
                    </div>
                  </div>
                ))}
              </div>
              <div className="rounded-lg border border-border-subtle bg-obsidian-secondary p-3 text-xs text-text-secondary">
                <strong className="text-error">Delivered:</strong>{" "}
                {result.left_output || result.agent_draft}
                {typeof result.left_tokens_used === "number" ? (
                  <div className="mt-1 font-mono text-[10px] text-text-muted">
                    Tokens: {result.left_tokens_used} · Affected:{" "}
                    {result.left_affected_agents.length > 0
                      ? result.left_affected_agents.join(" → ")
                      : "none"}
                  </div>
                ) : null}
              </div>
            </div>

            {/* RIGHT: AgentGuard */}
            <div className="space-y-3 rounded-xl border border-success/40 bg-obsidian p-4">
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-1.5 font-heading text-[11px] font-semibold tracking-[0.08em] text-success uppercase">
                  <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                  AgentGuard (Verify &amp; Re-Heal)
                </span>
                <span className="font-mono text-[11px] text-text-muted">
                  {result.right_latency_ms.toFixed(2)} ms
                </span>
              </div>
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                {STAGES.map((stage) => (
                  <div
                    key={`right-${stage}`}
                    className={`rounded-lg border px-2 py-3 text-center font-mono text-[11px] uppercase transition-colors duration-300 ${NODE_COLORS[frame.right_nodes[stage] ?? "clean"]}`}
                  >
                    <div>{stage}</div>
                    <div className="mt-1 text-[9px] text-text-muted">
                      {frame.right_nodes[stage] ?? "clean"}
                    </div>
                  </div>
                ))}
              </div>
              <div className="rounded-lg border border-border-subtle bg-obsidian-secondary p-3 text-xs text-text-secondary">
                <strong
                  className={
                    result.right_detected && !result.right_healed ? "text-warning" : "text-success"
                  }
                >
                  {result.right_detected
                    ? result.right_healed
                      ? "Healed Output:"
                      : "Provisional Output:"
                    : "Verified Output:"}
                </strong>{" "}
                {result.healed_output}
                <div className="mt-1 font-mono text-[10px] text-text-muted">
                  Tokens: {result.right_tokens_used ?? 0} · Preserved:{" "}
                  {result.right_preserved_agents.length > 0
                    ? result.right_preserved_agents.join(", ")
                    : "none"}{" "}
                  · Re-run:{" "}
                  {result.right_rerun_agents.length > 0
                    ? result.right_rerun_agents.join(" → ")
                    : "none"}
                </div>
              </div>
            </div>
          </div>

          <div className="space-y-2 rounded-xl border border-border-subtle bg-obsidian p-4">
            <div className="flex items-center justify-between gap-2 text-xs">
              <span className="font-semibold text-ivory">
                Step {frameIdx + 1}/{result.frames.length}: {frame.title}
              </span>
              <button
                type="button"
                onClick={() => {
                  if (frameIdx + 1 >= result.frames.length) {
                    setFrameIdx(0);
                    setPlaying(true);
                  } else {
                    setPlaying((p) => !p);
                  }
                }}
                className="ag-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-[11px]"
              >
                {playing ? (
                  <>
                    <Pause className="h-3 w-3" aria-hidden="true" /> Pause
                  </>
                ) : (
                  <>
                    <Play className="h-3 w-3" aria-hidden="true" /> Replay
                  </>
                )}
              </button>
            </div>
            <p className="text-xs text-text-secondary">{frame.description}</p>
            <input
              type="range"
              aria-label="Replay timeline slider"
              min={0}
              max={Math.max(0, result.frames.length - 1)}
              value={frameIdx}
              onChange={(e) => {
                setPlaying(false);
                setFrameIdx(Number(e.target.value));
              }}
              className="w-full accent-gold"
            />
          </div>
        </div>
      ) : null}
    </section>
  );
}
