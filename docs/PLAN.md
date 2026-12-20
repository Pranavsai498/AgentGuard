# AgentGuard Architecture & Current Plan Summary

This document summarizes the active post-pivot design of AgentGuard after removing intentional
fault injection, deployment files, and the standalone **Fact Checks** page.

## Core Principles (Active)
1. **No forced faults:** AgentGuard evaluates real user tasks and real agent outputs against real
   sources — never injecting artificial faults.
2. **Proportional protection:** Simple tasks stay lightweight; Standard/Complex tasks run the full
   claim DAG, focused-snippet Tier 1 (`MiniLM` + `DeBERTa` + numeric/polarity rules), and Tier 2
   verification for flagged claims.
3. **Active, honest fixing:** Real discrepancies climb a bounded 7-step Fix Ladder backed by exact
   source snippets. Unsupported claims are softened rather than invented. Step 5 (`alternate_model`)
   honestly records `queued` for Step 6 verification instead of claiming a separate call ran.
4. **Human approval where the user reads the answer:** Uncertain claims surface immediately on
   `/my-runs/:executionId` (**Human Approval Needed**, deduplicated with one-click **Approve** /
   **Reject**).
5. **Single-key Gemini honesty:** `ALLOW_SAME_PROVIDER_VERIFIER=false` is the secure default. When
   explicitly opted in for a single `GEMINI_API_KEY`, AgentGuard pairs `gemini/gemini-3.5-flash-lite`
   with `gemini/gemini-3.5-flash` and labels every Tier 2 check `same_provider_single_key`.
6. **Untrusted data everywhere:** Tasks, files (`.txt`, `.csv`, `.pdf`, `.docx`), fetched URLs
   (SSRF-guarded), agent outputs, and chat messages are normalized, scanned pre-NFKC for prompt
   injection, wrapped in `<<<UNTRUSTED_DATA ...>>>`, and rendered strictly as plain text.

## Database Tables (`alembic` head: `0005_part_c_chat_tables`)
- Core & auth: `organizations`, `user_profiles`, `organization_members`, `agents`, `workflows`,
  `workflow_executions`, `agent_executions`, `claims`, `claim_dependencies`, `evidence_records`,
  `verification_results`, `recovery_operations`, `telemetry_metrics`, `audit_logs`
  *(plus historical `injected_faults`, kept untouched to avoid destructive `DROP TABLE`)*.
- Customer mode & chat: `customer_inputs`, `run_plans`, `usage_quotas`, `incident_reports`,
  `chat_sessions`, `chat_messages`.
- Security: PostgreSQL RLS enabled across `21/21` app tables + immutable `trg_audit_logs_immutable`
  trigger on `audit_logs`.

## Remaining Roadmap (Optional Future Improvements)
- Optional live LLM synthesis on top of deterministic `chat_tools.py` retrieval for **Ask AI**.
- Optional cross-provider Tier 2 verifier (`ANTHROPIC_API_KEY` or funded `OPENAI_API_KEY`).
- Optional GPU / ONNX INT8 quantization to bring Tier 1 latency under `50 ms`/claim.
