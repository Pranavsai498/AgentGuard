# AgentGuard Project Status

Last updated: **Full Cleanup, Honesty Fixes, Single-Key Gemini & Docs Sync**

## Current Architecture Snapshot

- **5 Customer views:** `New Task` (`/workspace`), `Past Runs` (`/my-runs`), `Issues & Fixes` (`/incidents`), `Ask AI` (`/ask`), `Limits & Stats` (`/usage`).
- **4 Lab/Admin views:** `Live Demo` (`/`), `Claim Map` (`/provenance-dag`), `Security Log` (`/audit-logs`), `Safety Limits` (`/settings`).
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
| `Ask AI` deterministic grounded chat + confirmation-gated actions | **DONE** | `chat_tools.py`, `chat_service.py`, `api/chat.py`, `tests/test_phase11_part_c.py` |
| Route-level frontend code-splitting (`React.lazy` + `Suspense`) | **DONE** | `frontend/src/App.tsx` |
| 3 old interrupted Supabase rows (`669b1890`, `a04e8c67`, `a808d6f4`) | **REMOVED** | `669b1890` & `a04e8c67` cascade-deleted; `a808d6f4` was already absent (`0` remaining); `audit_logs` & `injected_faults` table untouched |
| No git commits / pushes (explicit user override) | **HONORED** | Zero commits made |

## Open / Honest Limitations

- **`pip-audit` live PyPI check:** requires internet access to `pypi.org`; `torch +cpu` wheel is skipped on PyPI.
- **Single-key Gemini independence:** when `ALLOW_SAME_PROVIDER_VERIFIER=true`, producer and verifier share the Gemini provider (disclosed on every Tier 2 check and on **Safety Limits**).
- **Tier 1 CPU latency:** ~`100–350 ms`/claim warm (above the original `50 ms` target), plus cold HuggingFace load warmup.
- **Ask AI chat synthesis:** deterministic keyword retrieval only (no LLM synthesis even in `LIVE` mode).
- **Supabase DB password rotation:** recommended before sharing/demoing publicly (a fragment appeared in an earlier pasted traceback).
- **`gitleaks` CLI / GitHub Actions:** configured in `.pre-commit-config.yaml` and `.github/workflows/ci.yml`; not executed locally (no commits yet).
