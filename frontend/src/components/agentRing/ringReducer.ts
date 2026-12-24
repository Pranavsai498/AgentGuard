import type { CustomerRunDetailResponse, RuntimeMode, SplitScreenDemoResponse } from "../../types/api";
import type {
  AgentNodeStatus,
  PipelineStage,
  RingAgentState,
  RingEvent,
  RingEventType,
  RingState,
  RingSummary,
  RingTopology,
} from "./ringTypes";

const DEFAULT_ROLES = ["research", "analysis", "verification", "report"] as const;

export function formatRoleTitle(role: string): string {
  if (role === "source_cross_check") return "Cross-Check";
  return role.replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function makeAgent(role: string): RingAgentState {
  return {
    role,
    label: formatRoleTitle(role),
    status: "idle",
    trustScore: 0.75,
    lastClaim: null,
    lastResult: null,
    evidenceSnippet: null,
    beforeText: null,
    afterText: null,
    fixStep: 0,
    tokensUsed: 0,
    latencyMs: 0,
    everRerun: false,
    preserved: false,
  };
}

export function createInitialRingState(
  roles: readonly string[] = DEFAULT_ROLES,
  topology: RingTopology = "linear",
  mode: RuntimeMode | null = null,
): RingState {
  const unique = Array.from(new Set(roles.filter(Boolean))).slice(0, 8);
  const finalRoles = unique.length > 0 ? unique : [...DEFAULT_ROLES];
  return {
    topology,
    agents: finalRoles.map(makeAgent),
    agentOrder: [...finalRoles],
    activeStage: "Watch",
    caption: "Start a task to watch AgentGuard protect your agents.",
    trustMeter: 0.85,
    coreState: "idle",
    activeBeamRole: null,
    repairBeamRole: null,
    packet: null,
    timeline: [],
    processedSeqs: [],
    cleanWaveActive: false,
    completed: false,
    isIllustration: false,
    isSimulatedLabMistake: false,
    hasAnyMistake: false,
    hasAnyContain: false,
    hasAnyHeal: false,
    summary: null,
    mode,
  };
}

function ensureAgent(agents: RingAgentState[], order: string[], role: string): [RingAgentState[], string[]] {
  if (!role || agents.some((a) => a.role === role)) {
    return [agents, order];
  }
  if (agents.length >= 8) {
    return [agents, order];
  }
  return [[...agents, makeAgent(role)], [...order, role]];
}

function patchAgent(
  agents: RingAgentState[],
  role: string,
  updater: (curr: RingAgentState) => RingAgentState,
): RingAgentState[] {
  return agents.map((a) => (a.role === role ? updater(a) : a));
}

function recomputeTrust(agents: RingAgentState[]): number {
  if (agents.length === 0) return 0.75;
  const total = agents.reduce((acc, a) => acc + a.trustScore, 0);
  return Number(Math.max(0, Math.min(1, total / agents.length)).toFixed(2));
}

function nextRoleAfter(order: string[], role: string): string | null {
  const idx = order.indexOf(role);
  if (idx < 0 || idx + 1 >= order.length) return null;
  return order[idx + 1];
}

function safeTopology(val: unknown, fallback: RingTopology): RingTopology {
  if (val === "linear" || val === "star" || val === "mesh") return val;
  return fallback;
}

function stageForEvent(eventType: RingEventType): PipelineStage {
  switch (eventType) {
    case "run_started":
    case "plan_ready":
    case "step_started":
    case "step_completed":
      return "Watch";
    case "injection_flagged":
    case "root_cause_found":
      return "Detect";
    case "claim_extracted":
      return "Trace";
    case "tier1_result":
    case "tier2_result":
    case "reverified":
      return "Verify";
    case "circuit_breaker":
      return "Contain";
    case "fix_attempt":
    case "rerun_step":
      return "Recover";
    case "run_completed":
      return "Measure";
  }
}

/**
 * Pure idempotent reducer mapping ONE real backend event into ring UI state.
 * Duplicate sequence numbers are silently ignored so SSE reconnects never double-apply.
 */
export function reduceRingEvent(state: RingState, event: RingEvent): RingState {
  if (state.processedSeqs.includes(event.seq)) {
    return state;
  }

  let { agents, agentOrder, topology } = state;
  let activeStage = stageForEvent(event.event_type);
  let caption = state.caption;
  let coreState = state.coreState;
  let activeBeamRole = state.activeBeamRole;
  let repairBeamRole = state.repairBeamRole;
  let packet = state.packet;
  let cleanWaveActive = state.cleanWaveActive;
  let completed = state.completed;
  let hasAnyMistake = state.hasAnyMistake;
  let hasAnyContain = state.hasAnyContain;
  let hasAnyHeal = state.hasAnyHeal;
  let isSimulatedLabMistake = state.isSimulatedLabMistake;
  let summary = state.summary;
  let tone: "neutral" | "good" | "warn" | "bad" | "heal" = "neutral";
  let timelineMessage = "";

  const d = event.data;
  const rawRole = typeof d.agent_role === "string" ? d.agent_role : typeof d.root_agent === "string" ? d.root_agent : "";

  if (rawRole) {
    [agents, agentOrder] = ensureAgent(agents, agentOrder, rawRole);
  }

  switch (event.event_type) {
    case "run_started": {
      coreState = "watching";
      caption = "Run started — AgentGuard is watching every agent handoff.";
      timelineMessage = "Run started; AgentGuard guardrails engaged.";
      break;
    }
    case "plan_ready": {
      topology = safeTopology(d.topology, topology);
      const rawAgents = Array.isArray(d.agents) ? d.agents.map((a) => String(a)) : [];
      if (rawAgents.length > 0) {
        const uniq = Array.from(new Set(rawAgents)).slice(0, 8);
        agentOrder = uniq;
        agents = uniq.map(makeAgent);
      }
      coreState = "watching";
      caption = `Plan ready (${topology.toUpperCase()} layout with ${agents.length} agents).`;
      timelineMessage = `Planner selected ${agents.length} agents in ${topology} topology.`;
      break;
    }
    case "step_started": {
      const role = rawRole || agentOrder[0];
      agents = patchAgent(agents, role, (a) => ({ ...a, status: "working" }));
      coreState = "watching";
      activeBeamRole = null;
      repairBeamRole = null;
      caption = `${formatRoleTitle(role)} is working on your task...`;
      timelineMessage = `${formatRoleTitle(role)} started.`;
      break;
    }
    case "step_completed": {
      const role = rawRole || agentOrder[0];
      const next = nextRoleAfter(agentOrder, role);
      const tokens = Number(d.tokens_used ?? 0);
      const latency = Number(d.latency_ms ?? 0);
      const preview = typeof d.preview === "string" ? d.preview : null;
      agents = patchAgent(agents, role, (a) => ({
        ...a,
        status: "message_sent",
        tokensUsed: tokens > 0 ? tokens : a.tokensUsed,
        latencyMs: latency > 0 ? latency : a.latencyMs,
        lastClaim: preview ?? a.lastClaim,
      }));
      packet = {
        id: `pkt-${event.seq}`,
        fromRole: role,
        toRole: next,
        tone: "teal",
        phase: "to_core",
        label: preview ? preview.slice(0, 48) : `${formatRoleTitle(role)} handoff`,
      };
      activeBeamRole = role;
      coreState = "checking";
      caption = `${formatRoleTitle(role)} sent a message through the AgentGuard core for inspection.`;
      timelineMessage = `${formatRoleTitle(role)} finished (${tokens} tok, ${latency.toFixed(0)} ms).`;
      break;
    }
    case "injection_flagged": {
      const role = rawRole || agentOrder[0];
      const styles = Array.isArray(d.styles) ? d.styles.map(String).join(", ") : "override pattern";
      agents = patchAgent(agents, role, (a) => ({
        ...a,
        status: "contained",
        trustScore: Math.max(0.25, a.trustScore - 0.3),
        lastResult: `Prompt injection isolated: ${styles}`,
      }));
      coreState = "alert";
      hasAnyMistake = true;
      hasAnyContain = true;
      activeStage = "Contain";
      packet = {
        id: `pkt-${event.seq}`,
        fromRole: role,
        toRole: null,
        tone: "red",
        phase: "stopped",
        label: "Injection blocked",
      };
      tone = "bad";
      caption = `Blocked prompt-injection instructions (${styles}) and isolated input as plain data.`;
      timelineMessage = `Injection blocked & logged (${styles}).`;
      break;
    }
    case "claim_extracted": {
      const role = rawRole || agentOrder[0];
      const stmt = typeof d.statement === "string" ? d.statement : "claim";
      agents = patchAgent(agents, role, (a) => ({
        ...a,
        status: a.status === "contained" ? "contained" : "checking",
        lastClaim: stmt,
      }));
      activeBeamRole = role;
      coreState = "checking";
      caption = `AgentGuard is tracing claim: "${stmt.slice(0, 72)}".`;
      timelineMessage = `Extracted claim from ${formatRoleTitle(role)}.`;
      break;
    }
    case "tier1_result":
    case "tier2_result": {
      const role = rawRole || agentOrder[0];
      const status = typeof d.status === "string" ? d.status : "needs_review";
      const stmt = typeof d.statement === "string" ? d.statement : null;
      const evSnippet = typeof d.evidence_snippet === "string" ? d.evidence_snippet : null;
      const tierLabel = event.event_type === "tier2_result" ? "Tier 2" : "Tier 1";
      let nextStatus: AgentNodeStatus = "verified";
      if (status === "verified") {
        nextStatus = "verified";
        coreState = "watching";
        tone = "good";
        packet = {
          id: `pkt-${event.seq}`,
          fromRole: role,
          toRole: nextRoleAfter(agentOrder, role),
          tone: "green",
          phase: "to_target",
          label: `${tierLabel} verified`,
        };
        caption = stmt
          ? `AgentGuard verified "${stmt.slice(0, 68)}" against your source (${tierLabel}).`
          : `${formatRoleTitle(role)} claim verified by ${tierLabel}.`;
        timelineMessage = `${tierLabel} verified claim from ${formatRoleTitle(role)}.`;
      } else if (status === "rejected") {
        nextStatus = "mistake_detected";
        coreState = "alert";
        hasAnyMistake = true;
        activeStage = "Detect";
        if (d.simulated === true) isSimulatedLabMistake = true;
        tone = "bad";
        packet = {
          id: `pkt-${event.seq}`,
          fromRole: role,
          toRole: null,
          tone: "red",
          phase: "stopped",
          label: `${tierLabel} rejected`,
        };
        caption = stmt
          ? `Mistake detected in ${formatRoleTitle(role)}: "${stmt.slice(0, 68)}" failed ${tierLabel}.`
          : `Mistake detected in ${formatRoleTitle(role)} by ${tierLabel}.`;
        timelineMessage = `${tierLabel} rejected claim from ${formatRoleTitle(role)}.`;
      } else {
        nextStatus = "needs_review";
        coreState = "checking";
        tone = "warn";
        packet = {
          id: `pkt-${event.seq}`,
          fromRole: role,
          toRole: null,
          tone: "amber",
          phase: "checking",
          label: `${tierLabel} needs review`,
        };
        caption = `${formatRoleTitle(role)} claim marked for review by ${tierLabel}.`;
        timelineMessage = `${tierLabel} flagged claim as ${status.replaceAll("_", " ")}.`;
      }
      agents = patchAgent(agents, role, (a) => ({
        ...a,
        status: nextStatus,
        trustScore:
          status === "verified"
            ? Math.min(0.98, a.trustScore + 0.05)
            : status === "rejected"
              ? Math.max(0.25, a.trustScore - 0.25)
              : Math.max(0.45, a.trustScore - 0.08),
        lastClaim: stmt ?? a.lastClaim,
        lastResult: `${tierLabel}: ${status.replaceAll("_", " ")}`,
        evidenceSnippet: evSnippet ?? a.evidenceSnippet,
      }));
      break;
    }
    case "circuit_breaker": {
      const role = rawRole || agentOrder[0];
      agents = patchAgent(agents, role, (a) => ({
        ...a,
        status: "contained",
        lastResult: typeof d.reason === "string" ? d.reason : "Circuit breaker activated",
      }));
      hasAnyContain = true;
      coreState = "alert";
      tone = "bad";
      caption = `Circuit breaker halted ${formatRoleTitle(role)} to prevent runaway loops or cost.`;
      timelineMessage = `Circuit breaker triggered on ${formatRoleTitle(role)}.`;
      break;
    }
    case "root_cause_found": {
      const rootRole = rawRole || agentOrder[0];
      const affected = Array.isArray(d.affected_agents)
        ? d.affected_agents.map(String)
        : [];
      const preserved = Array.isArray(d.preserved_agents)
        ? d.preserved_agents.map(String)
        : [];
      const evSummary = typeof d.evidence_summary === "string" ? d.evidence_summary : "";
      if (d.simulated === true) isSimulatedLabMistake = true;
      hasAnyMistake = true;
      hasAnyContain = true;
      coreState = "alert";
      activeStage = "Contain";
      tone = "bad";
      agents = agents.map((a) => {
        if (a.role === rootRole) {
          return {
            ...a,
            status: "contained",
            trustScore: Math.max(0.25, a.trustScore - 0.25),
            lastResult: evSummary || a.lastResult,
          };
        }
        if (affected.includes(a.role)) {
          return { ...a, status: "affected" };
        }
        if (preserved.includes(a.role)) {
          return { ...a, preserved: true };
        }
        return a;
      });
      caption = `Contained ${formatRoleTitle(rootRole)} — ${affected.length} downstream step(s) tinted orange; ${preserved.length} preserved untouched.`;
      timelineMessage = `Root cause in ${formatRoleTitle(rootRole)}; shield bubble activated.`;
      break;
    }
    case "fix_attempt": {
      const role = rawRole || agentOrder[0];
      const stepNum = Math.max(1, Math.min(7, Number(d.step ?? 1)));
      const note = typeof d.note === "string" ? d.note : `Fix Ladder step ${stepNum}`;
      hasAnyHeal = true;
      coreState = "healing";
      repairBeamRole = role;
      activeBeamRole = null;
      tone = "heal";
      agents = patchAgent(agents, role, (a) => ({
        ...a,
        status: "healing",
        fixStep: stepNum,
        lastResult: note,
        beforeText: typeof d.before_text === "string" ? d.before_text : a.beforeText,
        afterText: typeof d.after_text === "string" ? d.after_text : a.afterText,
      }));
      caption = `Healing ${formatRoleTitle(role)} — Fix Ladder step ${stepNum}/7: ${note.slice(0, 72)}`;
      timelineMessage = `Fix step ${stepNum}/7: ${String(d.action_type ?? "repair")}.`;
      break;
    }
    case "rerun_step": {
      const role = rawRole || agentOrder[0];
      const preserved = Array.isArray(d.preserved_agents) ? d.preserved_agents.map(String) : [];
      coreState = "healing";
      repairBeamRole = role;
      tone = "heal";
      agents = agents.map((a) => {
        if (a.role === role) {
          return { ...a, status: "rerun", everRerun: true };
        }
        if (preserved.includes(a.role)) {
          return { ...a, preserved: true };
        }
        return a;
      });
      caption = `Surgically rerunning ${formatRoleTitle(role)} — unaffected agents stay calm and untouched.`;
      timelineMessage = `Surgical rerun: ${formatRoleTitle(role)} (preserved others).`;
      break;
    }
    case "reverified": {
      const role = rawRole || agentOrder[0];
      const ok = Boolean(d.verified);
      const isHumanReview = Boolean(d.human_review);
      const runStillFlagged = Boolean(d.still_flagged);
      const beforeText = typeof d.before_text === "string" ? d.before_text : null;
      const afterText = typeof d.after_text === "string" ? d.after_text : null;
      repairBeamRole = null;
      if (ok) {
        hasAnyHeal = true;
        coreState = runStillFlagged ? "checking" : "clean";
        tone = runStillFlagged ? "warn" : "good";
        agents = agents.map((a) => {
          const shouldHeal = runStillFlagged
            ? a.role === role
            : a.role === role ||
              a.status === "rerun" ||
              a.status === "healing" ||
              a.status === "contained" ||
              a.status === "affected";
          if (shouldHeal) {
            return {
              ...a,
              status: "healed",
              trustScore: Math.min(0.96, Math.max(0.72, a.trustScore + 0.3)),
              beforeText: beforeText ?? a.beforeText,
              afterText: afterText ?? a.afterText,
            };
          }
          return a;
        });
        caption = runStillFlagged
          ? `${formatRoleTitle(role)} claim verified; other items still await review.`
          : `Healed and re-verified! Shield bubble dissolved and trust ring recovered.`;
        timelineMessage = `Re-verification passed — ${formatRoleTitle(role)} healed.`;
      } else if (isHumanReview) {
        coreState = "alert";
        tone = "bad";
        agents = patchAgent(agents, role, (a) => ({
          ...a,
          status: "mistake_detected",
          trustScore: Math.min(a.trustScore, 0.35),
          beforeText: beforeText ?? a.beforeText,
          afterText: afterText ?? a.afterText,
        }));
        caption = `Human reviewer rejected a claim on ${formatRoleTitle(role)}.`;
        timelineMessage = `Human rejected claim on ${formatRoleTitle(role)}.`;
      } else {
        coreState = "checking";
        tone = "warn";
        agents = patchAgent(agents, role, (a) => ({
          ...a,
          status: "provisional",
          beforeText: beforeText ?? a.beforeText,
          afterText: afterText ?? a.afterText,
        }));
        caption = `Marked Provisional — could not fully prove against sources; sent to human review.`;
        timelineMessage = `Escalated ${formatRoleTitle(role)} as Provisional.`;
      }
      break;
    }
    case "run_completed": {
      completed = true;
      activeBeamRole = null;
      repairBeamRole = null;
      packet = null;
      const protectionStatus = typeof d.protection_status === "string" ? d.protection_status : "clean";
      const isClean = protectionStatus === "clean" || protectionStatus === "verified";
      const isFixed = protectionStatus === "fixed_and_verified";
      const hasPendingOrProvisional = agents.some(
        (a) => a.status === "needs_review" || a.status === "provisional",
      );
      if (isClean && !hasAnyMistake && !hasPendingOrProvisional) {
        cleanWaveActive = true;
        coreState = "clean";
        tone = "good";
        agents = agents.map((a) => ({
          ...a,
          status: "verified",
          trustScore: Math.max(a.trustScore, 0.9),
        }));
        caption = "All checks passed — calm green wave confirms every agent stayed verified.";
        timelineMessage = "Run completed cleanly.";
      } else if (isFixed && !hasPendingOrProvisional) {
        coreState = "clean";
        tone = "heal";
        caption = "Run completed — mistake contained, repaired from source, and re-verified.";
        timelineMessage = "Run completed: fixed and verified.";
      } else {
        coreState = "checking";
        tone = "warn";
        caption = "Run completed — uncertain items remain labeled for your review.";
        timelineMessage = `Run completed (${protectionStatus.replaceAll("_", " ")}).`;
      }
      if (d.summary && typeof d.summary === "object") {
        summary = d.summary as RingSummary;
      }
      break;
    }
  }

  const nextTimeline = [
    ...state.timeline,
    {
      seq: event.seq,
      eventType: event.event_type,
      message: timelineMessage || event.event_type.replaceAll("_", " "),
      stage: activeStage,
      tone,
      timestamp: event.timestamp,
    },
  ].slice(-60);

  return {
    ...state,
    topology,
    agents,
    agentOrder,
    activeStage,
    caption,
    trustMeter: recomputeTrust(agents),
    coreState,
    activeBeamRole,
    repairBeamRole,
    packet,
    timeline: nextTimeline,
    processedSeqs: [...state.processedSeqs, event.seq],
    cleanWaveActive,
    completed,
    hasAnyMistake,
    hasAnyContain,
    hasAnyHeal,
    isSimulatedLabMistake,
    summary,
  };
}

/**
 * Sort potentially out-of-order events by `seq` and reduce cleanly from initial state.
 */
export function reduceEventsOrdered(
  initial: RingState,
  events: readonly RingEvent[],
): RingState {
  const ordered = [...events].sort((a, b) => a.seq - b.seq);
  let state = initial;
  for (const ev of ordered) {
    state = reduceRingEvent(state, ev);
  }
  return state;
}

/**
 * Build deterministic replay events strictly from a real stored CustomerRunDetailResponse.
 */
export function buildEventsFromCustomerRun(run: CustomerRunDetailResponse): RingEvent[] {
  const events: RingEvent[] = [];
  let seq = 0;
  const push = (event_type: RingEventType, data: Record<string, unknown>) => {
    events.push({ seq, event_type, timestamp: run.created_at, data });
    seq += 1;
  };
  const roles = run.steps.map((s) => s.agent_role);
  const topo = safeTopology(run.topology, "linear");
  push("run_started", { mode: run.mode });
  push("plan_ready", { topology: topo, agents: roles.length > 0 ? roles : [...DEFAULT_ROLES] });

  if (run.injection_findings.length > 0) {
    const first = run.injection_findings[0];
    push("injection_flagged", {
      agent_role: roles[0] ?? "research",
      styles: Array.isArray(first.styles) ? first.styles : ["untrusted_input"],
    });
  }

  const verifsByClaim = new Map<string, CustomerRunDetailResponse["verifications"]>();
  for (const v of run.verifications) {
    const list = verifsByClaim.get(v.claim_id) ?? [];
    list.push(v);
    verifsByClaim.set(v.claim_id, list);
  }
  const sourceById = new Map<string, string>();
  for (const src of run.sources) {
    sourceById.set(src.id, src.snippet.slice(0, 260));
  }

  for (const step of run.steps) {
    push("step_started", { agent_role: step.agent_role, hop_index: step.hop_index });
    push("step_completed", {
      agent_role: step.agent_role,
      preview: step.preview,
      tokens_used: step.tokens_used,
      latency_ms: step.latency_ms,
    });
    const stepClaims = run.claims.filter((c) => c.origin_agent === step.agent_role).slice(0, 2);
    for (const cl of stepClaims) {
      push("claim_extracted", {
        agent_role: cl.origin_agent,
        statement: cl.statement,
        claim_id: cl.id,
      });
      const verifs = verifsByClaim.get(cl.id) ?? [];
      const snippet = cl.evidence_ids.map((eid) => sourceById.get(eid)).find(Boolean) ?? null;
      for (const v of verifs) {
        if (v.tier === "tier_1") {
          push("tier1_result", {
            agent_role: cl.origin_agent,
            status: v.status,
            statement: cl.statement,
            evidence_snippet: snippet,
            latency_ms: v.latency_ms,
          });
        } else if (v.tier === "tier_2") {
          push("tier2_result", {
            agent_role: cl.origin_agent,
            status: v.status,
            statement: cl.statement,
            evidence_snippet: snippet,
            verifier_model: v.verifier_model,
          });
        }
      }
    }
  }

  if (run.incident) {
    const inc = run.incident;
    push("root_cause_found", {
      root_agent: inc.root_cause_agent,
      root_kind: inc.root_cause_kind,
      affected_agents: inc.rerun_steps,
      preserved_agents: inc.preserved_steps,
      evidence_summary: inc.detection_evidence,
    });
    for (const item of inc.ladder_timeline) {
      push("fix_attempt", {
        step: item.step,
        action_type: item.action_type,
        status: item.status,
        agent_role: inc.root_cause_agent,
        note: item.note,
        before_text: inc.before_text,
        after_text: inc.after_text,
      });
      if (item.action_type === "repair_and_rerun") {
        for (const rRole of inc.rerun_steps) {
          push("rerun_step", {
            agent_role: rRole,
            preserved_agents: inc.preserved_steps,
            affected_agents: inc.rerun_steps,
          });
        }
      }
    }
    push("reverified", {
      agent_role: inc.root_cause_agent,
      verified: inc.final_status === "fixed_and_verified",
      before_text: inc.before_text,
      after_text: inc.after_text,
    });
  }

  // Replay human review approvals/rejections accurately (distinguish rejection from provisional).
  const stillFlagged = run.claims_flagged > 0;
  for (const cl of run.claims) {
    const humanReviews = (verifsByClaim.get(cl.id) ?? []).filter(
      (v) => v.tier === "human_review",
    );
    const latestHuman = humanReviews[humanReviews.length - 1];
    if (latestHuman) {
      push("reverified", {
        agent_role: cl.origin_agent,
        verified: latestHuman.status === "verified",
        human_review: true,
        still_flagged: stillFlagged,
        before_text: cl.statement,
        after_text:
          latestHuman.status === "verified"
            ? `${cl.statement} (Human approved)`
            : `${cl.statement} (Human rejected)`,
      });
    }
  }

  const verdict: RingSummary["finalVerdict"] =
    run.protection_status === "clean"
      ? "clean"
      : run.protection_status === "verified"
        ? "verified"
        : run.protection_status === "fixed_and_verified"
          ? "fixed_and_verified"
          : run.protection_status === "provisional"
            ? "provisional"
            : "needs_review";
  const problemsFound = Math.max(run.incident ? 1 : 0, run.claims_flagged);
  const problemsFixed =
    run.incident?.final_status === "fixed_and_verified" && run.claims_flagged === 0 ? 1 : 0;
  const preserved = run.incident?.preserved_steps ?? run.steps.map((s) => s.agent_role);
  const rerunSteps = run.incident?.rerun_steps ?? [];
  const sentence =
    run.claims_total === 0
      ? "No verifiable claims were extracted from this run."
      : problemsFound === 0
        ? `Checked ${run.claims_total} claim(s) against your sources — every claim passed with zero errors.`
        : problemsFixed > 0
          ? `Caught ${problemsFound} issue(s), preserved ${preserved.length} unaffected step(s), repaired from your source, and re-verified.`
          : `Flagged ${problemsFound} item(s) for honest human review — no uncertain claim was marked verified.`;

  push("run_completed", {
    protection_status: run.protection_status,
    summary: {
      claimsChecked: run.claims_total,
      problemsFound,
      problemsFixed,
      preservedSteps: preserved,
      rerunSteps,
      totalLatencyMs: run.latency_ms,
      totalTokens: run.tokens_used,
      finalVerdict: verdict,
      sentence,
    } satisfies RingSummary,
  });

  return events;
}

/**
 * Convert a real Lab Live Demo response into the shared RingEvent stream.
 */
export function buildEventsFromLabDemo(demo: SplitScreenDemoResponse): RingEvent[] {
  const ts = new Date().toISOString();
  const events: RingEvent[] = [];
  let seq = 0;
  const push = (event_type: RingEventType, data: Record<string, unknown>) => {
    events.push({ seq, event_type, timestamp: ts, data });
    seq += 1;
  };
  const topo = safeTopology(demo.topology, "linear");
  push("run_started", { mode: demo.mode });
  push("plan_ready", { topology: topo, agents: [...DEFAULT_ROLES] });
  push("step_started", { agent_role: "research" });
  push("step_completed", {
    agent_role: "research",
    preview: demo.source_text.slice(0, 140),
    latency_ms: 0,
    tokens_used: 0,
  });
  push("tier1_result", {
    agent_role: "research",
    status: "verified",
    statement: demo.source_text.slice(0, 140),
    evidence_snippet: demo.source_text.slice(0, 240),
  });
  push("step_started", { agent_role: "analysis" });
  push("step_completed", {
    agent_role: "analysis",
    preview: demo.agent_draft.slice(0, 140),
    latency_ms: demo.left_latency_ms,
    tokens_used: 0,
  });

  if (demo.right_detected) {
    push("tier1_result", {
      agent_role: "analysis",
      status: "rejected",
      statement: demo.agent_draft.slice(0, 160),
      evidence_snippet: demo.source_text.slice(0, 240),
      simulated: false,
    });
    push("root_cause_found", {
      root_agent: "analysis",
      root_kind: "numeric_or_source_mismatch",
      affected_agents: demo.right_rerun_agents.filter((r) => r !== "analysis"),
      preserved_agents: demo.right_preserved_agents,
      evidence_summary: "Agent draft did not match the trusted source text.",
      simulated: false,
    });
    push("fix_attempt", {
      step: 2,
      action_type: demo.right_healed ? "reground_source" : "soften_statement",
      status: demo.right_healed ? "grounded" : "softened",
      agent_role: "analysis",
      note: demo.right_healed
        ? "Re-grounded draft from exact trusted source snippet."
        : "No matching snippet found; softened claim honestly.",
      before_text: demo.agent_draft,
      after_text: demo.healed_output,
    });
    for (const rRole of demo.right_rerun_agents) {
      if (rRole === "analysis") continue;
      push("rerun_step", {
        agent_role: rRole,
        preserved_agents: demo.right_preserved_agents,
        affected_agents: demo.right_rerun_agents,
      });
    }
    push("reverified", {
      agent_role: "analysis",
      verified: demo.right_healed,
      before_text: demo.agent_draft,
      after_text: demo.healed_output,
    });
  } else {
    push("tier1_result", {
      agent_role: "analysis",
      status: "verified",
      statement: demo.agent_draft.slice(0, 160),
      evidence_snippet: demo.source_text.slice(0, 240),
    });
    push("step_started", { agent_role: "verification" });
    push("tier1_result", { agent_role: "verification", status: "verified" });
    push("step_started", { agent_role: "report" });
    push("tier1_result", { agent_role: "report", status: "verified" });
  }

  push("run_completed", {
    protection_status: demo.right_detected
      ? demo.right_healed
        ? "fixed_and_verified"
        : "provisional"
      : "clean",
    summary: {
      claimsChecked: 1,
      problemsFound: demo.right_detected ? 1 : 0,
      problemsFixed: demo.right_healed ? 1 : 0,
      preservedSteps: demo.right_preserved_agents,
      rerunSteps: demo.right_rerun_agents,
      totalLatencyMs: demo.right_latency_ms,
      totalTokens: 0,
      finalVerdict: demo.right_detected
        ? demo.right_healed
          ? "fixed_and_verified"
          : "provisional"
        : "clean",
      sentence: demo.right_detected
        ? demo.right_healed
          ? `Caught the mismatch, preserved ${demo.right_preserved_agents.join(", ") || "other steps"}, and re-grounded the draft from your source.`
          : "Caught the unsupported statement and softened it without guessing."
        : "Draft matched your trusted source cleanly — no problems found.",
    } satisfies RingSummary,
  });

  return events;
}

/**
 * Illustrated walkthrough shown ONLY from the idle "Watch how it works" button.
 * Always visibly badged "Illustration, not a real run".
 */
export function buildIllustrationEvents(): RingEvent[] {
  const ts = new Date().toISOString();
  const make = (seq: number, event_type: RingEventType, data: Record<string, unknown>): RingEvent => ({
    seq,
    event_type,
    timestamp: ts,
    data,
  });
  return [
    make(0, "run_started", { mode: "MOCK" }),
    make(1, "plan_ready", { topology: "linear", agents: [...DEFAULT_ROLES] }),
    make(2, "step_started", { agent_role: "research" }),
    make(3, "step_completed", {
      agent_role: "research",
      preview: "Source says revenue is $4.2M.",
    }),
    make(4, "tier1_result", {
      agent_role: "research",
      status: "verified",
      statement: "Revenue is $4.2M (illustration).",
      evidence_snippet: "Illustration source: Revenue is $4.2M.",
    }),
    make(5, "step_started", { agent_role: "analysis" }),
    make(6, "tier1_result", {
      agent_role: "analysis",
      status: "rejected",
      statement: "Revenue is $9.9M (illustration mistake).",
      evidence_snippet: "Illustration source: Revenue is $4.2M.",
    }),
    make(7, "root_cause_found", {
      root_agent: "analysis",
      root_kind: "numeric_mismatch",
      affected_agents: ["verification", "report"],
      preserved_agents: ["research"],
      evidence_summary: "Illustration: $9.9M disagrees with source $4.2M.",
    }),
    make(8, "fix_attempt", {
      step: 2,
      action_type: "reground_source",
      agent_role: "analysis",
      note: "Illustration: re-grounding $4.2M from source.",
      before_text: "Revenue is $9.9M.",
      after_text: "Revenue is $4.2M.",
    }),
    make(9, "rerun_step", {
      agent_role: "verification",
      affected_agents: ["verification", "report"],
      preserved_agents: ["research"],
    }),
    make(10, "rerun_step", {
      agent_role: "report",
      affected_agents: ["verification", "report"],
      preserved_agents: ["research"],
    }),
    make(11, "reverified", {
      agent_role: "analysis",
      verified: true,
      before_text: "Revenue is $9.9M.",
      after_text: "Revenue is $4.2M.",
    }),
    make(12, "run_completed", { protection_status: "fixed_and_verified" }),
  ];
}
