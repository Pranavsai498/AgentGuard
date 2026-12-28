"""Failing-first tests for Item 4: real downstream agent rerun & re-verification."""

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
    AgentExecution,
    Claim,
    CustomerInput,
    IncidentReport,
    Organization,
    OrganizationMember,
    UserProfile,
)
from app.schemas.core import NliLabel
from app.services.customer_runner import execute_customer_run
from app.services.execution_events import ExecutionBroker
from app.services.planner_router import PlannedAgentStep
from app.services.tier1_verifier import MlSignals, Tier1MlModels, Tier1Verifier
from app.services.tier2_verifier import Tier2Verifier

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"


class _CleanMlStub(Tier1MlModels):
    def __init__(self) -> None:
        super().__init__(enabled=False)

    def score(self, *, claim: str, premise: str) -> MlSignals:
        del claim, premise
        return MlSignals(
            similarity=0.92,
            nli_label=NliLabel.ENTAILMENT,
            nli_score=0.94,
            backend_used="hf_cpu",
        )


def _setup_db(tmp_path: Path) -> tuple[sessionmaker[Any], Settings, str, str]:
    db_file = tmp_path / "real_repair.db"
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
        user = UserProfile(id="u-r1", email="r1@example.com", display_name="Repair User")
        org = Organization(id="org-r1", name="Org Repair", slug="org-r1", plan="customer")
        db.add_all([user, org])
        db.flush()
        db.add(OrganizationMember(org_id=org.id, user_id=user.id, role="customer"))
        db.commit()
    return factory, settings, "org-r1", "u-r1"


def test_real_repair_reruns_only_descendant_agents_and_persists_attempts(
    tmp_path: Path,
) -> None:
    """Repairing an analysis mistake MUST re-execute verification & report (NOT research)."""
    factory, settings, org_id, user_id = _setup_db(tmp_path)
    broker = ExecutionBroker()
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
            seed=21,
            token_budget=12_000,
            time_limit_seconds=60,
            tier1_verifier=t1,
            tier2_verifier=t2,
            broker=broker,
            extra_evidence_hook=_inject_bad_number,
        )
        assert res.incident_id is not None
        assert res.protection_status == "fixed_and_verified"
        assert "$12.4 million" in res.answer_text
        assert "$99.9" not in res.answer_text

        # Real attempt_number=2 rows MUST exist for verification & report, NOT research.
        attempts = (
            db.execute(
                select(AgentExecution)
                .where(AgentExecution.workflow_execution_id == res.execution_id)
                .order_by(AgentExecution.attempt_number.asc(), AgentExecution.hop_index.asc())
            )
            .scalars()
            .all()
        )
        rerun_rows = [a for a in attempts if a.attempt_number >= 2]
        assert [a.agent_role for a in rerun_rows] == ["verification", "report"]
        assert "research" not in [a.agent_role for a in rerun_rows]
        assert all("$12.4 million" in str(a.output_summary.get("text", "")) for a in rerun_rows)

        # SSE rerun_step events must match the genuinely re-executed downstream agents in order.
        events, _done = broker.read_since(res.execution_id, 0)
        rerun_events = [e.data["agent_role"] for e in events if e.event_type == "rerun_step"]
        assert rerun_events == ["verification", "report"]

        # Original pre-repair statements must be preserved in run_metadata for Reject rollback.
        from app.models.entities import WorkflowExecution

        exec_row = db.get(WorkflowExecution, res.execution_id)
        assert exec_row is not None
        originals = exec_row.run_metadata.get("original_claims", {})
        assert any("$99.9 million" in str(v) for v in originals.values())

        inc = db.get(IncidentReport, res.incident_id)
        assert inc is not None
        assert inc.root_cause_agent == "analysis"
        assert "research" in inc.preserved_steps

        claims = (
            db.execute(select(Claim).where(Claim.workflow_execution_id == res.execution_id))
            .scalars()
            .all()
        )
        assert all(c.verification_status == "verified" for c in claims)


def test_real_repair_failed_reverification_says_could_not_verify(tmp_path: Path) -> None:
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
            seed=22,
            token_budget=12_000,
            time_limit_seconds=60,
            tier1_verifier=t1,
            tier2_verifier=t2,
            extra_evidence_hook=_inject_bad_number,
            force_reverification_fail=True,
        )
        assert res.protection_status == "provisional"
        assert "Could not verify" in res.answer_text
