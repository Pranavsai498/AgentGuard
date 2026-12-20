# AgentGuard

**Real-Life Verification, Claim Provenance, and Self-Healing Platform for Multi-Agent AI Systems**

Multi-agent pipelines (`Research -> Analysis -> Verification -> Report`) fail when one agent's
mistake, numeric drift, unsupported claim, or prompt-injected source spreads into the final answer.
AgentGuard verifies outputs against **your real sources** — with **zero forced faults** — and
repairs only real problems:

`PLAN -> RUN -> EXTRACT -> VERIFY (T1 + T2) -> RE-GROUND & HEAL -> REVIEW -> AUDIT`

## Architecture

```mermaid
flowchart LR
    UI["React + Vite + TS Dashboard<br/>(5 Customer + 4 Lab Views)"]
    subgraph API["FastAPI Backend (Python 3.12, Windows-Friendly)"]
        MW["Security Middleware<br/>(CSP, Headers, CORS Allow-List,<br/>413 Limit, slowapi 429, Redacted Logs)"]
        Auth["Supabase JWT + DB RBAC<br/>(customer / admin / analyst / viewer)"]
        Ingest["Safe Ingestion & SSRF Guard<br/>(txt/csv/pdf/docx + URL validation)"]
        Plan["Dynamic Planner & LangGraph<br/>(Linear / Star / Mesh)"]
        Scan["Pre-NFKC Injection Scanner<br/>+ Noise-Filtered Claim Extractor"]
        DAG["Claim Provenance DAG<br/>(NetworkX + beta_laplace_v1 Trust)"]
        T1["Tier 1 Gate (0 LLM)<br/>(Focused MiniLM + DeBERTa + Rules)"]
        T2["Tier 2 Gate (Flagged Only)<br/>(Cross-Provider or Single-Key Opt-In)"]
        Fix["7-Step Fix Ladder + HITL Approval<br/>(Re-ground, Soften, Rollback, Barrier)"]
        Chat["Ask AI Chat<br/>(Deterministic Retrieval + Citations)"]
        Audit["SHA-256 Hash-Chained Audit Log<br/>(Append-Only + Verify Integrity)"]
    end
    DB[("Supabase PostgreSQL + RLS<br/>(21 App Tables, Immutable Audit Trigger)")]
    LLM["LiteLLM Gateway<br/>(Gemini 3.5 Flash Lite / Flash)"]

    UI --> MW --> Auth --> Ingest --> Plan
    Plan --> Scan --> DAG --> T1
    T1 -->|"Flagged"| T2
    T1 -->|"Verified"| Fix
    T2 -->|"Rejected / Uncertain"| Fix
    Fix --> Chat --> Audit --> DB
    DAG --> DB
    Plan -.->|"LIVE Mode"| LLM
    T2 -.->|"LIVE Mode"| LLM
```

## Navigation Overview

- **Customer Mode (5 views, accessible to `customer` and admin/lab accounts):**
  - **New Task** (`/workspace`) — submit a real task with pasted notes, files (`.txt`, `.csv`, `.pdf`, `.docx`), or public URLs.
  - **Past Runs** (`/my-runs`) — view history, open answers with inline **Human Approval Needed** (**Approve** / **Reject**), or cascade-delete runs (audit log preserved).
  - **Issues & Fixes** (`/incidents`) — DAG-grounded incident reports for real detected mistakes only.
  - **Ask AI** (`/ask`) — grounded, deterministic Q&A citing exact claim IDs (plus confirmation-gated actions).
  - **Limits & Stats** (`/usage`) — live quotas (daily runs unlimited by default) and real customer telemetry.
- **Lab / Admin Mode (4 views, hidden and `403`-blocked for `customer` accounts):**
  - **Live Demo** (`/`) — real source-draft verification & re-healing comparison (no fault injection), real DB totals, recent events, and Admin Replay Showcase.
  - **Claim Map** (`/provenance-dag`) — interactive React Flow DAG of real claims, evidence, trust scores, and `nx.descendants` blast radius.
  - **Security Log** (`/audit-logs`) — tamper-evident SHA-256 hash-chained log with one-click **Verify Integrity**.
  - **Safety Limits** (`/settings`) — active mode, verifier independence, kill switch, caps (`Secrets Exposed: False`).

## Quick Start (Windows PowerShell)

### 1. Backend (`.venv`, Python 3.12)

```powershell
Set-Location C:\Users\saipr\Downloads\AgentGuard
.\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --timeout-graceful-shutdown 2
```

For backend auto-reload scoped only to `backend/`:

```powershell
.\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --reload --reload-dir backend --timeout-graceful-shutdown 2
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

Backend settings load strictly from the canonical root `.env` (no duplicate `backend/.env` needed):

```powershell
Copy-Item .env.example .env
Copy-Item frontend\.env.example frontend\.env
```

- **`MOCK` mode (default in `.env.example`, zero external calls):** `APP_MODE=MOCK`, `LOCAL_ONLY_MODE=true`.
- **`LIVE` mode with a single Gemini key:**
  ```ini
  APP_MODE=LIVE
  LOCAL_ONLY_MODE=false
  LLM_DEFAULT_PROVIDER=gemini
  LLM_DEFAULT_MODEL=gemini/gemini-3.5-flash-lite
  LLM_VERIFIER_PROVIDER=gemini
  LLM_VERIFIER_MODEL=gemini/gemini-3.5-flash
  ALLOW_SAME_PROVIDER_VERIFIER=true
  GEMINI_API_KEY=<your-gemini-key>
  ```
  *Honesty note:* single-key mode uses two different Gemini models (`flash-lite` producer, `flash` verifier) and tags every Tier 2 check `same_provider_single_key` because same-provider checks are weaker independence than cross-provider. For full cross-provider independence, set `ALLOW_SAME_PROVIDER_VERIFIER=false` and configure a second provider key (`OPENAI_API_KEY` or `ANTHROPIC_API_KEY`).

### 4. Tests, Linters, Security Scans & Build

```powershell
.\.venv\Scripts\ruff.exe check --config backend\pyproject.toml backend tests
.\.venv\Scripts\ruff.exe format --check --config backend\pyproject.toml backend tests
.\.venv\Scripts\mypy.exe --config-file backend\pyproject.toml backend\app backend\alembic tests
.\.venv\Scripts\bandit.exe -c backend\pyproject.toml -r backend\app backend\alembic
.\.venv\Scripts\pip-audit.exe --local --skip-editable
.\.venv\Scripts\pytest.exe -c backend\pyproject.toml tests

Set-Location frontend
npm run lint
npm run build
npm audit --audit-level=high
```

## Honest Limitations

- **Single-key Tier 2:** when `ALLOW_SAME_PROVIDER_VERIFIER=true`, producer and verifier share the Gemini provider (explicitly disclosed on every Tier 2 record and on **Safety Limits**).
- **Tier 1 CPU latency:** `all-MiniLM-L6-v2` + `nli-deberta-v3-small` on CPU runs ~`100–350 ms`/claim warm (above the original `50 ms` target), plus cold model warmup on the first check.
- **Ask AI chat scope:** `chat_service.py` uses deterministic retrieval and keyword matching grounded strictly in stored org run data (no LLM synthesis even in `LIVE` mode), ensuring zero hallucinated citations.
- **Fix Ladder Step 5:** `alternate_model` currently records the queued verifier model for Step 6 verification rather than making a separate duplicate LLM call.
- **Supabase WAN latency:** remote PostgreSQL queries add ~`1 s` round-trip latency depending on region.
- **Deployment files removed:** Dockerfiles / `docker-compose.yml` were removed per project preference; run locally with Python `.venv` and Node/Vite.

See [SECURITY.md](SECURITY.md), [docs/SECURITY_REPORT.md](docs/SECURITY_REPORT.md), [docs/STATUS.md](docs/STATUS.md), [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md), and [docs/CUSTOMER_DEMO_SCRIPT.md](docs/CUSTOMER_DEMO_SCRIPT.md).
