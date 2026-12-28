"""Failing-first tests for AgentGuard Core Fix & Hackathon Readiness (Items 1-5)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import select

from alembic import command
from app.core.config import AppEnvironment, RuntimeMode, Settings
from app.database.session import build_engine, build_session_factory
from app.models.entities import (
    AgentExecution,
    Claim,
    ClaimDependency,
    CustomerInput,
    Organization,
    OrganizationMember,
    UserProfile,
)
from app.services.customer_runner import execute_customer_run
from app.services.llm_gateway import LiteLLMGateway, ResponseCache
from app.services.planner_router import PlannedAgentStep
from app.services.tier1_verifier import MlSignals, Tier1MlModels, Tier1Verifier
from app.services.tier2_verifier import Tier2Verifier

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"


class _FakeCleanMl(Tier1MlModels):
    def __init__(self) -> None:
        super().__init__(enabled=False)

    def score(self, *, claim: str, premise: str) -> MlSignals:
        del claim, premise
        from app.schemas.core import NliLabel

        return MlSignals(
            similarity=0.88,
            nli_label=NliLabel.ENTAILMENT,
            nli_score=0.95,
            backend_used="hf_cpu",
        )


def _setup_db(
    tmp_path: Path, *, mode: RuntimeMode = RuntimeMode.MOCK
) -> tuple[Any, Settings, str, str]:
    db_file = tmp_path / "core_fix.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    settings = Settings(
        _env_file=None,
        app_env=AppEnvironment.TEST,
        app_mode=mode,
        local_only_mode=(mode == RuntimeMode.MOCK),
        database_url=SecretStr(db_url),
        gemini_api_key=SecretStr("fake-test-gemini-key-123456")
        if mode == RuntimeMode.LIVE
        else None,
        allow_same_provider_verifier=True,
    )
    prev = os.environ.get("ALEMBIC_DATABASE_URL")
    os.environ["ALEMBIC_DATABASE_URL"] = db_url
    try:
        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
        cfg.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(cfg, "head")
    finally:
        if prev is None:
            os.environ.pop("ALEMBIC_DATABASE_URL", None)
        else:
            os.environ["ALEMBIC_DATABASE_URL"] = prev
    engine = build_engine(settings)
    factory = build_session_factory(engine)
    assert factory is not None
    with factory() as db:
        org = Organization(name="CoreFix Org", slug="corefix-org")
        user = UserProfile(id="u-core-1", email="core@example.com")
        db.add_all([org, user])
        db.flush()
        db.add(OrganizationMember(org_id=org.id, user_id=user.id, role="admin"))
        db.commit()
        org_id = org.id
        user_id = user.id
    return factory, settings, org_id, user_id


def test_item1_mock_handoff_propagates_changed_upstream_output(tmp_path: Path) -> None:
    factory, settings, org_id, user_id = _setup_db(tmp_path, mode=RuntimeMode.MOCK)
    t1 = Tier1Verifier(ml_models=_FakeCleanMl())
    t2 = Tier2Verifier()

    def _run_with_research(marker: str) -> tuple[list[AgentExecution], str]:
        with factory() as db:
            ci = CustomerInput(
                org_id=org_id,
                created_by=user_id,
                run_kind="customer",
                task_text="Summarize Q3 Nova Retail revenue.",
                protection_level="standard",
                sources=[
                    {
                        "source_id": "s1",
                        "source_type": "user_input",
                        "label": "Q3 Report",
                        "text": "Nova Retail Q3 revenue reached $4.2M with 18,400 customers.",
                    }
                ],
            )
            db.add(ci)
            db.flush()

            def _hook(*, step: PlannedAgentStep, step_text: str, sources: Any) -> str:
                del sources
                if step.agent_role == "research":
                    return f"Nova Retail Q3 revenue reached $4.2M ({marker})."
                return step_text

            res = execute_customer_run(
                db=db,
                org_id=org_id,
                user_id=user_id,
                actor_role="customer",
                customer_input=ci,
                settings=settings,
                mode=RuntimeMode.MOCK,
                seed=1,
                token_budget=12_000,
                time_limit_seconds=60,
                tier1_verifier=t1,
                tier2_verifier=t2,
                extra_evidence_hook=_hook,
            )
            steps = list(
                db.execute(
                    select(AgentExecution)
                    .where(AgentExecution.workflow_execution_id == res.execution_id)
                    .order_by(AgentExecution.hop_index.asc())
                )
                .scalars()
                .all()
            )
            return steps, res.answer_text

    steps_a, ans_a = _run_with_research("channel-alpha")
    steps_b, ans_b = _run_with_research("channel-beta")

    assert len(steps_a) == 4
    assert steps_a[0].input_summary.get("received_from_agents") == []
    assert steps_a[1].input_summary.get("received_from_agents") == ["research"]
    assert steps_a[2].input_summary.get("received_from_agents") == ["research", "analysis"]
    assert steps_a[3].input_summary.get("received_from_agents") == [
        "research",
        "analysis",
        "verification",
    ]
    assert "channel-alpha" in steps_a[1].output_summary["text"]
    assert "channel-beta" in steps_b[1].output_summary["text"]
    assert "channel-alpha" in ans_a
    assert "channel-beta" in ans_b


def test_item1_live_handoff_passes_all_upstream_outputs_and_claims(tmp_path: Path) -> None:
    factory, settings, org_id, user_id = _setup_db(tmp_path, mode=RuntimeMode.LIVE)
    seen_prompts: list[str] = []

    def _fake_completion(**kwargs: Any) -> dict[str, Any]:
        sys_msg = str(kwargs["messages"][0]["content"])
        usr_msg = str(kwargs["messages"][1]["content"])
        if "upstream_agent" in sys_msg or "output_text" in sys_msg:
            idx = len(seen_prompts)
            seen_prompts.append(usr_msg)
            payload: dict[str, Any] = {
                "output_text": f"Agent-{idx} summary: Nova Retail Q3 revenue reached $4.2M."
            }
        else:
            payload = {
                "status": "verified",
                "numeric_check_passed": True,
                "evidence_anchored": True,
                "rationale": "Matches source evidence.",
            }
        return {
            "choices": [{"message": {"content": json.dumps(payload)}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
        }

    gateway = LiteLLMGateway(settings, cache=ResponseCache(), completion_fn=_fake_completion)
    t1 = Tier1Verifier(ml_models=_FakeCleanMl())
    t2 = Tier2Verifier(gateway=gateway, allow_same_provider=True)

    with factory() as db:
        ci = CustomerInput(
            org_id=org_id,
            created_by=user_id,
            run_kind="customer",
            task_text="Summarize Q3 Nova Retail revenue.",
            protection_level="standard",
            sources=[
                {
                    "source_id": "s1",
                    "source_type": "user_input",
                    "label": "Q3 Report",
                    "text": "Nova Retail Q3 revenue reached $4.2M.",
                }
            ],
        )
        db.add(ci)
        db.flush()
        res = execute_customer_run(
            db=db,
            org_id=org_id,
            user_id=user_id,
            actor_role="customer",
            customer_input=ci,
            settings=settings,
            mode=RuntimeMode.LIVE,
            seed=2,
            token_budget=12_000,
            time_limit_seconds=60,
            tier1_verifier=t1,
            tier2_verifier=t2,
            gateway=gateway,
        )
        claims = list(
            db.execute(select(Claim).where(Claim.workflow_execution_id == res.execution_id))
            .scalars()
            .all()
        )
        research_claim_id = next(c.id for c in claims if c.origin_agent == "research")
        analysis_claim_id = next(c.id for c in claims if c.origin_agent == "analysis")

    assert len(seen_prompts) == 4
    assert "upstream_agent:" not in seen_prompts[0]
    assert "upstream_agent:research" in seen_prompts[1]
    assert research_claim_id in seen_prompts[1]
    assert "upstream_agent:research" in seen_prompts[2]
    assert "upstream_agent:analysis" in seen_prompts[2]
    assert analysis_claim_id in seen_prompts[2]
    assert "upstream_agent:verification" in seen_prompts[3]


def test_item2_live_claim_map_uses_only_validated_declared_ids(tmp_path: Path) -> None:
    factory, settings, org_id, user_id = _setup_db(tmp_path, mode=RuntimeMode.LIVE)
    research_cid_holder: list[str] = []
    call_idx = 0

    def _fake_completion(**kwargs: Any) -> dict[str, Any]:
        nonlocal call_idx
        sys_msg = str(kwargs["messages"][0]["content"])
        usr_msg = str(kwargs["messages"][1]["content"])
        if "output_text" in sys_msg:
            if call_idx == 0:
                payload: dict[str, Any] = {
                    "output_text": "Nova Retail Q3 revenue reached $4.2M.",
                    "claims": [
                        {
                            "statement": "Nova Retail Q3 revenue reached $4.2M.",
                            "evidence_ids": ["s1", "forged-ev-id"],
                            "upstream_claim_ids": ["forged-other-run-cid"],
                        }
                    ],
                }
            else:
                # Extract real claim ID emitted by research from upstream block.
                import re

                m = re.search(r"\[([0-9a-f-]{36})\]", usr_msg)
                real_parent = m.group(1) if m else ""
                if real_parent and not research_cid_holder:
                    research_cid_holder.append(real_parent)
                payload = {
                    "output_text": "Nova Retail Q3 revenue reached $4.2M.",
                    "claims": [
                        {
                            "statement": "Nova Retail Q3 revenue reached $4.2M.",
                            "evidence_ids": ["s1"],
                            "upstream_claim_ids": (
                                [real_parent, "cross-org-fake-id"]
                                if call_idx == 1 and real_parent
                                else []
                            ),
                        }
                    ],
                }
            call_idx += 1
        else:
            payload = {
                "status": "verified",
                "numeric_check_passed": True,
                "evidence_anchored": True,
                "rationale": "Matches source evidence.",
            }
        return {
            "choices": [{"message": {"content": json.dumps(payload)}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
        }

    gateway = LiteLLMGateway(settings, cache=ResponseCache(), completion_fn=_fake_completion)
    t1 = Tier1Verifier(ml_models=_FakeCleanMl())
    t2 = Tier2Verifier(gateway=gateway, allow_same_provider=True)

    with factory() as db:
        ci = CustomerInput(
            org_id=org_id,
            created_by=user_id,
            run_kind="customer",
            task_text="Summarize Q3 Nova Retail revenue.",
            protection_level="standard",
            sources=[
                {
                    "source_id": "s1",
                    "source_type": "user_input",
                    "label": "Q3 Report",
                    "text": "Nova Retail Q3 revenue reached $4.2M.",
                }
            ],
        )
        db.add(ci)
        db.flush()
        res = execute_customer_run(
            db=db,
            org_id=org_id,
            user_id=user_id,
            actor_role="customer",
            customer_input=ci,
            settings=settings,
            mode=RuntimeMode.LIVE,
            seed=3,
            token_budget=12_000,
            time_limit_seconds=60,
            tier1_verifier=t1,
            tier2_verifier=t2,
            gateway=gateway,
        )
        deps = list(
            db.execute(
                select(ClaimDependency).where(
                    ClaimDependency.workflow_execution_id == res.execution_id
                )
            )
            .scalars()
            .all()
        )
        claims = list(
            db.execute(select(Claim).where(Claim.workflow_execution_id == res.execution_id))
            .scalars()
            .all()
        )

    assert len(research_cid_holder) == 1
    # Forged IDs dropped; steps 2/3 declaring [] get no blind prior_claim_ids[:2] edges.
    assert len(deps) == 1
    assert deps[0].parent_claim_id == research_cid_holder[0]
    r_claim = next(c for c in claims if c.origin_agent == "research")
    assert len(r_claim.evidence_ids) == 1
    assert "forged-ev-id" not in r_claim.evidence_ids


def test_item2_cycle_rejection_keeps_dag_acyclic() -> None:
    from app.services.customer_runner import validate_claim_map_edges

    edges, rejected = validate_claim_map_edges(
        child_claim_id="c1",
        declared_parent_ids=["c1", "c2", "missing"],
        valid_claim_ids={"c1", "c2"},
        existing_edges=[("c1", "c2")],
    )
    assert edges == []
    assert set(rejected) == {"c1", "c2", "missing"}
