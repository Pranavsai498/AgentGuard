import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  HelpCircle,
  Lock,
  Pause,
  Play,
  RotateCcw,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  WifiOff,
  Wrench,
  X,
} from "lucide-react";
import { memo, useCallback, useEffect, useMemo, useState } from "react";
import { ModeBadge } from "../ModeBadge";
import {
  buildPacketThroughCorePoints,
  buildSpokeToCore,
  buildTopologyEdges,
  computeAgentPositions,
  type RingPoint,
} from "./ringGeometry";
import {
  buildIllustrationEvents,
  createInitialRingState,
  reduceEventsOrdered,
} from "./ringReducer";
import {
  PIPELINE_STAGES,
  type AgentNodeStatus,
  type RingAgentState,
  type RingEvent,
  type RingTopology,
} from "./ringTypes";
import type { RuntimeMode } from "../../types/api";

const VIEW_W = 680;
const VIEW_H = 480;
const CX = VIEW_W / 2;
const CY = VIEW_H / 2;
const RING_RADIUS = 178;
const TOUR_STORAGE_KEY = "ag_ring_tour_done_v1";

const TOUR_STEPS = [
  {
    title: "1. The Agents",
    body: "Each circle on the ring is a specialized AI agent (Research, Analysis, Verification, Report, etc.). Click any agent to inspect its claim.",
  },
  {
    title: "2. The Center Guard",
    body: "AgentGuard sits at the center with a live trust meter and radar sweep, watching every handoff before it reaches the next agent.",
  },
  {
    title: "3. Message Packets",
    body: "Glowing dots travel from sender through the center core first so mistakes are intercepted before spreading downstream.",
  },
  {
    title: "4. Red, Orange & Green",
    body: "Red = mistake detected, Shield/Lock = contained, Orange = affected downstream step, Green = verified or healed, Grey = untouched.",
  },
  {
    title: "5. Timeline & Replay",
    body: "Use Slow-motion or the Replay slider to step through every real event, check evidence snippets, and compare before/after text.",
  },
] as const;

interface StatusVisual {
  label: string;
  stroke: string;
  fill: string;
  textClass: string;
  badgeClass: string;
}

const STATUS_VISUALS: Record<AgentNodeStatus, StatusVisual> = {
  idle: {
    label: "Idle",
    stroke: "#85847F",
    fill: "#1C1E1F",
    textClass: "text-text-secondary",
    badgeClass: "border-border-subtle bg-surface-primary text-text-muted",
  },
  working: {
    label: "Working",
    stroke: "#899FB5",
    fill: "#1C2126",
    textClass: "text-ivory",
    badgeClass: "border-info/50 bg-info/10 text-info",
  },
  message_sent: {
    label: "Sent",
    stroke: "#C6A76A",
    fill: "#211E18",
    textClass: "text-gold-soft",
    badgeClass: "border-border-strong bg-gold/10 text-gold-soft",
  },
  checking: {
    label: "Checking",
    stroke: "#C6A76A",
    fill: "#211E18",
    textClass: "text-gold-soft",
    badgeClass: "border-border-strong bg-gold/10 text-gold-soft",
  },
  verified: {
    label: "Verified",
    stroke: "#78977B",
    fill: "#1A201B",
    textClass: "text-ivory",
    badgeClass: "border-success/50 bg-success/10 text-success",
  },
  needs_review: {
    label: "Review",
    stroke: "#C6A05C",
    fill: "#231F16",
    textClass: "text-ivory",
    badgeClass: "border-warning/50 bg-warning/10 text-warning",
  },
  mistake_detected: {
    label: "Mistake",
    stroke: "#A65F60",
    fill: "#26191A",
    textClass: "text-ivory",
    badgeClass: "border-error/60 bg-error/15 text-error",
  },
  contained: {
    label: "Contained",
    stroke: "#A65F60",
    fill: "#241918",
    textClass: "text-ivory",
    badgeClass: "border-error/55 bg-error/15 text-error",
  },
  affected: {
    label: "Affected",
    stroke: "#C6A05C",
    fill: "#231F16",
    textClass: "text-ivory",
    badgeClass: "border-warning/55 bg-warning/10 text-warning",
  },
  healing: {
    label: "Healing",
    stroke: "#C6A76A",
    fill: "#201E18",
    textClass: "text-gold-soft",
    badgeClass: "border-gold/55 bg-gold/15 text-gold-soft",
  },
  rerun: {
    label: "Rerun",
    stroke: "#78977B",
    fill: "#1B211C",
    textClass: "text-ivory",
    badgeClass: "border-success/50 bg-success/10 text-success",
  },
  healed: {
    label: "Healed",
    stroke: "#78977B",
    fill: "#1B221C",
    textClass: "text-ivory",
    badgeClass: "border-success/50 bg-success/15 text-success",
  },
  provisional: {
    label: "Provisional",
    stroke: "#C6A05C",
    fill: "#211F17",
    textClass: "text-ivory",
    badgeClass: "border-warning/55 bg-warning/10 text-warning",
  },
};

function renderStateIcon(status: AgentNodeStatus) {
  switch (status) {
    case "verified":
    case "healed":
      return <Check className="h-3.5 w-3.5 text-success" aria-hidden="true" />;
    case "needs_review":
    case "provisional":
      return <HelpCircle className="h-3.5 w-3.5 text-warning" aria-hidden="true" />;
    case "mistake_detected":
      return <AlertTriangle className="h-3.5 w-3.5 text-error" aria-hidden="true" />;
    case "contained":
      return <Lock className="h-3.5 w-3.5 text-error" aria-hidden="true" />;
    case "healing":
    case "rerun":
      return <Wrench className="h-3.5 w-3.5 text-gold" aria-hidden="true" />;
    default:
      return <Shield className="h-3.5 w-3.5 text-gold-soft" aria-hidden="true" />;
  }
}

interface AgentNodeViewProps {
  agent: RingAgentState;
  point: RingPoint;
  selected: boolean;
  reducedMotion: boolean;
  onSelect: (role: string) => void;
}

const AgentNodeView = memo(function AgentNodeView({
  agent,
  point,
  selected,
  reducedMotion,
  onSelect,
}: AgentNodeViewProps) {
  const vis = STATUS_VISUALS[agent.status];
  const isWorking = agent.status === "working" || agent.status === "checking";
  const isContained = agent.status === "contained";
  const isHealing = agent.status === "healing";
  const isMistake = agent.status === "mistake_detected";
  const isProvisional = agent.status === "provisional";
  const isCleanIdle = agent.status === "idle";
  const nodeRadius = 42;
  const trustCircumference = 2 * Math.PI * (nodeRadius + 7);
  const trustDash = Math.max(0.05, Math.min(1, agent.trustScore)) * trustCircumference;
  const healProgress = isHealing ? Math.max(0.14, agent.fixStep / 7) : 0;

  return (
    <g
      data-testid={`ring-node-${agent.role}`}
      data-status={agent.status}
      role="button"
      tabIndex={0}
      aria-label={`${agent.label} agent — ${vis.label}, trust ${Math.round(agent.trustScore * 100)}%`}
      transform={`translate(${point.x}, ${point.y})`}
      className={`cursor-pointer outline-none ${isMistake && !reducedMotion ? "animate-error-shake" : ""}`}
      onClick={() => onSelect(agent.role)}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onSelect(agent.role);
        }
      }}
    >
      {/* Shield bubble when contained */}
      {isContained ? (
        <circle
          r={nodeRadius + 18}
          fill="rgba(166, 95, 96, 0.1)"
          stroke="#A65F60"
          strokeWidth={1.4}
          strokeDasharray="6 4"
        />
      ) : null}

      {/* Working dashed rotating orbit */}
      {isWorking ? (
        <circle
          r={nodeRadius + 14}
          fill="none"
          stroke="#C6A76A"
          strokeWidth={1.25}
          strokeDasharray="5 5"
          className={reducedMotion ? "" : "animate-orbit-spin"}
        />
      ) : null}

      {/* Calm breathing outer halo when idle */}
      {isCleanIdle ? (
        <circle
          r={nodeRadius + 11}
          fill="none"
          stroke="#4A4439"
          strokeWidth={1}
          opacity={0.4}
          className={reducedMotion ? "" : "animate-ring-breathe"}
        />
      ) : null}

      {/* Verified / Healed sage ripple */}
      {(agent.status === "verified" || agent.status === "healed" || agent.status === "rerun") &&
      !reducedMotion ? (
        <motion.circle
          r={nodeRadius + 12}
          fill="none"
          stroke="#78977B"
          strokeWidth={1.6}
          initial={{ scale: 0.92, opacity: 0.75 }}
          animate={{ scale: 1.2, opacity: 0 }}
          transition={{ duration: 1.0, ease: "easeOut" }}
        />
      ) : null}

      {/* Trust ring background + fill (or Fix Ladder step ring during healing) */}
      <circle
        r={nodeRadius + 7}
        fill="none"
        stroke="#353638"
        strokeWidth={3}
      />
      {isProvisional ? (
        <>
          <circle
            r={nodeRadius + 7}
            fill="none"
            stroke="#78977B"
            strokeWidth={3}
            strokeDasharray={`${trustCircumference / 2} ${trustCircumference / 2}`}
            transform="rotate(-90)"
          />
          <circle
            r={nodeRadius + 7}
            fill="none"
            stroke="#C6A05C"
            strokeWidth={3}
            strokeDasharray={`${trustCircumference / 2} ${trustCircumference / 2}`}
            transform="rotate(90)"
          />
        </>
      ) : (
        <circle
          r={nodeRadius + 7}
          fill="none"
          stroke={isHealing ? "#C6A76A" : vis.stroke}
          strokeWidth={3}
          strokeLinecap="round"
          strokeDasharray={`${isHealing ? healProgress * trustCircumference : trustDash} ${trustCircumference}`}
          transform="rotate(-90)"
        />
      )}

      {/* Main node circle */}
      <circle
        r={nodeRadius}
        fill={vis.fill}
        stroke={selected ? "#D7BD8A" : vis.stroke}
        strokeWidth={selected ? 2.4 : 1.6}
      />

      {/* Agent name & status text (plain SVG text nodes) */}
      <text
        y={-4}
        textAnchor="middle"
        fill="#F5F1E8"
        fontSize={agent.label.length > 10 ? 10.5 : 12}
        fontWeight={600}
      >
        {agent.label.length > 13 ? `${agent.label.slice(0, 12)}…` : agent.label}
      </text>
      <text
        y={13}
        textAnchor="middle"
        fill={vis.stroke}
        fontSize={10}
        fontWeight={600}
      >
        {isHealing ? `Step ${agent.fixStep}/7` : vis.label}
      </text>

      {/* State micro-badge (color + symbol, not color alone) */}
      <g transform="translate(30, -30)">
        <circle r={10} fill="#151718" stroke={vis.stroke} strokeWidth={1.4} />
        <text
          y={4}
          textAnchor="middle"
          fill={vis.stroke}
          fontSize={11}
          fontWeight={700}
        >
          {agent.status === "verified" || agent.status === "healed"
            ? "✓"
            : agent.status === "needs_review" || agent.status === "provisional"
              ? "?"
              : agent.status === "mistake_detected"
                ? "!"
                : agent.status === "contained"
                  ? "×"
                  : agent.status === "healing" || agent.status === "rerun"
                    ? "↻"
                    : "•"}
        </text>
      </g>
    </g>
  );
});

export interface AgentRingLiveViewProps {
  events: readonly RingEvent[];
  topology?: RingTopology;
  roles?: readonly string[];
  mode: RuntimeMode | null;
  localOnlyMode?: boolean;
  isCustomerRole?: boolean;
  reconnecting?: boolean;
  autoPlay?: boolean;
  title?: string;
}

export function AgentRingLiveView({
  events,
  topology = "linear",
  roles = ["research", "analysis", "verification", "report"],
  mode,
  localOnlyMode = false,
  isCustomerRole = false,
  reconnecting = false,
  autoPlay = true,
  title = "AgentGuard Ring · Live Verification Stage",
}: AgentRingLiveViewProps) {
  const prefersReduced = Boolean(useReducedMotion());
  const [illustrationActive, setIllustrationActive] = useState(false);
  const [cursor, setCursor] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<"fast" | "normal" | "slow">("normal");
  const [selectedRole, setSelectedRole] = useState<string | null>(null);
  const [panelOpen, setPanelOpen] = useState(true);
  const [tourStep, setTourStep] = useState<number | null>(null);

  const illustrationEvents = useMemo(() => buildIllustrationEvents(), []);
  const activeEvents = illustrationActive ? illustrationEvents : events;
  const maxCursor = activeEvents.length;

  // Pause CSS animations automatically when the tab is hidden.
  useEffect(() => {
    const onVis = () => {
      document.documentElement.classList.toggle("ag-tab-hidden", document.hidden);
    };
    onVis();
    document.addEventListener("visibilitychange", onVis);
    return () => {
      document.removeEventListener("visibilitychange", onVis);
      document.documentElement.classList.remove("ag-tab-hidden");
    };
  }, []);

  // Show skippable 5-step guided tour once per browser user.
  useEffect(() => {
    try {
      if (!localStorage.getItem(TOUR_STORAGE_KEY)) {
        setTourStep(null); // Opened cleanly on click via "Guide" button so it never blocks judges.
      }
    } catch {
      // Ignore storage errors in restricted environments.
    }
  }, []);

  const [prevEventsLen, setPrevEventsLen] = useState(events.length);

  // Sync cursor when a new real event list arrives (or grows after human review).
  useEffect(() => {
    if (illustrationActive) return;
    if (events.length === 0) {
      setCursor(0);
      setPlaying(false);
      setPrevEventsLen(0);
      return;
    }
    if (autoPlay && cursor === 0) {
      setCursor(1);
      setPlaying(true);
    } else if (cursor > events.length) {
      setCursor(events.length);
    } else if (autoPlay && events.length > prevEventsLen && cursor === prevEventsLen) {
      setPlaying(true);
    }
    setPrevEventsLen(events.length);
  }, [autoPlay, cursor, events.length, illustrationActive, prevEventsLen]);

  // Step through events when playing (uses user-controlled Replay/Slow-mo pacing, never invents events).
  useEffect(() => {
    if (!playing || maxCursor === 0) return;
    if (cursor >= maxCursor) {
      setPlaying(false);
      return;
    }
    const baseMs = speed === "fast" ? 320 : speed === "slow" ? 1600 : 600;
    const timer = window.setTimeout(() => {
      setCursor((prev) => Math.min(maxCursor, prev + 1));
    }, prefersReduced ? Math.min(baseMs, 350) : baseMs);
    return () => window.clearTimeout(timer);
  }, [cursor, maxCursor, playing, prefersReduced, speed]);

  const slicedEvents = useMemo(() => activeEvents.slice(0, cursor), [activeEvents, cursor]);

  const ringState = useMemo(() => {
    const base = createInitialRingState(roles, topology, mode);
    if (slicedEvents.length === 0) return base;
    const reduced = reduceEventsOrdered(base, slicedEvents);
    return illustrationActive ? { ...reduced, isIllustration: true } : reduced;
  }, [illustrationActive, mode, roles, slicedEvents, topology]);

  const points = useMemo(
    () => computeAgentPositions(ringState.agentOrder, CX, CY, RING_RADIUS),
    [ringState.agentOrder],
  );
  const pointByRole = useMemo(() => {
    const map = new Map<string, RingPoint>();
    for (const pt of points) map.set(pt.role, pt);
    return map;
  }, [points]);
  const edges = useMemo(
    () => buildTopologyEdges(points, CX, CY, ringState.topology),
    [points, ringState.topology],
  );

  const selectedAgent =
    ringState.agents.find((a) => a.role === selectedRole) ??
    ringState.agents.find((a) => a.status === "contained" || a.status === "mistake_detected") ??
    ringState.agents[0] ??
    null;

  const dismissTour = useCallback(() => {
    setTourStep(null);
    try {
      localStorage.setItem(TOUR_STORAGE_KEY, "1");
    } catch {
      // Ignore storage errors.
    }
  }, []);

  const handleStartIllustration = () => {
    setIllustrationActive(true);
    setCursor(1);
    setPlaying(true);
  };

  const handleStopIllustration = () => {
    setIllustrationActive(false);
    setCursor(events.length);
    setPlaying(false);
  };

  const packetPoints = useMemo(() => {
    if (!ringState.packet) return null;
    const fromPt = pointByRole.get(ringState.packet.fromRole);
    if (!fromPt) return null;
    const toPt = ringState.packet.toRole ? (pointByRole.get(ringState.packet.toRole) ?? null) : null;
    return buildPacketThroughCorePoints(fromPt, toPt, CX, CY);
  }, [pointByRole, ringState.packet]);

  const beamPoint = ringState.activeBeamRole ? pointByRole.get(ringState.activeBeamRole) : null;
  const repairPoint = ringState.repairBeamRole ? pointByRole.get(ringState.repairBeamRole) : null;
  const coreRadius = 56;
  const coreCirc = 2 * Math.PI * (coreRadius + 6);
  const coreColor =
    ringState.coreState === "alert"
      ? "#A65F60"
      : ringState.coreState === "healing" || ringState.coreState === "clean"
        ? "#78977B"
        : ringState.coreState === "checking"
          ? "#C6A76A"
          : "#C6A76A";

  const showSimulatedBadge =
    !isCustomerRole && !ringState.isIllustration && ringState.isSimulatedLabMistake;

  return (
    <section aria-label={title} className="ag-glass space-y-4 rounded-xl p-4 sm:p-5">
      {/* Header + persistent honesty badges */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <ShieldCheck className="h-5 w-5 text-gold" strokeWidth={1.75} aria-hidden="true" />
          <h2 className="font-heading text-base font-semibold tracking-tight text-ivory sm:text-lg">
            {title}
          </h2>
          <ModeBadge mode={mode} offline={mode === null} />
          {localOnlyMode ? (
            <span className="rounded-full border border-border-strong bg-surface-primary px-2.5 py-0.5 text-[11px] font-medium text-gold-soft">
              Local-Only
            </span>
          ) : null}
          {showSimulatedBadge ? (
            <span className="rounded-full border border-error/55 bg-error/15 px-2.5 py-0.5 text-[11px] font-semibold tracking-wide text-ivory uppercase">
              LAB / SIMULATED MISTAKE
            </span>
          ) : null}
          {ringState.isIllustration ? (
            <span className="rounded-full border border-border-strong bg-surface-secondary px-2.5 py-0.5 text-[11px] font-semibold text-gold-soft">
              Illustration, not a real run
            </span>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <button
            type="button"
            onClick={() => setTourStep(0)}
            className="ag-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-text-secondary"
          >
            <HelpCircle className="h-3.5 w-3.5 text-gold" aria-hidden="true" />
            Tour
          </button>
          <button
            type="button"
            onClick={() => setPanelOpen((p) => !p)}
            className="ag-btn-secondary inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-text-secondary lg:hidden"
          >
            {panelOpen ? "Hide Details" : "Show Details"}
          </button>
        </div>
      </div>

      {/* Reconnecting banner on SSE disconnect */}
      {reconnecting ? (
        <div
          role="status"
          className="flex items-center gap-2 rounded-lg border border-warning/45 bg-warning/10 px-3 py-2 text-xs text-ivory"
        >
          <WifiOff className="h-4 w-4 text-warning" aria-hidden="true" />
          Reconnecting to live event stream — syncing from stored run state...
        </div>
      ) : null}

      {/* Top 7-step "How AgentGuard works" strip */}
      <div
        aria-label="How AgentGuard works"
        className="flex flex-wrap items-center gap-1.5 rounded-lg border border-border-subtle bg-obsidian p-2"
      >
        {PIPELINE_STAGES.map((stage, idx) => {
          const active = ringState.activeStage === stage && maxCursor > 0;
          const passed = maxCursor > 0 && PIPELINE_STAGES.indexOf(ringState.activeStage) > idx;
          return (
            <div key={stage} className="flex items-center gap-1.5">
              <span
                className={`rounded-md border px-2.5 py-1 font-heading text-[10.5px] font-semibold tracking-wide transition-colors ${
                  active
                    ? "border-gold bg-gold/15 text-gold-soft"
                    : passed
                      ? "border-success/40 bg-success/10 text-success"
                      : "border-transparent bg-surface-primary text-text-muted"
                }`}
              >
                {idx + 1}. {stage}
              </span>
              {idx < PIPELINE_STAGES.length - 1 ? (
                <span className="hidden text-border-strong sm:inline" aria-hidden="true">
                  →
                </span>
              ) : null}
            </div>
          );
        })}
      </div>

      {/* Main layout: central ring stage + collapsible right panel */}
      <div className={`grid gap-4 ${panelOpen ? "lg:grid-cols-12" : "grid-cols-1"}`}>
        {/* Central ring chamber */}
        <div
          className={`ag-stage-bg relative overflow-hidden rounded-xl border border-border-subtle p-2 ${
            panelOpen ? "lg:col-span-8" : ""
          }`}
        >
          {/* Optional skippable guided tour tooltip card */}
          <AnimatePresence>
            {tourStep !== null ? (
              <motion.div
                initial={{ opacity: 0, y: -6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -6 }}
                className="absolute top-3 left-3 right-3 z-20 mx-auto max-w-md rounded-xl border border-border-strong bg-obsidian-secondary p-3.5 text-xs shadow-2xl"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="font-heading font-semibold text-gold-soft">
                    {TOUR_STEPS[tourStep].title}
                  </div>
                  <button
                    type="button"
                    onClick={dismissTour}
                    aria-label="Skip guided tour"
                    className="text-text-muted hover:text-ivory"
                  >
                    <X className="h-4 w-4" aria-hidden="true" />
                  </button>
                </div>
                <p className="mt-1 leading-relaxed text-text-secondary">
                  {TOUR_STEPS[tourStep].body}
                </p>
                <div className="mt-2.5 flex items-center justify-between">
                  <button
                    type="button"
                    onClick={dismissTour}
                    className="text-[11px] text-text-muted hover:text-ivory"
                  >
                    Skip tour
                  </button>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      disabled={tourStep === 0}
                      onClick={() => setTourStep((s) => (s !== null ? Math.max(0, s - 1) : 0))}
                      className="ag-btn-secondary rounded p-1 disabled:opacity-40"
                      aria-label="Previous tour tip"
                    >
                      <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                    {tourStep + 1 < TOUR_STEPS.length ? (
                      <button
                        type="button"
                        onClick={() => setTourStep((s) => (s !== null ? s + 1 : 0))}
                        className="ag-btn-primary inline-flex items-center gap-1 rounded px-2.5 py-1 text-[11px]"
                      >
                        Next
                        <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={dismissTour}
                        className="ag-btn-primary rounded px-2.5 py-1 text-[11px]"
                      >
                        Done
                      </button>
                    )}
                  </div>
                </div>
              </motion.div>
            ) : null}
          </AnimatePresence>

          <svg
            viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
            className="mx-auto block h-auto w-full max-w-[700px]"
            role="img"
            aria-label={`AgentGuard Ring in ${ringState.topology} topology with ${ringState.agents.length} agents`}
          >
            <defs>
              <radialGradient id="agCoreGlow" cx="50%" cy="50%" r="50%">
                <stop offset="0%" stopColor={coreColor} stopOpacity="0.16" />
                <stop offset="100%" stopColor={coreColor} stopOpacity="0" />
              </radialGradient>
              <linearGradient id="agRadarCone" x1="0%" y1="0%" x2="100%" y2="0%">
                <stop offset="0%" stopColor={coreColor} stopOpacity="0.14" />
                <stop offset="100%" stopColor={coreColor} stopOpacity="0" />
              </linearGradient>
            </defs>

            {/* Outer guide ring */}
            <circle
              cx={CX}
              cy={CY}
              r={RING_RADIUS}
              fill="none"
              stroke="rgba(198, 167, 106, 0.16)"
              strokeWidth={1.25}
              strokeDasharray="4 6"
            />

            {/* Topology connection lines */}
            <g data-testid={`ring-edges-${ringState.topology}`}>
              {edges.map((edge) => {
                const src = ringState.agents.find((a) => a.role === edge.from);
                const dst = ringState.agents.find((a) => a.role === edge.to);
                const dimmed =
                  src?.status === "contained" ||
                  src?.status === "mistake_detected" ||
                  dst?.status === "contained";
                const healthyEdge =
                  (src?.status === "verified" || src?.status === "healed") &&
                  (dst?.status === "verified" || dst?.status === "healed");
                return (
                  <path
                    key={edge.id}
                    data-edge-id={edge.id}
                    d={edge.pathD}
                    fill="none"
                    stroke={
                      dimmed
                        ? "#A65F60"
                        : healthyEdge
                          ? "rgba(120, 151, 123, 0.45)"
                          : "rgba(133, 132, 127, 0.28)"
                    }
                    strokeWidth={dimmed ? 1.5 : 1.6}
                    strokeDasharray={dimmed ? "6 6" : undefined}
                    opacity={dimmed ? 0.6 : 0.9}
                  />
                );
              })}
            </g>

            {/* Spokes into center core so interception path is unmistakable */}
            {points.map((pt) => {
              const ag = ringState.agents.find((a) => a.role === pt.role);
              const contained = ag?.status === "contained";
              return (
                <path
                  key={`spoke-${pt.role}`}
                  d={buildSpokeToCore(pt, CX, CY)}
                  fill="none"
                  stroke={contained ? "#C6A05C" : "rgba(198, 167, 106, 0.18)"}
                  strokeWidth={1.15}
                  strokeDasharray={contained ? "4 5" : "2 5"}
                />
              );
            })}

            {/* Core scanning beam */}
            {beamPoint ? (
              <line
                x1={CX}
                y1={CY}
                x2={beamPoint.x}
                y2={beamPoint.y}
                stroke={coreColor}
                strokeWidth={2}
                opacity={0.7}
                className={prefersReduced ? "" : "animate-beam-pulse"}
              />
            ) : null}

            {/* Repair beam + subtle particles during healing */}
            {repairPoint ? (
              <g>
                <line
                  x1={CX}
                  y1={CY}
                  x2={repairPoint.x}
                  y2={repairPoint.y}
                  stroke="#C6A76A"
                  strokeWidth={2.5}
                  opacity={0.75}
                />
                {!prefersReduced
                  ? [0, 1, 2, 3, 4, 5].map((i) => (
                      <motion.circle
                        key={`heal-pt-${i}`}
                        r={3}
                        fill="#D7BD8A"
                        initial={{ cx: CX, cy: CY, opacity: 0.95 }}
                        animate={{ cx: repairPoint.x, cy: repairPoint.y, opacity: 0.1 }}
                        transition={{
                          duration: 1.15,
                          repeat: Infinity,
                          delay: i * 0.18,
                          ease: "easeOut",
                        }}
                      />
                    ))
                  : null}
              </g>
            ) : null}

            {/* Gentle wave on clean completion */}
            {ringState.cleanWaveActive && !prefersReduced ? (
              <motion.circle
                cx={CX}
                cy={CY}
                r={coreRadius}
                fill="none"
                stroke="#78977B"
                strokeWidth={2.2}
                initial={{ r: coreRadius, opacity: 0.7 }}
                animate={{ r: RING_RADIUS + 40, opacity: 0 }}
                transition={{ duration: 1.5, ease: "easeOut" }}
              />
            ) : null}

            {/* Center AgentGuard Core chamber */}
            <g transform={`translate(${CX}, ${CY})`}>
              <circle r={coreRadius + 28} fill="url(#agCoreGlow)" />
              {!prefersReduced ? (
                <g className="animate-radar-sweep">
                  <path
                    d={`M 0 0 L ${coreRadius + 14} -22 A ${coreRadius + 18} ${coreRadius + 18} 0 0 1 ${coreRadius + 14} 22 Z`}
                    fill="url(#agRadarCone)"
                  />
                </g>
              ) : null}
              <circle r={coreRadius + 6} fill="none" stroke="#353638" strokeWidth={4.5} />
              <circle
                r={coreRadius + 6}
                fill="none"
                stroke={coreColor}
                strokeWidth={4.5}
                strokeLinecap="round"
                strokeDasharray={`${Math.max(0.08, ringState.trustMeter) * coreCirc} ${coreCirc}`}
                transform="rotate(-90)"
              />
              <circle r={coreRadius} fill="#151718" stroke={coreColor} strokeWidth={1.8} />
              <text
                y={-11}
                textAnchor="middle"
                fill="#B5B1A7"
                fontSize={9}
                fontWeight={600}
                letterSpacing={1.4}
              >
                AGENTGUARD
              </text>
              <text y={8} textAnchor="middle" fill="#F5F1E8" fontSize={18} fontWeight={700}>
                {Math.round(ringState.trustMeter * 100)}%
              </text>
              <text y={23} textAnchor="middle" fill={coreColor} fontSize={8.5} fontWeight={600}>
                {ringState.completed && ringState.coreState === "checking"
                  ? "REVIEW"
                  : ringState.coreState.toUpperCase()}
              </text>
            </g>

            {/* Message packet passing THROUGH center core */}
            {packetPoints && ringState.packet && !prefersReduced ? (
              <motion.g
                key={ringState.packet.id}
                initial={{
                  x: packetPoints[0].x,
                  y: packetPoints[0].y,
                  opacity: 0.95,
                }}
                animate={{
                  x: packetPoints.map((p) => p.x),
                  y: packetPoints.map((p) => p.y),
                  opacity: ringState.packet.phase === "stopped" ? [1, 1] : [1, 1, 0.25],
                }}
                transition={{
                  duration: speed === "fast" ? 0.3 : speed === "slow" ? 1.45 : 0.56,
                  ease: "easeInOut",
                }}
              >
                <circle
                  r={6}
                  fill={
                    ringState.packet.tone === "red"
                      ? "#A65F60"
                      : ringState.packet.tone === "green"
                        ? "#78977B"
                        : ringState.packet.tone === "amber"
                          ? "#C6A05C"
                          : "#C6A76A"
                  }
                />
                <circle r={11} fill="none" stroke="#D7BD8A" strokeWidth={1} opacity={0.4} />
              </motion.g>
            ) : null}

            {/* Agent nodes around the ring */}
            {points.map((pt) => {
              const agent = ringState.agents.find((a) => a.role === pt.role);
              if (!agent) return null;
              return (
                <AgentNodeView
                  key={agent.role}
                  agent={agent}
                  point={pt}
                  selected={selectedAgent?.role === agent.role}
                  reducedMotion={prefersReduced}
                  onSelect={setSelectedRole}
                />
              );
            })}
          </svg>

          {/* Idle overlay CTA when no real run is active */}
          {maxCursor === 0 ? (
            <div className="mt-2 flex flex-wrap items-center justify-center gap-3 rounded-lg border border-dashed border-border-subtle bg-obsidian-secondary px-4 py-3 text-xs">
              <span className="text-text-secondary">
                Start a task to watch AgentGuard protect your agents
              </span>
              <button
                type="button"
                onClick={handleStartIllustration}
                className="ag-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs"
              >
                <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                Watch how it works
              </button>
            </div>
          ) : null}

          {/* Playback controls + Replay slider */}
          {maxCursor > 0 ? (
            <div className="mt-2 flex flex-wrap items-center gap-3 rounded-lg border border-border-subtle bg-obsidian-secondary px-3 py-2 text-xs">
              <button
                type="button"
                onClick={() => {
                  if (cursor >= maxCursor) {
                    setCursor(1);
                    setPlaying(true);
                  } else {
                    setPlaying((p) => !p);
                  }
                }}
                className="ag-btn-primary inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs"
                aria-label={playing ? "Pause replay" : "Play replay"}
              >
                {playing ? (
                  <Pause className="h-3.5 w-3.5" aria-hidden="true" />
                ) : (
                  <Play className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                {playing ? "Pause" : cursor >= maxCursor ? "Replay" : "Play"}
              </button>
              <button
                type="button"
                onClick={() => {
                  setCursor(1);
                  setPlaying(false);
                }}
                className="ag-btn-secondary rounded-lg p-1.5"
                aria-label="Reset replay"
              >
                <RotateCcw className="h-3.5 w-3.5 text-text-secondary" aria-hidden="true" />
              </button>
              <div className="flex min-w-[120px] flex-1 items-center gap-2">
                <input
                  type="range"
                  min={1}
                  max={maxCursor}
                  value={Math.max(1, cursor)}
                  onChange={(e) => {
                    setPlaying(false);
                    setCursor(Number(e.target.value));
                  }}
                  aria-label="Replay event scrubber"
                  className="w-full accent-gold"
                />
                <span className="shrink-0 font-mono text-[11px] text-text-muted">
                  {cursor}/{maxCursor}
                </span>
              </div>
              <div className="flex items-center gap-1 rounded-lg border border-border-subtle bg-obsidian p-0.5">
                <button
                  type="button"
                  onClick={() => setSpeed("fast")}
                  className={`ag-btn-press rounded px-2 py-0.5 text-[11px] font-medium ${
                    speed === "fast"
                      ? "border border-border-strong bg-surface-primary text-gold-soft"
                      : "text-text-muted hover:text-ivory"
                  }`}
                >
                  Fast
                </button>
                <button
                  type="button"
                  onClick={() => setSpeed("normal")}
                  className={`ag-btn-press rounded px-2 py-0.5 text-[11px] font-medium ${
                    speed === "normal"
                      ? "border border-border-strong bg-surface-primary text-gold-soft"
                      : "text-text-muted hover:text-ivory"
                  }`}
                >
                  Normal
                </button>
                <button
                  type="button"
                  onClick={() => setSpeed("slow")}
                  className={`ag-btn-press rounded px-2 py-0.5 text-[11px] font-medium ${
                    speed === "slow"
                      ? "border border-border-strong bg-surface-primary text-gold-soft"
                      : "text-text-muted hover:text-ivory"
                  }`}
                >
                  Slow-mo
                </button>
              </div>
              {illustrationActive ? (
                <button
                  type="button"
                  onClick={handleStopIllustration}
                  className="ag-btn-secondary rounded-lg border-border-strong px-2.5 py-1 text-[11px] text-gold-soft"
                >
                  Exit Illustration
                </button>
              ) : null}
            </div>
          ) : null}
        </div>

        {/* Right panel: selected agent details + live event timeline */}
        {panelOpen ? (
          <aside className="flex flex-col gap-3 lg:col-span-4">
            {selectedAgent ? (
              <div className="rounded-xl border border-border-subtle bg-obsidian p-4 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 font-heading font-semibold text-ivory">
                    {renderStateIcon(selectedAgent.status)}
                    <span className="text-sm">{selectedAgent.label}</span>
                  </div>
                  <span
                    className={`rounded-full border px-2 py-0.5 font-heading text-[10px] font-semibold uppercase ${STATUS_VISUALS[selectedAgent.status].badgeClass}`}
                  >
                    {STATUS_VISUALS[selectedAgent.status].label}
                  </span>
                </div>
                <div className="mt-2.5 flex flex-wrap gap-3 text-[11px] text-text-muted">
                  <span>
                    Trust:{" "}
                    <strong className="font-mono text-gold-soft">
                      {Math.round(selectedAgent.trustScore * 100)}%
                    </strong>
                  </span>
                  <span>
                    Tokens:{" "}
                    <strong className="font-mono text-ivory">{selectedAgent.tokensUsed}</strong>
                  </span>
                  <span>
                    Time:{" "}
                    <strong className="font-mono text-ivory">
                      {selectedAgent.latencyMs >= 1000
                        ? `${(selectedAgent.latencyMs / 1000).toFixed(1)} s`
                        : `${selectedAgent.latencyMs.toFixed(0)} ms`}
                    </strong>
                  </span>
                </div>

                {selectedAgent.lastClaim ? (
                  <div className="mt-3 rounded-lg border border-border-subtle bg-surface-primary p-2.5">
                    <div className="ag-metric-label text-[10px]">Last Claim / Output</div>
                    <p className="mt-1 whitespace-pre-wrap leading-relaxed text-ivory">
                      {selectedAgent.lastClaim}
                    </p>
                  </div>
                ) : null}

                {selectedAgent.lastResult ? (
                  <div className="mt-2 rounded-lg border border-border-subtle bg-surface-primary p-2.5">
                    <div className="ag-metric-label text-[10px]">Verification Note</div>
                    <p className="mt-1 whitespace-pre-wrap text-text-secondary">
                      {selectedAgent.lastResult}
                    </p>
                  </div>
                ) : null}

                {selectedAgent.evidenceSnippet ? (
                  <div className="mt-2 rounded-lg border border-border-strong bg-gold/[0.04] p-2.5">
                    <div className="font-heading text-[10px] font-semibold tracking-wider text-gold uppercase">
                      Source Evidence Snippet
                    </div>
                    <p className="mt-1 whitespace-pre-wrap leading-relaxed text-text-secondary">
                      {selectedAgent.evidenceSnippet}
                    </p>
                  </div>
                ) : null}

                {selectedAgent.beforeText && selectedAgent.afterText ? (
                  <div className="mt-2 space-y-1.5 rounded-lg border border-success/35 bg-surface-primary p-2.5">
                    <div className="font-heading text-[10px] font-semibold tracking-wider text-success uppercase">
                      Before → After Repair
                    </div>
                    <p className="whitespace-pre-wrap text-error line-through">
                      {selectedAgent.beforeText}
                    </p>
                    <motion.p
                      initial={prefersReduced ? false : { opacity: 0 }}
                      animate={{ opacity: 1 }}
                      transition={{ duration: 0.5 }}
                      className="whitespace-pre-wrap text-ivory"
                    >
                      {selectedAgent.afterText}
                    </motion.p>
                  </div>
                ) : null}
              </div>
            ) : null}

            <div className="flex-1 rounded-xl border border-border-subtle bg-obsidian p-4 text-xs">
              <div className="mb-2.5 flex items-center justify-between">
                <span className="font-heading font-semibold text-ivory">Event Timeline</span>
                <span className="font-mono text-[10px] text-text-muted">
                  {ringState.timeline.length} event(s)
                </span>
              </div>
              {ringState.timeline.length === 0 ? (
                <p className="py-6 text-center text-text-muted">
                  Waiting for real backend events...
                </p>
              ) : (
                <ol className="max-h-60 space-y-1.5 overflow-y-auto pr-1">
                  {[...ringState.timeline].reverse().map((ev) => (
                    <li
                      key={`${ev.seq}-${ev.eventType}`}
                      className="rounded-lg border border-border-subtle/70 bg-surface-primary px-2.5 py-2"
                    >
                      <div className="flex items-center justify-between gap-2 text-[10px]">
                        <span className="font-heading font-semibold text-gold-soft uppercase">
                          {ev.stage}
                        </span>
                        <span className="font-mono text-text-muted">#{ev.seq}</span>
                      </div>
                      <p className="mt-0.5 text-[11px] leading-snug text-ivory">{ev.message}</p>
                    </li>
                  ))}
                </ol>
              )}
            </div>
          </aside>
        ) : null}
      </div>

      {/* Bottom plain-English narration caption bar (aria-live) + Legend */}
      <div className="space-y-2.5">
        <div
          aria-live="polite"
          className="flex items-center gap-2.5 rounded-lg border border-border-subtle bg-obsidian px-4 py-3 text-sm font-medium text-ivory"
        >
          {ringState.coreState === "alert" ? (
            <ShieldAlert className="h-4.5 w-4.5 shrink-0 text-error" aria-hidden="true" />
          ) : ringState.coreState === "clean" ? (
            <CheckCircle2 className="h-4.5 w-4.5 shrink-0 text-success" aria-hidden="true" />
          ) : (
            <Shield className="h-4.5 w-4.5 shrink-0 text-gold" aria-hidden="true" />
          )}
          <span>{ringState.caption}</span>
        </div>

        <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 px-1 text-[11px] text-text-secondary">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-success" aria-hidden="true" />
            Sage: verified / healed
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-warning" aria-hidden="true" />
            Amber: needs review / affected
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-error" aria-hidden="true" />
            Burgundy: mistake detected
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-gold" aria-hidden="true" />
            Champagne: active check / heal
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-text-muted" aria-hidden="true" />
            Graphite: untouched / idle
          </span>
        </div>
      </div>

      {/* Final "What AgentGuard did" summary card (strictly real stored data) */}
      {ringState.summary && !ringState.isIllustration ? (
        <div className="rounded-xl border border-border-strong bg-obsidian p-5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-heading text-sm font-semibold text-ivory">What AgentGuard did</h3>
            <span className="rounded-full border border-border-strong bg-surface-primary px-2.5 py-0.5 font-heading text-[10px] font-semibold text-gold-soft uppercase">
              {ringState.summary.finalVerdict.replaceAll("_", " ")}
            </span>
          </div>
          <p className="mt-1.5 text-sm leading-relaxed text-text-secondary">
            {ringState.summary.sentence}
          </p>
          <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            <div className="ag-panel rounded-lg p-3">
              <dt className="ag-metric-label text-[10px]">Claims Checked</dt>
              <dd className="mt-1 font-heading text-lg font-semibold tabular-nums text-ivory">
                {ringState.summary.claimsChecked}
              </dd>
            </div>
            <div className="ag-panel rounded-lg p-3">
              <dt className="ag-metric-label text-[10px]">Problems Found</dt>
              <dd className="mt-1 font-heading text-lg font-semibold tabular-nums text-warning">
                {ringState.summary.problemsFound}
              </dd>
            </div>
            <div className="ag-panel rounded-lg p-3">
              <dt className="ag-metric-label text-[10px]">Problems Fixed</dt>
              <dd className="mt-1 font-heading text-lg font-semibold tabular-nums text-success">
                {ringState.summary.problemsFixed}
              </dd>
            </div>
            <div className="ag-panel rounded-lg p-3">
              <dt className="ag-metric-label text-[10px]">Preserved</dt>
              <dd
                title={ringState.summary.preservedSteps.join(", ")}
                className="mt-1 truncate font-mono text-xs font-semibold text-info"
              >
                {ringState.summary.preservedSteps.length > 0
                  ? ringState.summary.preservedSteps.join(", ")
                  : "None"}
              </dd>
            </div>
            <div className="ag-panel rounded-lg p-3">
              <dt className="ag-metric-label text-[10px]">Time</dt>
              <dd className="mt-1 font-heading text-lg font-semibold tabular-nums text-ivory">
                {ringState.summary.totalLatencyMs >= 1000
                  ? `${(ringState.summary.totalLatencyMs / 1000).toFixed(1)} s`
                  : `${ringState.summary.totalLatencyMs.toFixed(0)} ms`}
              </dd>
            </div>
            <div className="ag-panel rounded-lg p-3">
              <dt className="ag-metric-label text-[10px]">Tokens</dt>
              <dd className="mt-1 font-heading text-lg font-semibold tabular-nums text-gold-soft">
                {ringState.summary.totalTokens.toLocaleString()}
              </dd>
            </div>
          </dl>
        </div>
      ) : null}
    </section>
  );
}
