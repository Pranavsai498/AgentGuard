import { render, screen } from "@testing-library/react";
import { beforeAll, describe, expect, it, vi } from "vitest";
import type { CustomerRunDetailResponse, SplitScreenDemoResponse } from "../../../types/api";
import { AgentRingLiveView } from "../AgentRingLiveView";
import { buildTopologyEdges, computeAgentPositions } from "../ringGeometry";
import {
  buildEventsFromCustomerRun,
  buildEventsFromLabDemo,
  createInitialRingState,
  reduceEventsOrdered,
  reduceRingEvent,
} from "../ringReducer";
import type { RingEvent } from "../ringTypes";

beforeAll(() => {
  if (!window.matchMedia) {
    Object.defineProperty(window, "matchMedia", {
      writable: true,
      value: vi.fn().mockImplementation((query: string) => ({
        matches: query.includes("prefers-reduced-motion"),
        media: query,
        onchange: null,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      })),
    });
  }
});

describe("Agent Ring geometry", () => {
  it.each([3, 4, 6, 8])("places %i agents evenly around the ring", (count) => {
    const roles = Array.from({ length: count }, (_, i) => `agent_${i + 1}`);
    const pts = computeAgentPositions(roles, 340, 240, 178);
    expect(pts).toHaveLength(count);
    for (const pt of pts) {
      const dist = Math.hypot(pt.x - 340, pt.y - 240);
      expect(dist).toBeCloseTo(178, 1);
    }
  });

  it("builds Linear, Star, and Mesh edge counts accurately", () => {
    const pts = computeAgentPositions(["a", "b", "c", "d"], 340, 240, 178);
    expect(buildTopologyEdges(pts, 340, 240, "linear")).toHaveLength(3);
    expect(buildTopologyEdges(pts, 340, 240, "star")).toHaveLength(3);
    expect(buildTopologyEdges(pts, 340, 240, "mesh")).toHaveLength(6);
  });
});

describe("Agent Ring reducer", () => {
  it("handles out-of-order and duplicate events idempotently", () => {
    const init = createInitialRingState(["research", "analysis", "verification", "report"], "linear", "MOCK");
    const e0: RingEvent = { seq: 0, event_type: "run_started", timestamp: "t0", data: {} };
    const e1: RingEvent = {
      seq: 1,
      event_type: "step_started",
      timestamp: "t1",
      data: { agent_role: "research" },
    };
    const e2: RingEvent = {
      seq: 2,
      event_type: "tier1_result",
      timestamp: "t2",
      data: { agent_role: "research", status: "verified", statement: "Revenue is $4.2M." },
    };
    // Supply out-of-order + duplicate seq=1
    const finalState = reduceEventsOrdered(init, [e2, e1, e1, e0]);
    expect(finalState.processedSeqs).toEqual([0, 1, 2]);
    expect(finalState.timeline).toHaveLength(3);
    expect(finalState.agents.find((a) => a.role === "research")?.status).toBe("verified");
  });

  it("maps every fault lifecycle step cleanly and keeps unaffected agents untouched", () => {
    const demo: SplitScreenDemoResponse = {
      mode: "MOCK",
      topology: "linear",
      source_text: "Quarterly revenue reached $12.4 million.",
      agent_draft: "Quarterly revenue reached $19.8 million.",
      healed_output: "Quarterly revenue reached $12.4 million.",
      left_broke: true,
      left_affected_agents: ["analysis", "verification", "report"],
      left_latency_ms: 1.2,
      right_detected: true,
      right_healed: true,
      right_preserved_agents: ["research"],
      right_rerun_agents: ["analysis", "verification", "report"],
      right_latency_ms: 2.5,
      frames: [],
    };
    const events = buildEventsFromLabDemo(demo);
    const seen = new Set<string>();
    let state = createInitialRingState(["research", "analysis", "verification", "report"], "linear", "MOCK");
    for (const ev of events) {
      state = reduceRingEvent(state, ev);
      for (const a of state.agents) {
        if (a.role === "analysis") seen.add(a.status);
      }
    }
    expect(seen.has("mistake_detected")).toBe(true);
    expect(seen.has("contained")).toBe(true);
    expect(seen.has("healing")).toBe(true);
    expect(seen.has("healed")).toBe(true);
    // Research was preserved and NEVER rerun.
    expect(state.agents.find((a) => a.role === "research")?.everRerun).toBe(false);
    expect(state.agents.find((a) => a.role === "research")?.preserved).toBe(true);
    // Verification and report were surgically rerun.
    expect(state.agents.find((a) => a.role === "verification")?.everRerun).toBe(true);
    expect(state.agents.find((a) => a.role === "report")?.everRerun).toBe(true);
    expect(state.isSimulatedLabMistake).toBe(false);
  });

  it("never triggers mistake, contain, heal, or rerun on a clean customer run", () => {
    const cleanRun: CustomerRunDetailResponse = {
      execution_id: "exec-clean-1",
      customer_input_id: "ci-1",
      task_text: "Extract revenue.",
      run_kind: "customer",
      status: "completed",
      protection_status: "clean",
      protection_level: "standard",
      mode: "MOCK",
      complexity: "simple",
      topology: "linear",
      calm_message: "Checked 1 claims against your sources: all verified.",
      answer_text: "Revenue is $4.2M.",
      claims_total: 1,
      claims_verified: 1,
      claims_flagged: 0,
      tokens_used: 0,
      latency_ms: 120,
      injection_findings: [],
      plan: null,
      steps: [
        {
          id: "s1",
          agent_role: "research",
          hop_index: 0,
          attempt_number: 1,
          status: "completed",
          preview: "Revenue is $4.2M.",
          text: "Revenue is $4.2M.",
          tokens_used: 0,
          latency_ms: 10,
          is_cached: false,
        },
        {
          id: "s2",
          agent_role: "report",
          hop_index: 1,
          attempt_number: 1,
          status: "completed",
          preview: "Revenue is $4.2M.",
          text: "Revenue is $4.2M.",
          tokens_used: 0,
          latency_ms: 10,
          is_cached: false,
        },
      ],
      sources: [
        {
          id: "ev1",
          source_id: "src-1",
          source_type: "user_input",
          label: "Q3",
          uri: null,
          snippet: "Revenue is $4.2M.",
          raw_payload_sha256: "abc123",
        },
      ],
      claims: [
        {
          id: "c1",
          origin_agent: "research",
          statement: "Revenue is $4.2M.",
          numeric_values: [4.2],
          evidence_ids: ["ev1"],
          verification_status: "verified",
        },
      ],
      verifications: [
        {
          id: "v1",
          claim_id: "c1",
          tier: "tier_1",
          status: "verified",
          verifier_model: null,
          numeric_check_passed: true,
          evidence_anchored: true,
          latency_ms: 25,
          reason_codes: [],
          rationale: "Matched source.",
        },
      ],
      incident: null,
      created_at: new Date().toISOString(),
    };
    const events = buildEventsFromCustomerRun(cleanRun);
    const state = reduceEventsOrdered(createInitialRingState(["research", "report"], "linear", "MOCK"), events);
    expect(state.hasAnyMistake).toBe(false);
    expect(state.hasAnyContain).toBe(false);
    expect(state.hasAnyHeal).toBe(false);
    expect(state.cleanWaveActive).toBe(true);
    expect(state.agents.every((a) => !a.everRerun)).toBe(true);
  });
});

describe("AgentRingLiveView component", () => {
  it("renders 6 agents in mesh topology safely without executing XSS payloads", () => {
    const xssPayload = '<img src=x onerror="window.__xss=1">';
    const events: RingEvent[] = [
      {
        seq: 0,
        event_type: "plan_ready",
        timestamp: "t0",
        data: {
          topology: "mesh",
          agents: ["extractor", "research", "analysis", "verification", "synthesizer", "report"],
        },
      },
      {
        seq: 1,
        event_type: "tier1_result",
        timestamp: "t1",
        data: {
          agent_role: "analysis",
          status: "rejected",
          statement: xssPayload,
          simulated: true,
        },
      },
    ];
    const { container } = render(
      <AgentRingLiveView
        events={events}
        topology="mesh"
        mode="MOCK"
        isCustomerRole={true}
        autoPlay={true}
      />,
    );
    // Zero injected <img> tags and customer role MUST NOT see LAB / SIMULATED MISTAKE.
    expect(container.querySelector("img")).toBeNull();
    expect(screen.queryByText("LAB / SIMULATED MISTAKE")).toBeNull();
    expect(screen.getByTestId("ring-edges-mesh").querySelectorAll("path")).toHaveLength(15);
  });

  it("renders 6 and 8 agents and topology edge layers accurately", () => {
    const roles6 = ["a1", "a2", "a3", "a4", "a5", "a6"];
    const { unmount } = render(
      <AgentRingLiveView events={[]} roles={roles6} topology="star" mode="MOCK" autoPlay={false} />,
    );
    expect(screen.getByTestId("ring-edges-star").querySelectorAll("path")).toHaveLength(5);
    expect(screen.getByTestId("ring-node-a6")).toBeInTheDocument();
    unmount();

    const roles8 = ["n1", "n2", "n3", "n4", "n5", "n6", "n7", "n8"];
    render(
      <AgentRingLiveView events={[]} roles={roles8} topology="mesh" mode="LIVE" autoPlay={false} />,
    );
    expect(screen.getByTestId("ring-edges-mesh").querySelectorAll("path")).toHaveLength(28);
    expect(screen.getByTestId("ring-node-n8")).toBeInTheDocument();
    expect(screen.getByText(/LIVE · Real LLM/i)).toBeInTheDocument();
  });

  it("shows reconnecting banner honestly on SSE disconnect", () => {
    render(
      <AgentRingLiveView
        events={[]}
        topology="linear"
        mode="MOCK"
        reconnecting={true}
        autoPlay={false}
      />,
    );
    expect(screen.getByText(/Reconnecting to live event stream/i)).toBeInTheDocument();
  });
});
