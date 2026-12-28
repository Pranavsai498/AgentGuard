# AgentGuard

**Real-Life Verification, Claim Provenance, and Self-Healing Platform for Multi-Agent AI Systems**

Multi-agent pipelines (`Research -> Analysis -> Verification -> Report`) fail when one agent's
mistake, unit/scale drift, wrong date, unsupported claim, or prompt-injected source spreads into
the final answer. AgentGuard verifies outputs against **your real sources** — customer runs **never**
inject faults — and repairs only grounded mistakes:

`PLAN -> HANDOFF -> EXTRACT & CLAIM MAP -> VERIFY (T1 + T2) -> REAL REPAIR & RERUN -> REVIEW -> AUDIT`

## How AgentGuard Actually Executes

- **Customer pipeline (`backend/app/services/customer_runner.py`):** runs a direct sequential
  handoff loop in both `MOCK` and `LIVE` mode. Every agent receives the task, raw sources, and
  all upstream agents' outputs + `[claim_id] statement` wrapped inside `<<<UNTRUSTED_DATA ...>>>`.
  DAG edges in `ClaimDependency` come strictly from validated `upstream_claim_ids` and
  `evidence_ids` (no cycles, no cross-run IDs, no `prior[:2]` fallback).
- **Lab orchestration (`backend/app/agents/orchestrator.py`):** compiles and invokes a
  `langgraph.graph.StateGraph(PipelineState)` with `linear`, `star`, and `mesh` edge metadata.
- **Fact Checking (`backend/app/services/structured_fact_check.py`, `tier1_verifier.py`):**
  matches claims against source sentences and checks metric name, scaled value + unit
  (`K`, `M`, `B`, `%`, `₹`, `lakh`, `crore`, currency), reporting period, normalized date, and
  named person/product. Loose midpoint/ratio guesses are removed; derived values pass **only** when
  an explicit formula with grounded source inputs is written.
- **Real Repair (`backend/app/services/fix_ladder.py`):** corrects grounded faults from the exact
  source sentence, genuinely re-executes **only** descendant agents in topological order
  (`attempt_number >= 2` rows in `agent_executions`), emits `rerun_step` only when an agent really
  runs, softens unsupported claims, and marks failed re-verification `"Could not verify"` for
  human review. Clicking **Reject** on a repaired claim restores the original pre-repair text and
  marks it unverified (`rejected`).
- **Lab-Only Fault Injector (`backend/app/services/lab_fault_injector.py`):** restricted to
  `admin`/`analyst` on `POST /orgs/{org_id}/demo/split-screen` (`403` for `customer`, `viewer`, and
  unauthenticated preview). Supports `wrong_number`, `wrong_date`, `unsupported_claim`,
  `contradiction`, and `hidden_instruction`. Never imported by customer code.

## Navigation Overview

- **Customer Mode (5 views):**
  - **New Task** (`/workspace`) — submit a real task with pasted notes, files (`.txt`, `.csv`, `.pdf`, `.docx`), or public URLs.
  - **Past Runs** (`/my-runs` + `/my-runs/:executionId`) — plain verdicts, claim vs matched source sentence side-by-side, repair before/after diff, **Accept / Reject & Restore Original**, and cascade delete (audit log preserved).
  - **Issues & Fixes** (`/incidents`) — DAG-grounded incident reports for real detected mistakes only.
  - **Ask AI** (`/ask`) — direct Gemini LLM in `LIVE` mode grounded with the internal AgentGuard KB and recent org runs; deterministic safe fallback in `MOCK` mode.
  - **Profile** (`/profile`; `/usage` redirects here) — account info, token totals, and real telemetry.
- **Lab / Admin Mode (5 views, hidden and `403`-blocked for `customer` accounts):**
  - **Live Demo** (`/`) — runs the real 4-agent pipeline twice (**Unprotected** vs **AgentGuard**) on identical inputs, topology (`linear`/`star`/`mesh`), and optional Admin/Analyst simulated fault (`LAB / SIMULATED MISTAKE`).
  - **Past Runs** (`/lab-runs`) — lab-only execution history (`?lab_only=true`) with delete option.
  - **Claim Map** (`/provenance-dag`) — interactive React Flow DAG of validated claims, evidence, trust scores, and `nx.descendants` blast radius.
  - **Security Log** (`/audit-logs`) — tamper-evident SHA-256 hash-chained log with one-click **Verify Integrity**.
  - **Safety Limits** (`/settings`) — active mode, verifier independence, Tier 1 ML status, kill switch, and caps (`Secrets Exposed: False`).

## Quick Start (Windows PowerShell)

### 1. Backend (`.venv`, Python 3.12)

```powershell
Set-Location C:\Users\saipr\Downloads\AgentGuard
.\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --timeout-graceful-shutdown 2
```

- API Health: `http://127.0.0.1:8000/health`
- DB Health: `http://127.0.0.1:8000/health/db`
- OpenAPI Docs: `http://127.0.0.1:8000/docs`

### 2. Frontend (React + Vite + TypeScript + Tailwind)

```powershell
Set-Location C:\Users\saipr\Downloads\AgentGuard\frontend
npm ci
npm run dev
```

- Dashboard UI: `http://127.0.0.1:5173`

### 3. Configuration (Single Root `.env`)

```powershell
Copy-Item .env.example .env
Copy-Item frontend\.env.example frontend\.env
```

- **`MOCK` mode (zero external calls):** `APP_MODE=MOCK`, `LOCAL_ONLY_MODE=true`.
- **`LIVE` mode with a single Gemini key:**
  ```ini
  APP_MODE=LIVE
  LOCAL_ONLY_MODE=false
  LLM_DEFAULT_PROVIDER=gemini
  LLM_DEFAULT_MODEL=gemini/gemini-3.5-flash-lite
  LLM_VERIFIER_PROVIDER=gemini
  LLM_VERIFIER_MODEL=gemini/gemini-3.1-flash-lite
  ALLOW_SAME_PROVIDER_VERIFIER=true
  GEMINI_API_KEY=<your-gemini-key>
  ```
  *Honesty note:* single-key mode shares the Gemini provider between producer and verifier
  (weaker independence than cross-provider). For full cross-provider independence, set
  `ALLOW_SAME_PROVIDER_VERIFIER=false` and configure a second provider key.

### 4. Benchmark, Tests, Linters, Security & Build

```powershell
.\.venv\Scripts\python.exe scripts\run_benchmark.py --mode MOCK
.\.venv\Scripts\ruff.exe check --config backend\pyproject.toml backend tests scripts
.\.venv\Scripts\ruff.exe format --check --config backend\pyproject.toml backend tests scripts
.\.venv\Scripts\mypy.exe --config-file backend\pyproject.toml backend\app backend\alembic tests
.\.venv\Scripts\bandit.exe -c backend\pyproject.toml -r backend\app backend\alembic
.\.venv\Scripts\pytest.exe -c backend\pyproject.toml tests

Set-Location frontend
npm run lint
npx vitest run
npm run build
```

## Measured Benchmark Snapshot (`experiments/benchmark_summary.md`)

Run with **real** `sentence-transformers/all-MiniLM-L6-v2` + `cross-encoder/nli-deberta-v3-small` on CPU (fails loudly if models cannot load):

- **LIVE mode — Gemini (`hf_cpu_real`, `32/32` completed: `12` clean, `20` faulted, `0` errored runs):**
  - Fault catch rate: **`95.0%` (`19/20`)** *(up from `50.0%` / `11` errors before fallback/batching fixes)*
  - Fault repair success: **`85.0%` (`17/20`)** · `hidden_instruction`: **`4/4` caught & repaired**
  - Clean false alarm rate: `8.3%` (`1/12`, `clean-retention`)
  - Avg full LIVE latency: **`25.6 s`** *(down from `95.2 s`)* · Total 32-case wall time: **`13m 56s`** *(down from `51m 10s`)*
  - Real Tier 1 CPU latency (`154` checks): mean **`35.683 ms`**, p95 **`132.196 ms`** *(p95 above `50 ms`; `0.0 ms` on cache/rule-reject hits)*
- **MOCK mode (`hf_cpu_real`, `32/32` completed: `12` clean, `20` faulted):**
  - Unprotected: `0.0%` catch (`0/20`) · 3x Majority Vote: `40.0%` catch (`8/20`) · **AgentGuard: `100.0%` catch & repair (`20/20`), `0.0%` false alarm (`0/12`), avg `1.8` affected steps, avg run `357.73 ms`**.
  - Real Tier 1 CPU latency (`184` checks): median **`75.74 ms`**, mean **`47.406 ms`**, p95 **`105.202 ms`**.
- **External holdout support:** pass `--cases-file path/to/holdout_cases.json` to `scripts/run_benchmark.py` to evaluate unseen cases without touching code.

## Honest Limitations

- **Same-provider single-key Tier 2:** when `ALLOW_SAME_PROVIDER_VERIFIER=true`, producer and verifier share the Gemini provider (disclosed on every Tier 2 check and on **Safety Limits**).
- **Tier 1 ML availability & latency:** real CPU `all-MiniLM-L6-v2` + `nli-deberta-v3-small` measured p95 **`105.2 ms`** (MOCK) / **`132.2 ms`** (LIVE) — **not under 50 ms p95**, with ~`12.7 s` cold load. On lean Vercel builds (`ENABLE_TIER1_ML=false` / optional `[ml]` extra omitted), `/health` reports `ml_loaded: false`, Tier 1 runs rules-only, and re-grounded fixes return `provisional` honestly.
- **Topology execution distinction:** `orchestrator.py` uses `langgraph.graph.StateGraph` with `linear`/`star`/`mesh` edge metadata; `customer_runner.py` executes a direct sequential handoff loop with validated claim-map edges.
- **Fix Ladder Step 5:** queues the alternate verifier model for Step 6 verification instead of making a duplicate LLM call in Step 5.
- **Supabase WAN latency:** remote PostgreSQL round-trips add latency depending on region.

See [SECURITY.md](SECURITY.md), [docs/STATUS.md](docs/STATUS.md), [docs/PLAN_FIX.md](docs/PLAN_FIX.md), and [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).
