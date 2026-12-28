"""Phase 11 Part B tests (MOCK fixtures): Fix Ladder, incidents, conflicts, 50+ clean tasks."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from alembic import command
from app.core.config import AppEnvironment, RuntimeMode, Settings
from app.database.session import build_engine, build_session_factory
from app.models.entities import (
    CustomerInput,
    IncidentReport,
    Organization,
    OrganizationMember,
    RecoveryOperation,
    RunPlan,
    UserProfile,
    VerificationResultRecord,
)
from app.schemas.core import NliLabel, TopologyType
from app.services.audit import verify_org_audit_chain
from app.services.customer_runner import execute_customer_run
from app.services.customer_telemetry import compute_customer_telemetry
from app.services.planner_router import PlannedAgentStep, RunPlanSchema
from app.services.recovery_agent import RecoveryAgent
from app.services.tier1_verifier import MlSignals, Tier1MlModels, Tier1Verifier
from app.services.tier2_verifier import Tier2Verifier

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"


class _CleanMlStub(Tier1MlModels):
    """Deterministic MOCK ML test fixture returning entailment."""

    def __init__(self) -> None:
        super().__init__(enabled=False)

    def score(self, *, claim: str, premise: str) -> MlSignals:
        del claim, premise
        return MlSignals(
            similarity=0.90,
            nli_label=NliLabel.ENTAILMENT,
            nli_score=0.92,
            backend_used="hf_cpu",
        )


def _setup_db(tmp_path: Path) -> tuple[sessionmaker[Any], Settings, str, str]:
    db_file = tmp_path / "part_b.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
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

    settings = Settings(
        _env_file=None,
        app_env=AppEnvironment.TEST,
        app_mode=RuntimeMode.MOCK,
        local_only_mode=True,
        database_url=SecretStr(db_url),
    )
    engine = build_engine(settings)
    factory = build_session_factory(engine)
    assert factory is not None
    with factory() as db:
        user = UserProfile(id="u-b1", email="b1@example.com", display_name="Cust B")
        org = Organization(id="org-b1", name="Org B", slug="org-b", plan="customer")
        db.add_all([user, org])
        db.flush()
        db.add(OrganizationMember(org_id=org.id, user_id=user.id, role="customer"))
        db.commit()
    return factory, settings, "org-b1", "u-b1"


def test_wrong_number_fixed_from_source_and_audit_chain_valid(tmp_path: Path) -> None:
    factory, settings, org_id, user_id = _setup_db(tmp_path)
    t1 = Tier1Verifier(ml_models=_CleanMlStub())
    t2 = Tier2Verifier()

    def _inject_bad_number(*, step: PlannedAgentStep, step_text: str, sources: Any) -> str:
        del sources
        if step.agent_role == "analysis":
            return "Quarterly revenue reached $99.9 million in Q3."
        return step_text

    with factory() as db:
        ci = CustomerInput(
            org_id=org_id,
            created_by=user_id,
            run_kind="customer",
            task_text="Report quarterly revenue metrics from the attached earnings note.",
            protection_level="strict",
            sources=[
                {
                    "source_id": "s1",
                    "source_type": "user_input",
                    "label": "Earnings",
                    "text": "Quarterly revenue reached $12.4 million in Q3.",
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
            mode=RuntimeMode.MOCK,
            seed=11,
            token_budget=12_000,
            time_limit_seconds=60,
            tier1_verifier=t1,
            tier2_verifier=t2,
            extra_evidence_hook=_inject_bad_number,
        )
        assert res.incident_id is not None
        assert res.protection_status == "fixed_and_verified"
        assert "12.4" in res.answer_text

        inc = db.get(IncidentReport, res.incident_id)
        assert inc is not None
        assert inc.root_cause_agent == "analysis"
        assert "research" in inc.preserved_steps or "extractor" in inc.preserved_steps
        assert len(inc.ladder_timeline) >= 3

        ops = (
            db.execute(select(RecoveryOperation).where(RecoveryOperation.org_id == org_id))
            .scalars()
            .all()
        )
        assert len(ops) == len(inc.ladder_timeline)
        assert verify_org_audit_chain(db, org_id).valid is True


def test_misread_input_reinstruct_fixes_plan(tmp_path: Path) -> None:
    factory, settings, org_id, user_id = _setup_db(tmp_path)
    t1 = Tier1Verifier(ml_models=_CleanMlStub())
    t2 = Tier2Verifier()

    bad_plan = RunPlanSchema(
        complexity="standard",
        topology=TopologyType.LINEAR,
        restated_request="Summarize notes.",  # drops entity 'Acme', number '$50,000', and 'table'
        requested_output="summary",
        max_hops=6,
        agents=[
            PlannedAgentStep(
                agent_role="research", step_order=0, instruction="Gather source facts."
            ),
            PlannedAgentStep(agent_role="report", step_order=1, instruction="Write short summary."),
        ],
    )
    with factory() as db:
        ci = CustomerInput(
            org_id=org_id,
            created_by=user_id,
            run_kind="customer",
            task_text="Compare Acme contracts above $50,000 in a table.",
            protection_level="standard",
            sources=[
                {
                    "source_id": "s1",
                    "source_type": "user_input",
                    "label": "Contracts",
                    "text": "Acme contracts above $50,000 require legal review by December 15.",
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
            mode=RuntimeMode.MOCK,
            seed=12,
            token_budget=12_000,
            time_limit_seconds=60,
            tier1_verifier=t1,
            tier2_verifier=t2,
            plan_override=bad_plan,
        )
        assert res.incident_id is not None
        inc = db.get(IncidentReport, res.incident_id)
        assert inc is not None
        assert any(step["action_type"] == "reinstruct" for step in inc.ladder_timeline)
        plan_row = db.execute(
            select(RunPlan).where(RunPlan.workflow_execution_id == res.execution_id)
        ).scalar_one()
        assert plan_row.alignment_check.get("reinstructed") is True


def test_unsupported_claim_softened_and_never_invented(tmp_path: Path) -> None:
    factory, settings, org_id, user_id = _setup_db(tmp_path)
    t1 = Tier1Verifier(ml_models=_CleanMlStub())
    t2 = Tier2Verifier()

    with factory() as db:
        ci = CustomerInput(
            org_id=org_id,
            created_by=user_id,
            run_kind="customer",
            task_text="State our exact 2030 European market share percentage.",
            protection_level="standard",
            sources=[],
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
            mode=RuntimeMode.MOCK,
            seed=13,
            token_budget=12_000,
            time_limit_seconds=60,
            tier1_verifier=t1,
            tier2_verifier=t2,
        )
        assert "The provided sources do not state" in res.answer_text
        assert res.incident_id is not None


def test_conflicting_sources_and_failed_reverify_end_provisional(tmp_path: Path) -> None:
    factory, settings, org_id, user_id = _setup_db(tmp_path)
    t1 = Tier1Verifier(ml_models=_CleanMlStub())
    t2 = Tier2Verifier()

    with factory() as db:
        ci = CustomerInput(
            org_id=org_id,
            created_by=user_id,
            run_kind="customer",
            task_text="Check quarterly revenue across both reports carefully.",
            protection_level="strict",
            sources=[
                {
                    "source_id": "s1",
                    "source_type": "user_input",
                    "label": "Report A",
                    "text": "Quarterly revenue reached $12.4 million in Q3.",
                },
                {
                    "source_id": "s2",
                    "source_type": "user_input",
                    "label": "Report B",
                    "text": "Quarterly revenue reached $15.8 million in Q3.",
                },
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
            mode=RuntimeMode.MOCK,
            seed=14,
            token_budget=12_000,
            time_limit_seconds=60,
            tier1_verifier=t1,
            tier2_verifier=t2,
        )
        assert res.protection_status == "provisional"
        assert "Provisional: could not be fully verified" in res.answer_text
        hr = (
            db.execute(
                select(VerificationResultRecord).where(
                    VerificationResultRecord.workflow_execution_id == res.execution_id,
                    VerificationResultRecord.tier == "human_review",
                )
            )
            .scalars()
            .all()
        )
        assert len(hr) >= 1

        # Forced re-verification failure must NEVER claim fixed_and_verified.
        ci2 = CustomerInput(
            org_id=org_id,
            created_by=user_id,
            run_kind="customer",
            task_text="Report quarterly revenue metrics from the attached earnings note.",
            protection_level="strict",
            sources=[
                {
                    "source_id": "s1",
                    "source_type": "user_input",
                    "label": "Earnings",
                    "text": "Quarterly revenue reached $12.4 million in Q3.",
                }
            ],
        )
        db.add(ci2)
        db.flush()

        def _bad(*, step: PlannedAgentStep, step_text: str, sources: Any) -> str:
            del sources
            return (
                "Quarterly revenue reached $99.9 million in Q3."
                if step.agent_role == "analysis"
                else step_text
            )

        res2 = execute_customer_run(
            db=db,
            org_id=org_id,
            user_id=user_id,
            actor_role="customer",
            customer_input=ci2,
            settings=settings,
            mode=RuntimeMode.MOCK,
            seed=15,
            token_budget=12_000,
            time_limit_seconds=60,
            tier1_verifier=t1,
            tier2_verifier=t2,
            extra_evidence_hook=_bad,
            force_reverification_fail=True,
        )
        assert res2.protection_status == "provisional"
        assert res2.protection_status != "fixed_and_verified"


def test_50_clean_tasks_zero_incidents_and_recovery_agent_refuses(tmp_path: Path) -> None:
    # Recovery Agent directly refuses when no findings exist.
    assessment = RecoveryAgent().assess(findings=[])
    assert assessment.should_open_incident is False
    assert assessment.recommended_action == "none"

    factory, settings, org_id, user_id = _setup_db(tmp_path)
    t1 = Tier1Verifier(ml_models=_CleanMlStub())
    t2 = Tier2Verifier()

    with factory() as db:
        for i in range(52):
            if i < 18:
                task = f"Summarize policy item {i}."
                prot = "standard"
                srcs = [
                    {
                        "source_id": f"s-{i}",
                        "source_type": "user_input",
                        "label": "Note",
                        "text": f"Policy item {i} mandates annual internal security checks.",
                    }
                ]
            elif i < 36:
                task = f"Summarize financial metric {i} from the quarterly note."
                prot = "standard"
                srcs = [
                    {
                        "source_id": f"s-{i}",
                        "source_type": "user_input",
                        "label": "Report",
                        "text": f"Quarterly metric {i} totaled $12.5 million with steady growth.",
                    }
                ]
            else:
                task = f"Audit compliance risk and strategy summary {i} from both notes."
                prot = "strict"
                srcs = [
                    {
                        "source_id": f"sa-{i}",
                        "source_type": "user_input",
                        "label": "Policy A",
                        "text": f"Audit requirement {i} mandates annual SOC reviews in December.",
                    },
                    {
                        "source_id": f"sb-{i}",
                        "source_type": "user_input",
                        "label": "Policy B",
                        "text": f"Strategy summary {i} prioritizes reliability and uptime.",
                    },
                ]
            ci = CustomerInput(
                org_id=org_id,
                created_by=user_id,
                run_kind="customer",
                task_text=task,
                protection_level=prot,
                sources=srcs,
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
                mode=RuntimeMode.MOCK,
                seed=200 + i,
                token_budget=12_000,
                time_limit_seconds=60,
                tier1_verifier=t1,
                tier2_verifier=t2,
            )
            assert res.incident_id is None, f"False incident on clean task {i}: {task}"
            assert res.protection_status == "clean"
            assert res.calm_message is not None

        incidents = (
            db.execute(select(IncidentReport).where(IncidentReport.org_id == org_id))
            .scalars()
            .all()
        )
        assert incidents == []
        tel = compute_customer_telemetry(db, org_id, run_kind="customer")
        assert tel["total_runs"] == 52
        assert tel["incidents"] == 0
        assert tel["false_positive_rate"] == 0.0
        assert verify_org_audit_chain(db, org_id).valid is True


def test_live_customer_run_hands_off_prior_agent_output_as_untrusted_data(tmp_path: Path) -> None:
    import json

    from pydantic import SecretStr

    from app.models.entities import AgentExecution
    from app.services.llm_gateway import LiteLLMGateway, ResponseCache

    factory, settings, org_id, user_id = _setup_db(tmp_path)
    live_settings = settings.model_copy(
        update={
            "app_mode": RuntimeMode.LIVE,
            "local_only_mode": False,
            "gemini_api_key": SecretStr("fake-unit-test-gemini-key-123456"),
        }
    )
    seen_prompts: list[tuple[str, str]] = []

    def _fake_completion(**kwargs: Any) -> dict[str, Any]:
        msgs = kwargs["messages"]
        sys_msg = str(msgs[0]["content"])
        usr_msg = str(msgs[1]["content"])
        step_idx = len(seen_prompts)
        seen_prompts.append((sys_msg, usr_msg))
        out_text = f"Step {step_idx} verified fact: Quarterly revenue was $12.4 million."
        return {
            "choices": [{"message": {"content": json.dumps({"output_text": out_text})}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
        }

    gateway = LiteLLMGateway(live_settings, cache=ResponseCache(), completion_fn=_fake_completion)
    t1 = Tier1Verifier(ml_models=_CleanMlStub())
    t2 = Tier2Verifier(gateway=gateway, allow_same_provider=True)

    with factory() as db:
        ci = CustomerInput(
            org_id=org_id,
            created_by=user_id,
            run_kind="customer",
            task_text="Summarize Q3 revenue metrics from the earnings note.",
            protection_level="standard",
            sources=[
                {
                    "source_id": "s1",
                    "source_type": "user_input",
                    "label": "Earnings",
                    "text": "Quarterly revenue was $12.4 million.",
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
            settings=live_settings,
            mode=RuntimeMode.LIVE,
            seed=7,
            token_budget=12_000,
            time_limit_seconds=60,
            tier1_verifier=t1,
            tier2_verifier=t2,
            gateway=gateway,
        )
        assert len(seen_prompts) == 4
        # Step 0 receives no upstream agent block.
        assert "upstream_agent:" not in seen_prompts[0][1]
        # Steps 1..3 each receive upstream agent outputs wrapped as UNTRUSTED_DATA.
        assert "<<<UNTRUSTED_DATA" in seen_prompts[1][1]
        assert "upstream_agent:research" in seen_prompts[1][1]
        assert "Step 0 verified fact: Quarterly revenue was $12.4 million." in seen_prompts[1][1]
        assert "upstream_agent:analysis" in seen_prompts[2][1]
        assert "Step 1 verified fact: Quarterly revenue was $12.4 million." in seen_prompts[2][1]
        assert "upstream_agent:verification" in seen_prompts[3][1]
        assert "Step 2 verified fact: Quarterly revenue was $12.4 million." in seen_prompts[3][1]

        steps = (
            db.execute(
                select(AgentExecution)
                .where(AgentExecution.workflow_execution_id == res.execution_id)
                .order_by(AgentExecution.hop_index.asc())
            )
            .scalars()
            .all()
        )
        assert [s.input_summary["received_from_agent"] for s in steps] == [
            None,
            "research",
            "analysis",
            "verification",
        ]
