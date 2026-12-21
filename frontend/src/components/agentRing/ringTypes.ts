import type { CustomerRunDetailResponse, RuntimeMode, SplitScreenDemoResponse } from "../../types/api";

export type RingTopology = "linear" | "star" | "mesh";

export type PipelineStage =
  | "Watch"
  | "Detect"
  | "Trace"
  | "Verify"
  | "Contain"
  | "Recover"
  | "Measure";

export const PIPELINE_STAGES: readonly PipelineStage[] = [
  "Watch",
  "Detect",
  "Trace",
  "Verify",
  "Contain",
  "Recover",
  "Measure",
] as const;

export type AgentNodeStatus =
  | "idle"
  | "working"
  | "message_sent"
  | "checking"
  | "verified"
  | "needs_review"
  | "mistake_detected"
  | "contained"
  | "affected"
  | "healing"
  | "rerun"
  | "healed"
  | "provisional";

export type RingEventType =
  | "run_started"
  | "plan_ready"
  | "step_started"
  | "step_completed"
  | "injection_flagged"
  | "claim_extracted"
  | "tier1_result"
  | "tier2_result"
  | "circuit_breaker"
  | "root_cause_found"
  | "fix_attempt"
  | "rerun_step"
  | "reverified"
  | "run_completed";

export interface RingEvent {
  seq: number;
  event_type: RingEventType;
  timestamp: string;
  data: Record<string, unknown>;
}

export interface RingAgentState {
  role: string;
  label: string;
  status: AgentNodeStatus;
  trustScore: number;
  lastClaim: string | null;
  lastResult: string | null;
  evidenceSnippet: string | null;
  beforeText: string | null;
  afterText: string | null;
  fixStep: number;
  tokensUsed: number;
  latencyMs: number;
  everRerun: boolean;
  preserved: boolean;
}

export interface RingPacket {
  id: string;
  fromRole: string;
  toRole: string | null;
  tone: "teal" | "green" | "amber" | "red";
  phase: "to_core" | "checking" | "to_target" | "stopped";
  label: string;
}

export interface RingTimelineItem {
  seq: number;
  eventType: RingEventType;
  message: string;
  stage: PipelineStage;
  tone: "neutral" | "good" | "warn" | "bad" | "heal";
  timestamp: string;
}

export interface RingSummary {
  claimsChecked: number;
  problemsFound: number;
  problemsFixed: number;
  preservedSteps: string[];
  rerunSteps: string[];
  totalLatencyMs: number;
  totalTokens: number;
  finalVerdict: "clean" | "verified" | "fixed_and_verified" | "provisional" | "needs_review";
  sentence: string;
}

export interface RingState {
  topology: RingTopology;
  agents: RingAgentState[];
  agentOrder: string[];
  activeStage: PipelineStage;
  caption: string;
  trustMeter: number;
  coreState: "idle" | "watching" | "checking" | "alert" | "healing" | "clean";
  activeBeamRole: string | null;
  repairBeamRole: string | null;
  packet: RingPacket | null;
  timeline: RingTimelineItem[];
  processedSeqs: number[];
  cleanWaveActive: boolean;
  completed: boolean;
  isIllustration: boolean;
  isSimulatedLabMistake: boolean;
  hasAnyMistake: boolean;
  hasAnyContain: boolean;
  hasAnyHeal: boolean;
  summary: RingSummary | null;
  mode: RuntimeMode | null;
}

export type RingContextSource =
  | { kind: "idle" }
  | { kind: "customer_run"; run: CustomerRunDetailResponse }
  | { kind: "lab_demo"; demo: SplitScreenDemoResponse };
