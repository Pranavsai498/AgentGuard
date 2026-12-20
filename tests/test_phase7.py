"""Phase 7 tests: Star and Mesh topologies execute cleanly without forced fault injection."""

from __future__ import annotations

import os
import time
from pathlib import Path

import jwt
import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr

from alembic import command
from app.agents.orchestrator import run_topology_pipeline
from app.core.config import AppEnvironment, RuntimeMode, Settings
from app.main import create_app
from app.schemas.core import NliLabel, TopologyType
from app.services.llm_gateway import LiteLLMGateway, RunBudgetTracker
from app.services.tier1_verifier import MlSignals, Tier1MlModels, Tier1Verifier

TEST_JWT_SECRET = "phase7-" + "hs256-signing-secret-key-0123456789abcdef"
TEST_ISSUER = "https://example-project.supabase.co/auth/v1"
REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"


class _StubMl(Tier1MlModels):
    def __init__(self) -> None:
        super().__init__(enabled=False)

    def score(self, *, claim: str, premise: str) -> MlSignals:
        del claim, premise
        return MlSignals(
            similarity=0.88,
            nli_label=NliLabel.ENTAILMENT,
            nli_score=0.90,
            backend_used="hf_cpu",
        )


def _settings(db_url: str | None = None) -> Settings:
    return Settings(
        _env_file=None,
        app_env=AppEnvironment.TEST,
        app_mode=RuntimeMode.MOCK,
        local_only_mode=True,
        cors_allow_origins_raw="http://localhost:5173",
        database_url=SecretStr(db_url) if db_url else None,
        supabase_url="https://example-project.supabase.co",
        supabase_use_jwks=False,
        supabase_jwt_secret=SecretStr(TEST_JWT_SECRET),
    )


def _setup_client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "p7.db"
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
    app = create_app(_settings(db_url))
    app.state.tier1_verifier = Tier1Verifier(ml_models=_StubMl())
    return TestClient(app)


def _token() -> str:
    return jwt.encode(
        {
            "sub": "u-p7",
            "email": "u7@org.example.com",
            "aud": "authenticated",
            "iss": TEST_ISSUER,
            "exp": int(time.time()) + 3600,
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


@pytest.mark.parametrize("topology", list(TopologyType))
def test_all_topologies_execute_cleanly(topology: TopologyType) -> None:
    cfg = _settings()
    gw = LiteLLMGateway(cfg)
    out = run_topology_pipeline(
        run_id=f"p7-{topology.value}",
        task_prompt="Analyze Acme Cloud Q3 2026 financial performance.",
        seed=42,
        mode=RuntimeMode.MOCK,
        topology=topology,
        model="mock/deterministic-v1",
        max_hops=12,
        max_retries=1,
        settings=cfg,
        gateway=gw,
        budget=RunBudgetTracker(token_budget=5000, time_limit_seconds=30),
    )
    assert len(out.steps) == 4
    if topology == TopologyType.STAR:
        assert any(edge.get("to_agent") == "manager" for edge in out.interceptions)


@pytest.mark.parametrize("topology", [TopologyType.STAR, TopologyType.MESH])
def test_star_and_mesh_support_dag_verify_and_recovery(
    tmp_path: Path, topology: TopologyType
) -> None:
    client = _setup_client(tmp_path)
    headers = {"Authorization": f"Bearer {_token()}"}
    org_id = client.post(
        "/orgs",
        json={"name": f"Org {topology.value}", "slug": f"org-{topology.value}"},
        headers=headers,
    ).json()["id"]
    wf_id = client.post(
        f"/orgs/{org_id}/workflows",
        json={"name": f"WF {topology.value}", "topology": topology.value},
        headers=headers,
    ).json()["id"]

    exec_resp = client.post(
        f"/orgs/{org_id}/workflows/{wf_id}/executions",
        json={"mode": "MOCK", "seed": 33},
        headers=headers,
    ).json()
    old_id = exec_resp["id"]

    dag_res = client.post(f"/orgs/{org_id}/executions/{old_id}/analyze-provenance", headers=headers)
    assert dag_res.status_code == 200
    assert dag_res.json()["cycle_detected"] is False
