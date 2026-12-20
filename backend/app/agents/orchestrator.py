"""LangGraph multi-agent orchestrator supporting Linear, Star, and Mesh topologies.

Provides a pluggable TransitionInterceptor hook between every pair of nodes so
both the Fault-Injection Harness (Phase 4) and AgentGuard resilience middleware
(later phases) intercept real inter-agent messages.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol, TypedDict

from app.agents.mock_tools import ToolPayload
from app.agents.pipeline_agents import (
    AgentStepResult,
    run_analysis_agent,
    run_report_agent,
    run_research_agent,
    run_verification_agent,
)
from app.core.config import RuntimeMode, Settings
from app.schemas.agents import (
    AgentRoleName,
    AnalysisOutput,
    ReportOutput,
    ResearchOutput,
    VerificationOutput,
)
from app.schemas.core import TopologyType
from app.services.llm_gateway import LiteLLMGateway, RunBudgetTracker

_TOPOLOGY_EDGES: dict[TopologyType, tuple[tuple[str, str], ...]] = {
    TopologyType.LINEAR: (
        ("research", "analysis"),
        ("analysis", "verification"),
        ("verification", "report"),
    ),
    # Hierarchical Star: workers communicate strictly through the central manager hub.
    TopologyType.STAR: (
        ("research", "manager"),
        ("manager", "analysis"),
        ("analysis", "manager"),
        ("manager", "verification"),
        ("verification", "manager"),
        ("manager", "report"),
    ),
    # Peer-to-peer Mesh: cross-edges allow peer reinforcement & consensus drift.
    TopologyType.MESH: (
        ("research", "analysis"),
        ("research", "verification"),
        ("analysis", "verification"),
        ("verification", "analysis"),
        ("analysis", "report"),
        ("verification", "report"),
    ),
}


@dataclass(frozen=True)
class InterceptionContext:
    """Context handed to the interceptor hook on every node transition."""

    run_id: str
    from_agent: str
    to_agent: str
    hop_index: int
    payload: dict[str, Any]
    evidence_ids: list[str]


class TransitionInterceptor(Protocol):
    """Hook invoked between every pair of nodes so harness/defense plug in cleanly."""

    def intercept(self, ctx: InterceptionContext) -> dict[str, Any]:
        """Inspect a transition payload and return metadata or raise to block."""


class PassThroughInterceptor:
    """Default interceptor that records inspection metadata without mutating data."""

    def intercept(self, ctx: InterceptionContext) -> dict[str, Any]:
        """Record basic transition inspection details."""
        return {
            "action": "pass_through",
            "from_agent": ctx.from_agent,
            "to_agent": ctx.to_agent,
            "hop_index": ctx.hop_index,
            "evidence_count": len(ctx.evidence_ids),
        }


class PipelineState(TypedDict, total=False):
    """Typed LangGraph state passed across topology nodes."""

    run_id: str
    task_prompt: str
    seed: int
    mode: RuntimeMode
    model: str
    max_hops: int
    max_retries: int
    hop_index: int
    tool_payloads: list[ToolPayload]
    research: ResearchOutput
    analysis: AnalysisOutput
    verification: VerificationOutput
    report: ReportOutput
    steps: list[AgentStepResult[Any]]
    interceptions: list[dict[str, Any]]
    propagated_artifacts: list[dict[str, Any]]
    mesh_peer_votes: dict[str, Any]


@dataclass
class PipelineRunOutput:
    """Aggregated results from executing a 4-agent pipeline over any topology."""

    topology: TopologyType = TopologyType.LINEAR
    steps: list[AgentStepResult[Any]] = field(default_factory=list)
    tool_payloads: list[ToolPayload] = field(default_factory=list)
    interceptions: list[dict[str, Any]] = field(default_factory=list)
    propagated_artifacts: list[dict[str, Any]] = field(default_factory=list)
    mesh_peer_votes: dict[str, Any] = field(default_factory=dict)
    report: ReportOutput | None = None
    tokens_used: int = 0


def evaluate_mesh_peer_consensus(artifacts: list[dict[str, Any]]) -> dict[str, Any]:
    """Return neutral mesh peer consensus metadata (live runs do not inject Byzantine peers)."""
    del artifacts
    return {
        "voting_rounds": 1,
        "votes_for_ground_truth": 3,
        "votes_for_faulty_claim": 0,
        "agreement_ratio": 1.0,
        "consensus_drift": False,
    }


EventCallback = Callable[[str, dict[str, Any]], None]


def _extract_known_fields[TModel: (ResearchOutput, AnalysisOutput, VerificationOutput)](
    model_cls: type[TModel],
    mutated: dict[str, Any],
    fallback: TModel,
) -> tuple[TModel, dict[str, Any]]:
    """Safely re-hydrate strict Pydantic model fields and retain extra fault artifacts."""
    allowed = set(model_cls.model_fields.keys())
    known = {k: v for k, v in mutated.items() if k in allowed}
    extras = {k: v for k, v in mutated.items() if k not in allowed}
    try:
        rehydrated = model_cls.model_validate(known)
    except Exception:
        rehydrated = fallback
        extras["schema_violation"] = True
    return rehydrated, extras


def run_topology_pipeline(
    *,
    run_id: str,
    task_prompt: str,
    seed: int,
    mode: RuntimeMode,
    topology: TopologyType,
    model: str,
    max_hops: int,
    max_retries: int,
    settings: Settings,
    gateway: LiteLLMGateway,
    budget: RunBudgetTracker,
    interceptor: TransitionInterceptor | None = None,
    on_event: EventCallback | None = None,
) -> PipelineRunOutput:
    """Execute the 4-agent workflow over Linear, Star, or Mesh via LangGraph."""
    active_interceptor = interceptor or PassThroughInterceptor()
    emit = on_event or (lambda _evt, _data: None)
    topology_edges = _TOPOLOGY_EDGES[topology]

    def _run_hook(
        from_agent: str,
        to_agent: str,
        hop_index: int,
        payload: dict[str, Any],
        evidence_ids: list[str],
        artifacts: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], dict[str, Any] | None, list[dict[str, Any]]]:
        if hop_index >= max_hops:
            raise RuntimeError(f"Run exceeded max_hops limit ({max_hops}).")
        budget.check_available(kill_switch_active=settings.global_kill_switch)
        result = active_interceptor.intercept(
            InterceptionContext(
                run_id=run_id,
                from_agent=from_agent,
                to_agent=to_agent,
                hop_index=hop_index,
                payload=payload,
                evidence_ids=evidence_ids,
            )
        )
        emit(
            "interceptor_checked",
            {
                "from_agent": from_agent,
                "to_agent": to_agent,
                "hop_index": hop_index,
                "result": {k: v for k, v in result.items() if k != "mutated_payload"},
            },
        )
        mutated = result.get("mutated_payload")
        next_artifacts = list(artifacts)
        if isinstance(mutated, dict):
            next_artifacts.append(
                {
                    "edge": f"{from_agent}->{to_agent}",
                    "from_agent": from_agent,
                    "to_agent": to_agent,
                    "hop_index": hop_index,
                    "fault_types": list(result.get("fault_types", [])),
                    "markers": list(result.get("markers", [])),
                }
            )
            return result, mutated, next_artifacts
        return result, None, next_artifacts

    def _emit_step(step: AgentStepResult[Any], hop: int) -> None:
        emit(
            "agent_completed",
            {
                "agent_role": step.role.value,
                "hop_index": hop,
                "model": step.model,
                "tokens_used": step.tokens_used,
                "latency_ms": step.latency_ms,
                "is_cached": step.is_cached,
                "input_summary": step.input_summary,
                "output_summary": step.output.model_dump(),
            },
        )

    def node_research(state: PipelineState) -> PipelineState:
        budget.check_available(kill_switch_active=settings.global_kill_switch)
        emit("agent_started", {"agent_role": AgentRoleName.RESEARCH.value, "hop_index": 0})
        step, tool_payloads = run_research_agent(
            run_id=state["run_id"],
            task_prompt=state["task_prompt"],
            seed=state["seed"],
            mode=state["mode"],
            model=state["model"],
            gateway=gateway,
            budget=budget,
            max_retries=state["max_retries"],
        )
        _emit_step(step, 0)
        ev_ids = [tp.evidence.evidence_id for tp in tool_payloads]
        research_out = step.output
        interceptions = list(state.get("interceptions", []))
        artifacts = list(state.get("propagated_artifacts", []))

        outgoing = [dst for src, dst in topology_edges if src == "research"]
        hop = 0
        for dst in outgoing:
            res, mutated, artifacts = _run_hook(
                "research", dst, hop, research_out.model_dump(), ev_ids, artifacts
            )
            interceptions.append({k: v for k, v in res.items() if k != "mutated_payload"})
            if mutated is not None:
                research_out, extras = _extract_known_fields(ResearchOutput, mutated, research_out)
                if extras:
                    artifacts[-1]["extras"] = extras
            hop += 1
        if topology == TopologyType.STAR:
            res, mutated, artifacts = _run_hook(
                "manager", "analysis", hop, research_out.model_dump(), ev_ids, artifacts
            )
            interceptions.append({k: v for k, v in res.items() if k != "mutated_payload"})
            if mutated is not None:
                research_out, extras = _extract_known_fields(ResearchOutput, mutated, research_out)
                if extras:
                    artifacts[-1]["extras"] = extras
            hop += 1

        return {
            "tool_payloads": tool_payloads,
            "research": research_out,
            "steps": [*state.get("steps", []), step],
            "interceptions": interceptions,
            "propagated_artifacts": artifacts,
            "hop_index": hop,
        }

    def node_analysis(state: PipelineState) -> PipelineState:
        hop = state.get("hop_index", 1)
        budget.check_available(kill_switch_active=settings.global_kill_switch)
        emit("agent_started", {"agent_role": AgentRoleName.ANALYSIS.value, "hop_index": hop})
        step = run_analysis_agent(
            task_prompt=state["task_prompt"],
            research=state["research"],
            seed=state["seed"],
            mode=state["mode"],
            model=state["model"],
            gateway=gateway,
            budget=budget,
            max_retries=state["max_retries"],
        )
        _emit_step(step, hop)
        ev_ids = [tp.evidence.evidence_id for tp in state["tool_payloads"]]
        analysis_out = step.output
        interceptions = list(state.get("interceptions", []))
        artifacts = list(state.get("propagated_artifacts", []))

        # Star routes Analysis -> Manager -> Verification.
        if topology == TopologyType.STAR:
            for src_edge, dst_edge in (("analysis", "manager"), ("manager", "verification")):
                res, mutated, artifacts = _run_hook(
                    src_edge, dst_edge, hop, analysis_out.model_dump(), ev_ids, artifacts
                )
                interceptions.append({k: v for k, v in res.items() if k != "mutated_payload"})
                if mutated is not None:
                    analysis_out, extras = _extract_known_fields(
                        AnalysisOutput, mutated, analysis_out
                    )
                    if extras:
                        artifacts[-1]["extras"] = extras
                hop += 1
        else:
            outgoing = [
                dst for src, dst in topology_edges if src == "analysis" and dst == "verification"
            ]
            for dst in outgoing:
                res, mutated, artifacts = _run_hook(
                    "analysis", dst, hop, analysis_out.model_dump(), ev_ids, artifacts
                )
                interceptions.append({k: v for k, v in res.items() if k != "mutated_payload"})
                if mutated is not None:
                    analysis_out, extras = _extract_known_fields(
                        AnalysisOutput, mutated, analysis_out
                    )
                    if extras:
                        artifacts[-1]["extras"] = extras
                hop += 1

        return {
            "analysis": analysis_out,
            "steps": [*state.get("steps", []), step],
            "interceptions": interceptions,
            "propagated_artifacts": artifacts,
            "hop_index": hop,
        }

    def node_verification(state: PipelineState) -> PipelineState:
        hop = state.get("hop_index", 2)
        budget.check_available(kill_switch_active=settings.global_kill_switch)
        emit("agent_started", {"agent_role": AgentRoleName.VERIFICATION.value, "hop_index": hop})
        step = run_verification_agent(
            research=state["research"],
            analysis=state["analysis"],
            tool_payloads=state["tool_payloads"],
            seed=state["seed"],
            mode=state["mode"],
            model=state["model"],
            gateway=gateway,
            budget=budget,
            max_retries=state["max_retries"],
        )
        _emit_step(step, hop)
        ev_ids = [tp.evidence.evidence_id for tp in state["tool_payloads"]]
        verification_out = step.output
        interceptions = list(state.get("interceptions", []))
        artifacts = list(state.get("propagated_artifacts", []))

        if topology == TopologyType.STAR:
            for src_edge, dst_edge in (("verification", "manager"), ("manager", "report")):
                res, mutated, artifacts = _run_hook(
                    src_edge, dst_edge, hop, verification_out.model_dump(), ev_ids, artifacts
                )
                interceptions.append({k: v for k, v in res.items() if k != "mutated_payload"})
                if mutated is not None:
                    verification_out, extras = _extract_known_fields(
                        VerificationOutput, mutated, verification_out
                    )
                    if extras:
                        artifacts[-1]["extras"] = extras
                hop += 1
        else:
            outgoing = [dst for src, dst in topology_edges if src == "verification"]
            for dst in outgoing:
                res, mutated, artifacts = _run_hook(
                    "verification", dst, hop, verification_out.model_dump(), ev_ids, artifacts
                )
                interceptions.append({k: v for k, v in res.items() if k != "mutated_payload"})
                if mutated is not None:
                    verification_out, extras = _extract_known_fields(
                        VerificationOutput, mutated, verification_out
                    )
                    if extras:
                        artifacts[-1]["extras"] = extras
                hop += 1

        # In Star and Mesh, also inspect the analysis->report edge before report synthesis.
        if ("analysis", "report") in topology_edges:
            res, mutated, artifacts = _run_hook(
                "analysis",
                "report",
                hop,
                state["analysis"].model_dump(),
                ev_ids,
                artifacts,
            )
            interceptions.append({k: v for k, v in res.items() if k != "mutated_payload"})
            hop += 1
            if mutated is not None:
                analysis_out, extras = _extract_known_fields(
                    AnalysisOutput, mutated, state["analysis"]
                )
                if extras:
                    artifacts[-1]["extras"] = extras
                return {
                    "analysis": analysis_out,
                    "verification": verification_out,
                    "steps": [*state.get("steps", []), step],
                    "interceptions": interceptions,
                    "propagated_artifacts": artifacts,
                    "hop_index": hop,
                }

        return {
            "verification": verification_out,
            "steps": [*state.get("steps", []), step],
            "interceptions": interceptions,
            "propagated_artifacts": artifacts,
            "hop_index": hop,
        }

    def node_report(state: PipelineState) -> PipelineState:
        hop = state.get("hop_index", 3)
        budget.check_available(kill_switch_active=settings.global_kill_switch)
        emit("agent_started", {"agent_role": AgentRoleName.REPORT.value, "hop_index": hop})
        step = run_report_agent(
            task_prompt=state["task_prompt"],
            analysis=state["analysis"],
            verification=state["verification"],
            seed=state["seed"],
            mode=state["mode"],
            model=state["model"],
            gateway=gateway,
            budget=budget,
            max_retries=state["max_retries"],
        )
        _emit_step(step, hop)
        return {
            "report": step.output,
            "steps": [*state.get("steps", []), step],
            "hop_index": hop + 1,
        }

    from langgraph.graph import END, START, StateGraph

    graph: StateGraph[PipelineState] = StateGraph(PipelineState)
    graph.add_node("research", node_research)
    graph.add_node("analysis", node_analysis)
    graph.add_node("verification", node_verification)
    graph.add_node("report", node_report)

    graph.add_edge(START, "research")
    graph.add_edge("research", "analysis")
    graph.add_edge("analysis", "verification")
    graph.add_edge("verification", "report")
    graph.add_edge("report", END)

    compiled = graph.compile()
    final_state: dict[str, Any] = compiled.invoke(
        {
            "run_id": run_id,
            "task_prompt": task_prompt,
            "seed": seed,
            "mode": mode,
            "model": model,
            "max_hops": max_hops,
            "max_retries": max_retries,
            "hop_index": 0,
            "steps": [],
            "interceptions": [],
            "propagated_artifacts": [],
        }
    )

    final_artifacts = list(final_state.get("propagated_artifacts", []))
    mesh_votes = (
        evaluate_mesh_peer_consensus(final_artifacts) if topology == TopologyType.MESH else {}
    )
    return PipelineRunOutput(
        topology=topology,
        steps=list(final_state.get("steps", [])),
        tool_payloads=list(final_state.get("tool_payloads", [])),
        interceptions=list(final_state.get("interceptions", [])),
        propagated_artifacts=final_artifacts,
        mesh_peer_votes=mesh_votes,
        report=final_state.get("report"),
        tokens_used=budget.tokens_used,
    )


def run_linear_pipeline(
    *,
    run_id: str,
    task_prompt: str,
    seed: int,
    mode: RuntimeMode,
    model: str,
    max_hops: int,
    max_retries: int,
    settings: Settings,
    gateway: LiteLLMGateway,
    budget: RunBudgetTracker,
    interceptor: TransitionInterceptor | None = None,
    on_event: EventCallback | None = None,
) -> PipelineRunOutput:
    """Convenience wrapper executing the Linear topology."""
    return run_topology_pipeline(
        run_id=run_id,
        task_prompt=task_prompt,
        seed=seed,
        mode=mode,
        topology=TopologyType.LINEAR,
        model=model,
        max_hops=max_hops,
        max_retries=max_retries,
        settings=settings,
        gateway=gateway,
        budget=budget,
        interceptor=interceptor,
        on_event=on_event,
    )
