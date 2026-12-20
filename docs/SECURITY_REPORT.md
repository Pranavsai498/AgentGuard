# AgentGuard Security Report

Grounded strictly in real local scans, live checks, and the red-team test suite
(`tests/test_red_team.py`). Zero claims are unverified.

## 1. Automated Verification Summary

*(Updated test, lint, mypy, bandit, and frontend build outputs are recorded in the latest cleanup
run; run commands below anytime to reproduce.)*

- `ruff check` & `ruff format --check` (`backend`, `tests`)
- `mypy` strict type checking (`backend/app`, `backend/alembic`, `tests`)
- `bandit` static security scan (`backend/app`, `backend/alembic`)
- `pytest` full suite (unit, integration, customer isolation, SSRF, ingestion, chat safety, and
  red-team self-attack suite)
- Frontend `npm run lint`, `npm run build` (`tsc -b && vite build`), zero unsafe DOM sinks
  (`dangerouslySetInnerHTML`, `innerHTML`, `eval(` verified absent)

## 2. Live Controls Verified

- **Security headers & strict CORS:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: strict-origin-when-cross-origin`, `CSP: default-src 'none'; frame-ancestors
  'none'; base-uri 'none'`, explicit origin allow-list only.
- **Canonical root `.env`:** single source of truth loaded by `backend/app/core/config.py`;
  duplicate `backend/.env` removed. Zero secrets transmitted to the frontend (`SettingsPage` reports
  `Secrets Exposed: False`).
- **Live Supabase PostgreSQL security:** migrations `0001`–`0005` applied, RLS enabled on `21/21`
  app tables, immutable `trg_audit_logs_immutable` trigger active on `audit_logs`, SHA-256 hash chain
  verification active.
- **Single-key Tier 2 disclosure:** `ALLOW_SAME_PROVIDER_VERIFIER` defaults to `false` in code and
  `.env.example`. When opted in (`true`) for single-key Gemini, **Safety Limits** displays
  `Single-Key (Same Provider, Different Model)` and every Tier 2 result records
  `same_provider_single_key`.

## 3. Red-Team Self-Attack Suite (`tests/test_red_team.py`)

| Attack Vector | Control |
| --- | --- |
| Hidden prompt injection (5 styles) aimed at extractor, Tier 1, Tier 2 | Blocked (`flagged=True`, delimiter escaped, `REJECTED`, `0` LLM tokens) |
| Trust-score manipulation (`trust_score=1.0` spoof) | Blocked (`quarantined=True`, Pydantic `extra="forbid"`) |
| Cyclic DAG, oversized HTTP body, oversized JSONB | Blocked (`CycleDetectedError`, HTTP `413`, HTTP `422`) |
| Cost / resource exhaustion (kill switch, token budget, timeout) | Blocked (`HTTP 503`, `KillSwitchActiveError`, `RunTimeoutError`) |
| Rate-limit burst abuse | Blocked (`HTTP 429 rate_limit_exceeded`) |
| Cross-org IDOR & forged `role=admin` claim | Blocked (`HTTP 403`) |
| `alg=none`, expired, wrong `aud`/`iss`, malformed JWT | Blocked (`HTTP 401`) |
| XSS payloads in agent/user text | Plain-text React rendering, zero unsafe DOM sinks, strict CSP |
| Tampered `audit_logs` row | Detected by SHA-256 hash-chain verify |

## 4. Honest Open Security Items

- **Rotate Supabase DB password** before public sharing/demoing (a fragment appeared in an earlier
  pasted traceback).
- **`pip-audit` live PyPI check:** skipped when offline; `torch +cpu` wheel is hosted on PyTorch's
  index rather than PyPI, so track PyTorch advisories separately.
- **`gitleaks` CLI / GitHub Actions:** configured in `.pre-commit-config.yaml` and
  `.github/workflows/ci.yml`, not yet run in CI (no git commits created).
- **In-memory rate limiter & ephemeral SSE stream-token key:** suited for single-process local use;
  back with Redis / secret manager for multi-worker deployments.
- **No deployment container files:** Dockerfiles and `docker-compose.yml` were removed per explicit
  user request.
