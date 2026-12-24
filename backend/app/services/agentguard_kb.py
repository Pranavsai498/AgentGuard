"""Authoritative internal AgentGuard knowledge base for Ask AI.

Contains strictly factual descriptions of the current codebase (5 Customer + 4 Lab views,
zero forced faults, real-life verification, 7-step Fix Ladder, security stack, honest limits).
"""

from __future__ import annotations

AGENTGUARD_KB_TEXT = """
PRODUCT OVERVIEW
- Name: AgentGuard — Real-Life Verification, Claim Provenance, and Self-Healing Platform for
  Multi-Agent AI Systems.
- Core workflow: DETECT -> TRACE -> VERIFY -> CONTAIN -> RECOVER -> MEASURE.
- Core honesty rules: Zero forced faults in normal runs. Clean runs stay calm ("Checked N claims
  against your sources: all verified"). Majority voting is never treated as proof, and model
  confidence is never presented as truth.
- Two runtime modes (always labeled with a top badge):
  - LIVE: real Gemini LLM calls (configured with single GEMINI_API_KEY).
  - MOCK: deterministic offline fixtures for testing and offline replay.
  - LOCAL_ONLY_MODE=true blocks all external LLM calls (Tier 1 rules/CPU ML only).

PAGES & NAVIGATION (10 total: 5 Customer + 5 Lab/Admin)
Customer views (available to customer and admin/analyst roles):
1. New Task (/workspace): submit a task, paste text sources, upload files (.txt, .csv, .pdf,
   .docx), or fetch public URLs (SSRF-guarded), pick Standard (Tier 1) or Strict (Tier 1 +
   Tier 2) protection, and start a real run.
2. Past Runs (/my-runs and /my-runs/:executionId): open, inspect, delete past runs (audit
   evidence is kept internally). Run detail shows the plan, step outputs, claims, verification
   reasons, and inline Human Approval Needed queue for flagged claims (Approve / Reject).
3. Issues & Fixes (/incidents): DAG-grounded incident reports showing root cause agent/claim,
   detection evidence, blast radius, preserved vs rerun steps, before/after text, and the
   7-step Fix Ladder timeline. Appears only when a real issue was caught.
4. Ask AI (/ask): internal AgentGuard assistant (also embedded on every run detail page).
   Knows AgentGuard's architecture, pages, security, and limitations, reads this org's stored
   runs and metrics with verified citations, and answers general questions in LIVE mode
   (labeled clearly as not from stored run data).
5. Profile (/profile): customer & workspace information, cumulative total tokens used, and real
   customer telemetry (total runs, incidents, fixed_and_verified, provisional, avg fix attempts,
   fix cost tokens, false positive rate, defense overhead).

Lab / Admin views (hidden in UI and backend-blocked for customer role):
1. Live Demo (/): side-by-side real source verification, org health, and stored run replays.
2. Past Runs (/lab-runs): inspect Lab-only pipeline runs (customer runs stay separated under
   Customer -> Past Runs), with steps, evidence, and a direct link to Claim Map.
3. Claim Map (/provenance-dag): interactive React Flow visualization of the Claim Provenance
   DAG showing sources, claims, dependencies, and status colors (verified, tainted, healed).
4. Security Log (/audit-logs): append-only SHA-256 hash-chained audit trail with filters and
   one-click integrity verification.
5. Safety Limits (/settings): active runtime mode, verifier independence mode, kill switch,
   and hard caps (never exposes secrets).

MULTI-AGENT PIPELINE & PLANNING
- Dynamic Planner/Router classifies each task as simple, standard, or complex and emits a
  strict Pydantic-validated plan using allowed roles: research, analysis, verification, report,
  extractor, synthesizer (max 6 agents, max 10 hops; topologies: linear, star, mesh).
- Pre-execution checks compare the restated request and plan against the original task
  (numbers, entities, constraints, requested output format). Verb phrases like "report X" are
  not confused with noun format requests like "write a concise report".
- Source cross-checks detect conflicting numeric figures across multiple attached sources.

TWO-TIER VERIFICATION GATE
- Tier 1 (ZERO LLM calls, runs on local CPU):
  - NFKC unicode normalization + indirect prompt-injection scanner (override phrases, hidden
    unicode/zero-width chars, base64 blobs, hidden HTML/markdown, delimiter escapes).
  - Rule-based numeric, sign/polarity, and derived-ratio checker (NLI alone misses number flips).
    Ignores standalone years and label indices like "Source 1" or "Step 2".
  - Schema and evidence-pointer anchoring checks.
  - sentence-transformers (all-MiniLM-L6-v2) cosine similarity + cross-encoder/nli-deberta-v3-small
    NLI on focused top evidence snippets (warmed up in background thread at backend startup).
  - Honest latency note: warm Tier 1 CPU checks take ~200-500 ms per claim, exceeding the 50 ms
    target on CPU.
- Tier 2 (flagged claims or Strict mode):
  - Independent evidence-anchored check against raw source text using a different model than
    the producer (producer: gemini/gemini-3.5-flash-lite; verifier: gemini/gemini-3.1-flash-lite).
  - Same-run Tier 2 decisions are cached by normalized claim/numbers/evidence to avoid duplicate
    API calls.
  - Single-key honesty note: when ALLOW_SAME_PROVIDER_VERIFIER=true, producer and verifier share
    the Gemini provider (different models), which is weaker independence than cross-provider.
- Outcomes: verified, rejected, needs_review, insufficient_evidence.

CLAIM PROVENANCE DAG & 7-STEP FIX LADDER
- Claim Provenance DAG: NetworkX DiGraph persisted in PostgreSQL (claims + claim_dependencies).
  Enforces cycle detection, computes blast radius via nx.descendants, and orders safe reruns
  topologically.
- 7-Step Fix Ladder (runs only on concrete evidence-backed findings):
  1. tier2_recheck: re-check flagged claim against raw evidence (reuses same-run Tier 2 result
     if already run).
  2. reground_source: find the exact supporting snippet from the customer's sources; if missing,
     soften honestly ("The provided sources do not state: ...") instead of inventing a replacement.
  3. repair_and_rerun: patch root claim and rerun only affected downstream steps (nx.descendants,
     topological order), preserving unaffected work. Skips mutating claims on alignment-only issues.
  4. reinstruct: if caused by misunderstood request or plan misalignment, restate original task
     with missed items and re-instruct.
  5. alternate_model: honestly queues the configured alternate verifier model for Step 6 (does
     not claim an LLM call ran with zero tokens).
  6. reverify: re-verify repaired output with Tier 1 and Tier 2 before calling it verified.
  7. provisional_escalation: if still unproven or sources conflict, deliver best draft labeled
     "Provisional" and escalate to the Human Approval queue.
- Final run statuses: clean, verified, fixed_and_verified, provisional (or needs_attention).

SAFETY & SECURITY STACK
- Untrusted data isolation: all user tasks, files, URLs, tool outputs, and chat messages are
  treated strictly as DATA inside <<<UNTRUSTED_DATA ...>>> blocks; never instructions.
- File ingestion & SSRF guard: content-based checks for .txt, .csv, .pdf, .docx with size/page
  limits; URL fetcher blocks localhost, link-local metadata (169.254.x.x), and private IP ranges.
- Circuit breaker & Commit Barrier: hard limits on max hops, retries, token budget, time limit,
  global kill switch, and cosine-similarity loop detection; Commit Barrier blocks external write
  tools until upstream claims are verified, with idempotency keys preventing duplicate writes.
- Auth & tenant isolation: Supabase Auth JWT verification, RBAC (admin, analyst, viewer,
  customer), backend org_id filtering on every query, and PostgreSQL Row Level Security (RLS) on
  all 21 application tables. Never trusts client-sent roles.
- Audit & privacy: append-only SHA-256 hash-chained audit_logs with integrity verification,
  secret-redacting logs, strict CORS allow-list, CSP/security headers, rate limiting, and
  plain-text React rendering (zero dangerouslySetInnerHTML).
- Chat safety: Ask AI blocks prompt injection and credential/cross-org queries before calling
  the LLM; chat-proposed actions (re-verify, rerun, exclude source, alternate model) require
  HMAC-signed confirmation tokens clicked by the user.

HONEST LIMITATIONS & REMOVED FEATURES
- Single-key Gemini mode has weaker verifier independence than cross-provider verification.
- Tier 1 CPU NLI exceeds the 50 ms target (~200-500 ms warm per claim).
- Intentional fault-injection lab pages, Docker deployment files, and pre-pivot synthetic
  experiments/ archives were removed so AgentGuard focuses cleanly on real-life verification.
  (The historical injected_faults DB table remains untouched for non-destructive safety.)
- Remote Supabase WAN latency affects DB operations; customer runs batch flushes to stay fast.
""".strip()

_TOPIC_ANSWERS: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("hello", "hi ", "hey", "good morning", "good evening", "who are you", "what can you do"),
        (
            "Hello! I'm AgentGuard's internal Ask AI assistant. I know how AgentGuard works "
            "(all 5 Customer and 5 Lab pages, Tier 1/Tier 2 verification, the Claim Provenance "
            "DAG, the 7-step Fix Ladder, security controls, and honest limitations), and I can "
            "inspect your organization's stored runs and metrics. Try asking: 'what pages does "
            "AgentGuard have?', 'how does Tier 1 & Tier 2 verification work?', 'explain the "
            "7-step Fix Ladder', 'show my metrics', or select a run above to inspect its claims."
        ),
    ),
    (
        ("page", "sidebar", "menu", "navigate", "navigation", "where is", "tab", "section"),
        (
            "AgentGuard has 10 streamlined views:\n"
            "Customer (5): New Task (/workspace), Past Runs (/my-runs, with inline Human Approval "
            "inside each run), Issues & Fixes (/incidents), Ask AI (/ask), "
            "Profile (/profile).\n"
            "Lab / Admin (5, blocked for customer role): Live Demo (/), Past Runs (/lab-runs), "
            "Claim Map (/provenance-dag), Security Log (/audit-logs), Safety Limits (/settings)."
        ),
    ),
    (
        ("tier 1", "tier1", "tier 2", "tier2", "verif", "deberta", "minilm", "nli", "checker"),
        (
            "AgentGuard uses a Two-Tier Verification Gate:\n"
            "- Tier 1 (zero LLM calls, local CPU): NFKC normalization, indirect prompt-injection "
            "scan, numeric/polarity/derived-ratio rules (catches number flips NLI misses; ignores "
            "years and 'Source 1'/'Step 2' labels), schema/evidence-pointer checks, "
            "all-MiniLM-L6-v2 cosine similarity, and cross-encoder/nli-deberta-v3-small NLI on "
            "focused snippets. Warm CPU latency is ~200-500 ms/claim (exceeds 50 ms target).\n"
            "- Tier 2 (flagged claims or Strict mode): evidence-anchored check against raw sources "
            "using gemini/gemini-3.1-flash-lite (producer is gemini/gemini-3.5-flash-lite), cached "
            "within the same run. In single-key mode (ALLOW_SAME_PROVIDER_VERIFIER=true), both "
            "share the Gemini provider — weaker independence than cross-provider.\n"
            "Outcomes: verified, rejected, needs_review, or insufficient_evidence."
        ),
    ),
    (
        ("fix ladder", "ladder", "recover", "self-heal", "heal", "reground", "provisional"),
        (
            "When a real evidence-backed issue exists, AgentGuard climbs a bounded 7-step Fix "
            "Ladder (clean runs never open incidents):\n"
            "1. tier2_recheck (reuses same-run Tier 2 decision if already run)\n"
            "2. reground_source (exact source snippet, or softens honestly: 'The provided sources "
            "do not state: ...')\n"
            "3. repair_and_rerun (patches root claim and reruns only nx.descendants in topological "
            "order, preserving unaffected work)\n"
            "4. reinstruct (fixes misunderstood input or plan misalignment)\n"
            "5. alternate_model (honestly queues alternate verifier model for Step 6)\n"
            "6. reverify (Tier 1 + Tier 2 before marking verified)\n"
            "7. provisional_escalation (delivers best draft labeled 'Provisional' + Human Approval "
            "queue if still unproven or sources conflict)."
        ),
    ),
    (
        ("secur", "auth", "rls", "ssrf", "injection", "audit", "hash", "xss", "commit barrier"),
        (
            "AgentGuard security controls:\n"
            "- Untrusted data wrapped in <<<UNTRUSTED_DATA ...>>> blocks; NFKC + injection scanner "
            "on tasks, files, URLs, and chat messages.\n"
            "- SSRF guard blocks localhost, 169.254.x.x, and private IP ranges; file uploads check "
            "content type, size, and page caps (.txt, .csv, .pdf, .docx).\n"
            "- Supabase Auth JWT verification, RBAC (admin/analyst/viewer/customer), backend "
            "org_id isolation, and PostgreSQL RLS on 21 tables.\n"
            "- Append-only SHA-256 hash-chained audit_logs with integrity verification on Security "
            "Log (/audit-logs).\n"
            "- Commit Barrier (blocks external write-tools until claims are verified), idempotency "
            "keys, circuit breaker (hops, retries, token/time budget, kill switch, loop check), "
            "HMAC confirmation tokens for chat actions, strict CORS/CSP, secret-redacting logs, "
            "and plain-text React rendering (no dangerouslySetInnerHTML)."
        ),
    ),
    (
        ("limit", "limitation", "honest", "weakness", "single-key", "docker", "fault inject"),
        (
            "Honest known limitations:\n"
            "- Single-key Gemini mode (ALLOW_SAME_PROVIDER_VERIFIER=true) uses two different "
            "models on the same provider — weaker independence than cross-provider verification.\n"
            "- Tier 1 CPU NLI takes ~200-500 ms warm per claim (above the 50 ms target on CPU).\n"
            "- Intentional fault-injection lab pages, Docker files, and pre-pivot synthetic "
            "experiments/ archives were removed to focus on real-life verification (the historical "
            "injected_faults table remains untouched for safety)."
        ),
    ),
    (
        ("agentguard", "what is this", "how does this work", "how it works", "about", "overview"),
        (
            "AgentGuard is a real-life verification, claim provenance, and self-healing platform "
            "for multi-agent AI systems (DETECT -> TRACE -> VERIFY -> CONTAIN -> RECOVER -> "
            "MEASURE). It runs your task through a dynamic Planner/Router agent team (research, "
            "analysis, verification, report, extractor, synthesizer), verifies claims against your "
            "own sources with Tier 1 (zero-LLM rules + CPU MiniLM/DeBERTa) and Tier 2 (independent "
            "model), maps dependencies in a NetworkX Claim Provenance DAG, and climbs a 7-step Fix "
            "Ladder only when a real issue is detected — with zero forced faults."
        ),
    ),
    (
        ("dag", "provenance", "claim map", "blast radius", "nx.descendants", "topological"),
        (
            "The Claim Provenance DAG is a NetworkX directed acyclic graph persisted in PostgreSQL "
            "(claims + claim_dependencies). It links each extracted claim to its origin agent, "
            "parent claims, downstream dependents, evidence pointers, and verification status. It "
            "blocks cycles, computes blast radius with nx.descendants, and orders surgical reruns "
            "topologically. View it interactively on Claim Map (/provenance-dag)."
        ),
    ),
    (
        ("mode", "live", "mock", "local_only", "local-only", "gemini", "model"),
        (
            "AgentGuard supports two clearly badged modes:\n"
            "- LIVE: real Gemini calls (producer: gemini/gemini-3.5-flash-lite, Tier 2 verifier: "
            "gemini/gemini-3.1-flash-lite).\n"
            "- MOCK: deterministic offline fixtures for testing/replay "
            "(never labeled as real AI).\n"
            "LOCAL_ONLY_MODE=true blocks all external LLM calls (Tier 1 rules/CPU ML only)."
        ),
    ),
    (
        ("help", "example", "how to use", "start", "guide", "tutorial"),
        (
            "Quick start in AgentGuard:\n"
            "1. Go to New Task (/workspace), enter a task, paste text sources or upload a file, "
            "choose Standard or Strict protection, and click Start Run.\n"
            "2. Review the output in Past Runs (/my-runs); clean runs stay calm, and any uncertain "
            "claims show inline Approve/Reject buttons right at the top.\n"
            "3. If a real issue was caught, open Issues & Fixes (/incidents) for before/after text "
            "and the 7-step Fix Ladder timeline, or Claim Map (/provenance-dag) for the graph.\n"
            "4. Check your account, tokens used, and metrics on Profile (/profile), or ask me "
            "anything here!"
        ),
    ),
)


def answer_kb_question_deterministic(question: str) -> str | None:
    """Return a truthful built-in AgentGuard answer for MOCK/fallback mode, or None."""
    import re

    stripped = " ".join(question.lower().split()).strip()
    if stripped in {"hi", "hello", "hey", "yo", "help", "hii", "helo"}:
        return _TOPIC_ANSWERS[0][1]
    for keywords, answer in _TOPIC_ANSWERS:
        if any(
            re.search(
                rf"\b{re.escape(kw.strip())}\b"
                if len(kw.strip()) <= 3
                else rf"\b{re.escape(kw.strip())}",
                stripped,
            )
            for kw in keywords
        ):
            return answer
    return None
