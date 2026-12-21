# AgentGuard Project Status

Last updated: **Phase 14 — Agent Ring Live View, Design System Refresh, Profile, Lab-Only Past Runs & Direct Ask AI**

## Current Architecture Snapshot

- **5 Customer views:** `New Task` (`/workspace`), `Past Runs` (`/my-runs` + `/my-runs/:executionId`), `Issues & Fixes` (`/incidents`), `Ask AI` (`/ask`), `Profile` (`/profile`; `/usage` redirects to `/profile`).
- **5 Lab/Admin views:** `Live Demo` (`/`), `Past Runs` (`/lab-runs`, lab-only), `Claim Map` (`/provenance-dag`), `Security Log` (`/audit-logs`), `Safety Limits` (`/settings`).
- **Removed features & files (per explicit user requests):**
  - Intentional fault injection removed across UI, API, services, scripts, and tests (`AdversarialTestingPage.tsx`, `api/adversarial.py`, `services/adversarial_runner.py`, `services/fault_injector.py`, `scripts/*`, `tests/test_phase4.py`, opt-in test-run toggles).
  - **Fact Checks** page removed (`VerificationCenterPage.tsx`, `/verification` route, sidebar entry, unused client helpers). Human approval now lives directly on each run's output page (`/my-runs/:executionId`).
  - Deployment files removed (`.dockerignore`, `docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf`).
  - Redundant duplicate `backend/.env` removed (backend now loads canonical root `.env`).
  - **Benchmarks**, **Auto-Recovery**, **Run an Agent**, and **Pipelines** Lab pages removed (`TelemetryPage.tsx`, `RecoveryCenterPage.tsx`, `PlaygroundPage.tsx`, `WorkflowsPage.tsx`), along with `experiments/`, `/telemetry/benchmark`, `backend/app/services/metrics.py`, and unused frontend API helpers/types.
  - Vite `manualChunks` configured (`vendor-react`, `vendor-supabase`) to eliminate the `>500 kB` chunk warning.
  - Empty `scripts/` directory removed.
  - Dead unused TypeScript types removed from `frontend/src/types/api.ts`.

## Feature & Security Status

| Component | Status | Notes / Evidence |
| --- | --- | --- |
| FastAPI backend, security headers, CSP, CORS allow-list, 413/429 limits, redacted JSON logs | **DONE** | `backend/app/main.py`, `security/middleware.py`, `tests/test_api.py`, `test_logging.py` |
| Single canonical root `.env` loading | **DONE** | `backend/app/core/config.py` (`_ROOT_ENV_FILE`) |
| Supabase PostgreSQL migrations `0001`–`0005`, RLS (`21/21` app tables), immutable `audit_logs` trigger | **DONE** *(verified live)* | `alembic` head `0005_part_c_chat_tables`; `injected_faults` table retained without `DROP TABLE` |
| Supabase Auth JWT + DB RBAC (`customer`, `admin`, `analyst`, `viewer`) + org isolation | **DONE** | `security/auth.py`, `tests/test_phase2.py`, `tests/test_red_team.py` |
| Single-key Gemini `LIVE` mode (`flash-lite` producer, `flash` verifier) + billing fast-fail | **DONE** | Verified live (`gemini/gemini-3.5-flash-lite` + `gemini/gemini-3.5-flash`); `allow_same_provider_verifier` defaults `False` in code & `.env.example` |
| Safe file upload (`txt`/`csv`/`pdf`/`docx`), SSRF-safe URL fetch, daily run limit set to Unlimited | **DONE** | `file_ingestion.py`, `ssrf_guard.py`, `quotas.py`, `tests/test_phase11_part_a.py` |
| Noise-filtered Claim Extractor + comma-number parsing + focused snippet Tier 1 (`MiniLM` + `DeBERTa`) | **DONE** | `claim_extractor.py`, `tier1_verifier.py` (real CPU check: 7/7 true claims `verified`, 1/1 wrong number `rejected`) |
| Inline Customer Human Approval (`Approve` / `Reject`, grouped duplicates) | **DONE** | `POST /orgs/{org_id}/customer/runs/{execution_id}/claims/{claim_id}/review`, `CustomerRunDetailPage.tsx` |
| Cascade delete from **Past Runs** (audit log preserved) | **DONE** | `delete_customer_run` in `api/customer.py` |
| Lazy backend imports + fast SSE shutdown (`7.53 s` -> `2.78 s` cold import) | **DONE** | `file_ingestion.py`, `ssrf_guard.py`, `orchestrator.py`, `main.py`, `api/executions.py` |
| Bounded 7-step Fix Ladder + DAG-grounded Incident Reports | **DONE** *(Step 5 note below)* | `fix_ladder.py` Step 5 honestly records `queued` for Step 6 verification instead of claiming an extra LLM call ran |
| `Ask AI` direct Gemini LLM (`LIVE`) + internal AgentGuard KB + recent org runs + safe deterministic fallback (`MOCK`) | **DONE** | `agentguard_kb.py`, `chat_service.py`, `api/chat.py`, `tests/test_phase11_part_c.py` |
| Latency optimization (background `local_files_only` Tier 1 warmup, batched DB flushes, same-run Tier 2 cache, `Source N` & verb-`report` false-trigger fixes) | **DONE** | `tier1_verifier.py`, `main.py`, `customer_runner.py`, `fix_ladder.py`, `claim_extractor.py`, `planner_router.py` |
| Dedicated Lab-only `Past Runs` (`/lab-runs`) + Live Demo persistence + `DELETE` option | **DONE** | `api/executions.py` (`?lab_only=true`, `DELETE`), `api/telemetry.py`, `LabRunsPage.tsx`, `tests/test_phase8.py` |
| `Profile` page (`/profile`) replacing `Limits & Stats`, live honest `Agent Health` + `Sync Scores` | **DONE** | `ProfilePage.tsx`, `OverviewPage.tsx`, `api/telemetry.py` (`recalculate-health`) |
| **Phase 14: Agent Ring Live View + Design System Refresh** (SVG + exact `framer-motion`, 7-step strip, 13 states, Linear/Star/Mesh packet interception through center core, real backend events, customer SSE token auth, plain-text XSS safety, reduced motion, tab-hidden pause, replay slider, slow-mo, guided tour, `vitest` suite) | **DONE** | `docs/PLAN_UI.md`, `components/agentRing/*`, `index.css`, `tests/test_phase14_events.py`, `agentRing.test.tsx` |
| Route-level frontend code-splitting (`React.lazy` + `Suspense`) | **DONE** | `frontend/src/App.tsx` (`vendor-react`, `vendor-supabase`, `vendor-motion`) |
| 3 old interrupted Supabase rows (`669b1890`, `a04e8c67`, `a808d6f4`) | **REMOVED** | `669b1890` & `a04e8c67` cascade-deleted; `a808d6f4` was already absent (`0` remaining); `audit_logs` & `injected_faults` table untouched |
| Responsive browser check (`1440px` / `768px` / `390px`) | **BLOCKED (env)** | Chrome remote debugging (`DevToolsActivePort`) not enabled on host; inspect visually in your open browser |
| Local git commit (`phase14-agent-ring-ui`, no push) | **DONE** | Committed locally after verifying `.env` ignored & zero secret patterns staged |

## Open / Honest Limitations

- **`pip-audit` live PyPI check:** requires internet access to `pypi.org`; `torch +cpu` wheel is skipped on PyPI.
- **Single-key Gemini independence:** when `ALLOW_SAME_PROVIDER_VERIFIER=true`, producer and verifier share the Gemini provider (disclosed on every Tier 2 check and on **Safety Limits**).
- **Tier 1 CPU latency:** ~`200–464 ms`/claim warm (above the original `50 ms` target); cold load reduced to `~26.4 s` with `local_files_only=True` and moved to a background startup warmup thread.
- **Full `mypy` run:** previously timed out on heavy PyTorch/Pydantic Windows checks when run alongside tests; `ruff`, `bandit`, `pytest`, `vitest`, `eslint`, and `tsc -b && vite build` all pass cleanly.
- **Supabase DB password rotation:** recommended before sharing/demoing publicly (a fragment appeared in an earlier pasted traceback).
- **`gitleaks` CLI / GitHub Actions:** configured in `.pre-commit-config.yaml` and `.github/workflows/ci.yml`; not executed locally (no commits yet).
