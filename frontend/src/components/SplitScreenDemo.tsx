import { Pause, Play, ShieldAlert, ShieldCheck, Sparkles } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { ApiClientError, runSplitScreenDemo } from "../api/client";
import { useAuth } from "../contexts/AuthContext";
import type { RuntimeMode, SplitScreenDemoResponse } from "../types/api";
import { AgentRingLiveView } from "./agentRing/AgentRingLiveView";
import { buildEventsFromLabDemo } from "./agentRing/ringReducer";
import { ModeBadge } from "./ModeBadge";

const STAGES = ["research", "analysis", "verification", "report"] as const;

const NODE_COLORS: Record<string, string> = {
  clean: "border-blue-accent/40 bg-navy-950 text-sky-200",
  tainted: "border-status-tainted bg-status-tainted/25 text-red-100 shadow-lg shadow-red-900/40",
  quarantined:
    "border-status-quarantined bg-status-quarantined/25 text-orange-100 shadow-lg shadow-orange-900/40",
  healed:
    "border-status-healed bg-status-healed/20 text-emerald-100 shadow-lg shadow-emerald-900/30",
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

  const frame = result?.frames[frameIdx] ?? null;
  const ringEvents = useMemo(() => (result ? buildEventsFromLabDemo(result) : []), [result]);
  const isCustomer = auth.selectedOrg?.role === "customer";

  return (
    <section
      aria-label="Real-Life Verification and Self-Healing Demo"
      className="space-y-4 rounded-2xl border border-teal-accent/35 bg-navy-900 p-6 shadow-xl"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="inline-flex items-center gap-2 text-xs font-semibold tracking-wider text-teal-accent uppercase">
            <Sparkles className="h-4 w-4" aria-hidden="true" />
            Live Demo · Real Source Verification &amp; Re-Healing
          </div>
          <h3 className="mt-1 text-xl font-bold text-white">
            Unchecked Agent Draft vs AgentGuard Verify &amp; Re-Heal
          </h3>
          <p className="mt-0.5 text-xs text-slate-400">
            No faults are injected. AgentGuard checks the agent draft against your real source text
            and heals only real mistakes.
          </p>
        </div>
        <ModeBadge mode={result ? (result.mode === "LIVE" ? "LIVE" : "MOCK") : activeMode} />
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        <div>
          <label htmlFor="ss-source" className="block text-[11px] font-medium text-slate-400">
            Trusted Source Text (ground truth document)
          </label>
          <textarea
            id="ss-source"
            rows={2}
            value={sourceText}
            onChange={(e) => setSourceText(e.target.value)}
            className="mt-1 w-full rounded-lg border border-border-subtle bg-navy-950 p-2.5 text-xs text-white focus:border-teal-accent focus:outline-none"
          />
        </div>
        <div>
          <label htmlFor="ss-draft" className="block text-[11px] font-medium text-slate-400">
            Agent Draft Output to Verify (edit to test a real mismatch or clean match)
          </label>
          <textarea
            id="ss-draft"
            rows={2}
            value={agentDraft}
            onChange={(e) => setAgentDraft(e.target.value)}
            className="mt-1 w-full rounded-lg border border-border-subtle bg-navy-950 p-2.5 text-xs text-white focus:border-teal-accent focus:outline-none"
          />
        </div>
      </div>

      <div className="flex flex-wrap items-end gap-3">
        <div>
          <label htmlFor="ss-topo" className="block text-[11px] font-medium text-slate-400">
            Pipeline Layout
          </label>
          <select
            id="ss-topo"
            value={topology}
            onChange={(e) => setTopology(e.target.value as "linear" | "star" | "mesh")}
            className="mt-1 rounded-lg border border-border-subtle bg-navy-950 px-3 py-2 text-xs text-white"
          >
            <option value="linear">Linear</option>
            <option value="star">Star</option>
            <option value="mesh">Mesh</option>
          </select>
        </div>
        <button
          type="button"
          onClick={() => void handleRunDemo()}
          disabled={running || sourceText.trim().length < 5 || agentDraft.trim().length < 5}
          className="rounded-lg bg-teal-accent px-5 py-2 text-xs font-bold text-navy-950 transition hover:bg-teal-300 disabled:opacity-50"
        >
          {running ? "Checking & Healing..." : "Verify & Re-Heal"}
        </button>
        <button
          type="button"
          onClick={() => {
            setSourceText(DEFAULT_SOURCE);
            setAgentDraft(DEFAULT_SOURCE);
          }}
          className="rounded-lg border border-border-subtle bg-navy-950 px-3 py-2 text-xs text-slate-300 hover:border-teal-accent/50"
        >
          Load Clean Draft
        </button>
        <button
          type="button"
          onClick={() => {
            setSourceText(DEFAULT_SOURCE);
            setAgentDraft(DEFAULT_DRAFT);
          }}
          className="rounded-lg border border-border-subtle bg-navy-950 px-3 py-2 text-xs text-slate-300 hover:border-orange-400/50"
        >
          Load Real Mistake Example
        </button>
      </div>

      {error ? <p className="text-xs text-red-300">{error}</p> : null}

      {/* Shared AgentGuard Ring Live View (idle walkthrough or real demo run events) */}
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
            <div className="space-y-3 rounded-xl border border-status-tainted/40 bg-navy-950 p-4">
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-1.5 text-xs font-bold text-red-300 uppercase">
                  <ShieldAlert className="h-4 w-4" aria-hidden="true" />
                  Unprotected (No Verification)
                </span>
                <span className="font-mono text-[11px] text-slate-400">
                  {result.left_latency_ms.toFixed(2)} ms
                </span>
              </div>
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                {STAGES.map((stage) => (
                  <div
                    key={`left-${stage}`}
                    className={`rounded-lg border px-2 py-3 text-center font-mono text-[11px] uppercase transition-all duration-500 ${NODE_COLORS[frame.left_nodes[stage] ?? "clean"]}`}
                  >
                    <div>{stage}</div>
                    <div className="mt-1 text-[9px] opacity-80">
                      {frame.left_nodes[stage] ?? "clean"}
                    </div>
                  </div>
                ))}
              </div>
              <div className="rounded-lg bg-navy-900 p-2.5 text-xs text-slate-200">
                <strong className="text-red-300">Delivered:</strong> {result.agent_draft}
              </div>
            </div>

            {/* RIGHT: AgentGuard */}
            <div className="space-y-3 rounded-xl border border-status-healed/40 bg-navy-950 p-4">
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-1.5 text-xs font-bold text-emerald-300 uppercase">
                  <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                  AgentGuard (Verify &amp; Re-Heal)
                </span>
                <span className="font-mono text-[11px] text-slate-400">
                  {result.right_latency_ms.toFixed(2)} ms
                </span>
              </div>
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                {STAGES.map((stage) => (
                  <div
                    key={`right-${stage}`}
                    className={`rounded-lg border px-2 py-3 text-center font-mono text-[11px] uppercase transition-all duration-500 ${NODE_COLORS[frame.right_nodes[stage] ?? "clean"]}`}
                  >
                    <div>{stage}</div>
                    <div className="mt-1 text-[9px] opacity-80">
                      {frame.right_nodes[stage] ?? "clean"}
                    </div>
                  </div>
                ))}
              </div>
              <div className="rounded-lg bg-navy-900 p-2.5 text-xs text-slate-200">
                <strong
                  className={
                    result.right_detected && !result.right_healed
                      ? "text-amber-300"
                      : "text-emerald-300"
                  }
                >
                  {result.right_detected
                    ? result.right_healed
                      ? "Healed Output:"
                      : "Provisional Output:"
                    : "Verified Output:"}
                </strong>{" "}
                {result.healed_output}
              </div>
            </div>
          </div>

          <div className="space-y-2 rounded-xl border border-border-subtle bg-navy-950 p-4">
            <div className="flex items-center justify-between gap-2 text-xs">
              <span className="font-semibold text-white">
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
                className="inline-flex items-center gap-1 rounded border border-border-subtle bg-navy-900 px-2.5 py-1 text-[11px] text-slate-200"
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
            <p className="text-xs text-slate-300">{frame.description}</p>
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
              className="w-full accent-teal-accent"
            />
          </div>
        </div>
      ) : null}
    </section>
  );
}
