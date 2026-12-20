# Security Policy & STRIDE Threat Model

Security is a first-class design requirement of AgentGuard. All controls listed below reflect the
**actual implemented codebase** (zero Dockerfiles, zero intentional fault injection).

## Implemented Controls

- **Secret management:** Secrets live exclusively in canonical root `.env` (git-ignored).
  `.env.example` and `frontend/.env.example` hold placeholders only. All secret fields use Pydantic
  `SecretStr` and are never returned to the frontend (`SettingsPage` displays `Secrets Exposed:
  False`). Duplicate `backend/.env` was removed.
- **Log redaction:** `SecretRedactionFilter` and `JsonLogFormatter` in
  `backend/app/core/logging.py` scrub exact configured secrets, Bearer tokens, API key patterns,
  JWTs, URL credentials, and sensitive keys across logs.
- **Pre-commit & CI checks:** `.pre-commit-config.yaml` and `.github/workflows/ci.yml` configure
  `ruff`, `mypy`, `bandit`, `pip-audit`, `npm audit`, and `gitleaks`.
- **Network & HTTP hardening:** Explicit CORS allow-list (wildcards `*` rejected), CSP (`default-src
  'none'`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`,
  `Permissions-Policy`, `COOP`/`CORP`, `Cache-Control: no-store`, `MaxBodySizeMiddleware` (HTTP
  413), `slowapi` rate limits (HTTP 429), uniform JSON errors with generic 5xx handling.
- **Auth, RBAC & Multi-Tenant Isolation:**
  - Strict Supabase JWT verification (`PyJWT`, JWKS `ES256`/`RS256` and legacy `HS256`; rejects
    `alg=none`, bad signatures, expired tokens, wrong `aud`/`iss`).
  - Authoritative DB roles (`customer`, `admin`, `analyst`, `viewer`) read exclusively from
    `organization_members` (never trusts client-sent role claims).
  - Server-side `org_id` scoping on every query (cross-tenant access returns `403`/`404`).
  - PostgreSQL RLS enabled across **21 app tables** (`0001`–`0005` migrations) using
    `SECURITY DEFINER` helpers with pinned `search_path`.
  - Customers see only the **5 Customer views**; the **4 Lab views** are hidden in the UI and
    blocked (`403`) on the backend.
- **Tamper-evident append-only audit log:** SHA-256 hash-chained `audit_logs` with row locking,
  PostgreSQL `BEFORE UPDATE OR DELETE` immutability trigger (`trg_audit_logs_immutable`), and
  `POST /orgs/{org_id}/audit-logs/verify`. Cascade delete from **Past Runs** never deletes audit
  logs.
- **Untrusted data & LLM hardening:**
  - Pre-NFKC prompt-injection scanner (`injection_scanner.py`) + `<<<UNTRUSTED_DATA ...>>>`
    delimiter escaping + zero-tool claim extractor & verifiers.
  - Strict Pydantic schemas (`extra="forbid"`), `drop_params=True`, `max_retries=0`,
    `BillingExhaustedError` fast-fail, `RunBudgetTracker`, kill switch, SQLite `ResponseCache`.
  - Single-key Gemini opt-in (`ALLOW_SAME_PROVIDER_VERIFIER=false` by default; `true` requires a
    different Gemini model and honestly tags every check `same_provider_single_key`).
- **Safe Ingestion & SSRF Guard:** Magic-byte/structure checks (`.txt`, `.csv`, `.pdf`, `.docx`),
  size/page limits, UTF-8/null-byte checks, SSRF guard blocking private/loopback/link-local/metadata
  IPs and unsafe redirects.
- **Frontend safety:** Zero `dangerouslySetInnerHTML`, `innerHTML`, or `eval(`; plain-text
  rendering; typed API client with timeouts; `frontend/.env` holds public Supabase URL & anon key
  only.

## STRIDE Threat Model (With Automated Test Evidence)

| Threat | STRIDE | Mitigation & Test Evidence |
| --- | --- | --- |
| Indirect prompt injection (text, files, URLs, outputs) | Spoofing / Tampering / Elevation | Pre-NFKC scanner, delimiter escaping, zero-tool extractor/verifiers (`tests/test_red_team.py::test_rt1`, `tests/test_phase5.py`) |
| Numeric drift / unsupported claims | Tampering | Comma-aware numeric/polarity checker across full source + focused-snippet MiniLM/DeBERTa + Tier 2 + 7-step Fix Ladder (`tests/test_phase5.py`, `tests/test_phase6.py`, `tests/test_phase11_part_b.py`) |
| Trust-score manipulation / cycle poisoning | Tampering / Elevation | `extra="forbid"`, Beta-Laplace penalty + injection quarantine, NetworkX cycle detection (`tests/test_red_team.py::test_rt2`, `test_rt3`) |
| Cost / resource exhaustion (DoS) | Denial of Service | `slowapi` 429, 413 body limit, 32 KB JSONB cap, billing fast-fail, loop breaker, budgets, kill switch (`tests/test_red_team.py::test_rt3`, `test_rt4`, `test_rt5`, `tests/test_phase3.py`) |
| Cross-tenant data leakage / RBAC escalation | Information Disclosure / Elevation | Server-side `org_id` checks + DB roles + RLS on 21 tables (`tests/test_red_team.py::test_rt6`, `tests/test_phase2.py`, `tests/test_phase11_part_a.py`) |
| Forged/expired JWT or XSS | Spoofing / Elevation | Strict PyJWT, CSP, `nosniff`, zero unsafe DOM sinks (`tests/test_red_team.py::test_rt7`, `test_rt8`) |
| Secret, audit, or log leakage | Information Disclosure / Repudiation | `SecretRedactionFilter`, generic 5xx errors, hash-chained `audit_logs` + trigger (`tests/test_logging.py`, `tests/test_red_team.py::test_rt9`) |
| Malicious file upload | Tampering / DoS | Magic-byte/zip-bomb/page/UTF-8 checks + injection audit (`file_ingestion.py`, `tests/test_phase11_part_a.py`) |
| SSRF via URL fetch | Info Disclosure / Elevation | Scheme allow-list, literal + DNS private IP blocking, redirect checks, byte cap (`ssrf_guard.py`, `tests/test_phase11_part_a.py`) |
| Chat prompt injection / unauthorized actions | Spoofing / Tampering / Elevation | Deterministic read-only `org_id` retrieval, zero SQL/shell, HMAC confirmation token for actions (`chat_tools.py`, `chat_service.py`, `tests/test_phase11_part_c.py`) |
| Fix-ladder loop / false-verified claims | DoS / Tampering | Bounded 7-step ladder, `RunBudgetTracker`, Step 5 honestly queued (no fake check), failed re-verification -> `provisional` (`fix_ladder.py`, `tests/test_phase11_part_b.py`) |
| Supply-chain compromise | Tampering / Elevation | Pinned versions, `bandit`, `pip-audit`, `npm audit`, `gitleaks` in CI |

## Production Reminder
- Rotate the Supabase DB password before sharing or demoing publicly (a fragment appeared in an
  earlier pasted traceback).
- Historical `injected_faults` table remains in migrations `0001`–`0005` (no destructive `DROP
  TABLE`), unused by active customer/lab UI flows.
