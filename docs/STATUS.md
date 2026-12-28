# AgentGuard Project Status

Last updated: **Core Fix & Hackathon Readiness (Items 1–8)**

## Current Architecture Snapshot

- **5 Customer views:** `New Task` (`/workspace`), `Past Runs` (`/my-runs` + `/my-runs/:executionId`), `Issues & Fixes` (`/incidents`), `Ask AI` (`/ask`), `Profile` (`/profile`; `/usage` redirects to `/profile`).
- **5 Lab/Admin views:** `Live Demo` (`/`), `Past Runs` (`/lab-runs`, lab-only), `Claim Map` (`/provenance-dag`), `Security Log` (`/audit-logs`), `Safety Limits` (`/settings`).
- **Core Fix & Hackathon Readiness commits:**
  - **Item 1 — Real Agent Handoffs (`46c00a0`):** every step in `customer_runner.py` receives task, sources, and all upstream outputs + `[claim_id] statement` inside `<<<UNTRUSTED_DATA ...>>>` in both `MOCK` and `LIVE` modes.
  - **Item 2 — Validated Claim Map (`46c00a0`):** `ClaimDependency` edges come strictly from validated `upstream_claim_ids` + `evidence_ids` (no cycles, no cross-run IDs, no `prior[:2]` fallback).
  - **Item 3 — Strict Fact Checking (`1b8690c`):** `structured_fact_check.py` checks metric name, unit/scale (`K/M/B/%/₹/lakh/crore`), currency, period, normalized date, and named person/product; derived numbers require explicit formula with grounded inputs.
  - **Item 4 — Real Downstream Repair (`dfc323a`):** `fix_ladder.py` + `customer_runner.py` genuinely re-execute only descendant agents (`attempt_number >= 2`), emit `rerun_step` only on real runs, preserve pre-repair originals for Reject rollback, and mark failed re-verify `"Could not verify"`.
  - **Item 5 — Lab-Only Fault Injector & Benchmark (`ad59241`):** `lab_fault_injector.py` restricted to `admin`/`analyst` (`403` for `customer`/`viewer`/unauthenticated preview); Live Demo runs real unprotected vs AgentGuard pipelines; `scripts/run_benchmark.py` wrote real `experiments/benchmark_mock.json` + `experiments/benchmark_summary.md` (`10/10` catch, `0/6` false alarms, `6/10` repaired, `4` honest provisional misses listed).
  - **Item 6 — Result Screen for People (`6de788d`):** plain verdicts, claim vs matched source sentence side-by-side, repair before/after diff, `Reject & Restore Original` backend rollback, zero green ticks on non-verified states, keyboard focus + responsive stacking.
  - **Item 7 & 8 — Honest Docs & 3-Min Demo Script:** `README.md`, `docs/PLAN_FIX.md`, `docs/DEMO_SCRIPT.md`, and `SettingsPage.tsx` updated with real numbers, `StateGraph` vs sequential runner distinction, same-provider verifier disclosure, and ML-unavailable disclosure.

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
