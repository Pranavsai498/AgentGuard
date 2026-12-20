# AgentGuard Architecture

AgentGuard wraps multi-agent workflows (`Research -> Analysis -> Verification -> Report`) in
real-life source verification, claim provenance tracking, active self-healing, and inline human
approval — with **zero forced faults**:

`PLAN -> RUN -> EXTRACT -> VERIFY (T1 + T2) -> RE-GROUND & HEAL -> REVIEW -> AUDIT`

## System & Security Boundary Diagram

```mermaid
flowchart LR
    User["User / Admin Browser<br/>(React + Vite + TS, Lazy Routes)"]

    subgraph API["Backend Trust Boundary (FastAPI, Python 3.12)"]
        MW["Security Middleware<br/>(Headers, CSP, CORS Allow-List,<br/>413 Body Limit, slowapi 429)"]
        Auth["Auth & Tenant Guard<br/>(Supabase JWT + DB RBAC:<br/>customer / admin / analyst / viewer)"]
        Ingest["Safe Ingestion & SSRF Guard<br/>(txt/csv/pdf/docx + public URL only)"]
        Orch["Dynamic Planner & LangGraph<br/>(Linear / Star / Mesh)"]
        Extract["Pre-NFKC Injection Scanner<br/>+ Noise-Filtered Claim Extractor"]
        DAG["Claim Provenance DAG<br/>(NetworkX + beta_laplace_v1 Trust)"]
        T1["Tier 1 Gate (0 LLM)<br/>(Focused MiniLM + DeBERTa + Rules)"]
        T2["Tier 2 Gate (Flagged Only)<br/>(Cross-Provider or Single-Key Opt-In)"]
        HITL["Inline Human Approval<br/>(Customer Output Page, Deduplicated)"]
        Recover["7-Step Fix Ladder & Barrier<br/>(nx.descendants, Idempotency,<br/>Circuit Breaker, Kill Switch)"]
        Chat["Ask AI Chat<br/>(Deterministic Retrieval + Citations)"]
        Audit["Hash-Chained Audit Logger<br/>(SHA-256 Append-Only + Integrity Check)"]
        Logs["Structured JSON Logger<br/>(SecretRedactionFilter)"]
    end

    subgraph Data["Persistence & External Services"]
        DB[("Supabase PostgreSQL + RLS<br/>(21 App Tables + Immutable Trigger)")]
        LLM["LiteLLM Gateway<br/>(Gemini 3.5 Flash Lite / Flash)<br/>Blocked when LOCAL_ONLY_MODE=true"]
    end

    User -->|"HTTP/HTTPS JSON"| MW
    MW --> Auth --> Ingest --> Orch
    MW -.-> Logs
    Orch -->|"Untrusted Data"| Extract --> DAG --> T1
    T1 -->|"Verified"| Recover
    T1 -->|"Flagged"| T2
    T2 -->|"Uncertain"| HITL
    T2 -->|"Rejected"| Recover
    HITL --> Recover
    Recover --> Chat --> Audit --> DB
    DAG --> DB
    Orch -.->|"LIVE Mode"| LLM
    T2 -.->|"Different Model/Provider"| LLM
```

## Core Module Map

| Path | Responsibility |
| --- | --- |
| `backend/app/core/config.py` | `pydantic-settings` config loading canonical root `.env` with `SecretStr` |
| `backend/app/core/logging.py` | Single-line JSON logs with `SecretRedactionFilter` and `request_id` correlation |
| `backend/app/security/middleware.py` | Strict security headers, CSP, `X-Request-ID`, and streaming max-body-size guard |
| `backend/app/security/auth.py` | Supabase JWT verification (`JWKS` / `HS256`), DB RBAC (`customer`, `admin`, `analyst`, `viewer`) |
| `backend/app/security/file_ingestion.py` | Magic-byte / structure validation & lazy text extraction (`txt`, `csv`, `pdf`, `docx`) |
| `backend/app/security/ssrf_guard.py` | SSRF-safe public URL fetcher blocking private/loopback/link-local IPs & bad redirects |
| `backend/app/security/injection_scanner.py` | Pre-NFKC prompt-injection scanner (unicode, overrides, HTML/MD, base64, delimiters) |
| `backend/app/security/claim_extractor.py` | Comma-aware numeric parsing, non-claim/heading/advice filtering, strict Pydantic output |
| `backend/app/agents/orchestrator.py` | Lazy-imported LangGraph runner supporting Linear, Star, and Mesh topologies |
| `backend/app/services/llm_gateway.py` | Hardened LiteLLM adapter (`drop_params=True`, `max_retries=0`, `BillingExhaustedError` fast-fail, cache, budgets) |
| `backend/app/services/tier1_verifier.py` | Zero-LLM Tier 1 with focused top-snippet grounding (`MiniLM` + `DeBERTa` + numeric/polarity rules) |
| `backend/app/services/tier2_verifier.py` | Independent Tier 2 verifier with explicit `ALLOW_SAME_PROVIDER_VERIFIER` opt-in & honesty tag |
| `backend/app/services/fix_ladder.py` | Bounded 7-step Fix Ladder (re-ground, soften, rollback, Step 5 queued for Step 6, provisional escalation) |
| `backend/app/services/chat_service.py` | Deterministic tenant-isolated Q&A citing claim IDs + confirmation-gated actions |
| `frontend/src/App.tsx` | Route-level `React.lazy` + `Suspense` shell for 5 Customer + 4 Lab views |
| `frontend/src/pages/CustomerRunDetailPage.tsx` | Output view with immediate deduplicated **Human Approval Needed** (**Approve** / **Reject**) |
| `frontend/src/components/SplitScreenDemo.tsx` | Real source-draft verification & re-healing comparison (no fault injection) |
