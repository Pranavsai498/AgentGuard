# AgentGuard Core Fix & Hackathon Readiness Plan

Created from direct codebase inspection before modifying code. Built strictly in order (Items 1 → 8), test-first (failing test → minimal fix → `pytest`, `ruff`, `mypy`, `bandit`, frontend `lint`/`test`/`build` → commit).

## Findings From Inspection

1. **Item 1 — Agent Handoffs (`backend/app/services/customer_runner.py`, `backend/app/agents/orchestrator.py`)**
   - `orchestrator.py` already passes structured outputs across agents using `langgraph.graph.StateGraph(PipelineState)` (note: `customer_runner.py` uses a direct Python loop, not `StateGraph`).
   - `customer_runner.py` currently passes only the immediately preceding step's text in `LIVE` mode (uncommitted edit from prior turn), and `_execute_mock_step` rebuilds text from raw `sources` instead of from upstream agent outputs and claims.
   - Gap: both `MOCK` and `LIVE` steps must receive the task, raw sources, and **all upstream agents' outputs + claims** wrapped inside `<<<UNTRUSTED_DATA ...>>>`. The final `report` step must synthesize from upstream work (and visibly change when an upstream agent's output changes).

2. **Item 2 — Claim Map (`backend/app/services/customer_runner.py`, `backend/app/security/claim_extractor.py`)**
   - `customer_runner.py` blindly links `for prev_cid in prior_claim_ids[:2]:` as `derived_from` edges.
   - Gap: each agent step must return explicit `upstream_claim_ids` and `evidence_ids` per claim. The backend must verify every ID exists, belongs to `(org_id, execution_id)`, and introduces zero cycles (`nx.is_directed_acyclic_graph`) before inserting `ClaimDependency` rows. Remove the `prior_claim_ids[:2]` fallback completely.

3. **Item 3 — Fact Checking (`backend/app/services/tier1_verifier.py`, `backend/app/security/claim_extractor.py`)**
   - `extract_numbers()` strips scale/unit (`K`, `M`, `B`, `%`, `₹`, `lakh`, `crore`), so `$4.2B` extracts as `4.2` and wrongly passes against `$4.2M`.
   - `_matches_direct_or_derived()` runs loose pairwise midpoint `(a+b)/2`, `(a/b)*100`, and `((a-b)/b)*100` matching across all evidence numbers, risking false accepts (e.g., `$3.75M` or unrelated ratios).
   - No metric-name binding, period/date verification, or named person/product grounding exists (an invented CFO name or marketing figure labeled as profit can slip through).
   - Gap: match each claim to the most relevant source sentence(s), then verify metric name, scaled value + unit (`K`, `M`, `B`, `%`, `₹`, `lakh`, `crore`, currency), period/date, and named person/product. Allow derived numbers only when the calculation and inputs are explicit.

4. **Item 4 — Real Repair (`backend/app/services/fix_ladder.py`, `backend/app/services/customer_runner.py`)**
   - `fix_ladder.py` Step 3 currently patches only the single claim string and emits `rerun_step` events without actually re-executing any downstream agent (`"(no separate agent LLM call ran in this step)"`).
   - Gap: correct wrong claims from the exact source sentence (or remove/soften when absent), find **only** agents whose claims descend from the faulty claim in the validated Claim Map DAG, **actually re-execute** those agents in topological order via a callback, emit `rerun_step` only when an agent genuinely runs, preserve original pre-repair text for Reject rollback, and re-verify. If re-verification fails, mark `"Could not verify"` and escalate to human review.

5. **Item 5 — Lab Fault Injector, Live Demo & Benchmark (`backend/app/services/lab_fault_injector.py`, `backend/app/api/telemetry.py`, `scripts/run_benchmark.py`)**
   - `telemetry.py` Live Demo currently checks typed text (`source_text` vs `agent_draft`) instead of running the real multi-agent pipeline unprotected vs protected.
   - Gap: add a Lab-only fault injector (`admin`/`analyst` only, `403` for `customer`/`viewer`; never called by customer runs) supporting `wrong_number`, `wrong_date`, `unsupported_claim`, `contradiction`, and `hidden_instruction`. Upgrade Live Demo to run real pipelines (unprotected vs AgentGuard) on identical inputs and faults across `linear`, `star`, and `mesh`. Add `scripts/run_benchmark.py` comparing `unprotected`, `majority_vote_3x`, and `agentguard` (including clean cases), writing raw results to `experiments/` with `MOCK` and `LIVE` separated and listing every miss.

6. **Item 6 — Result Screen for People (`frontend/src/pages/CustomerRunDetailPage.tsx`, `frontend/src/pages/MyWorkspacePage.tsx`, `frontend/src/components/SplitScreenDemo.tsx`, `backend/app/api/customer.py`)**
   - Rejecting a repaired claim currently marks it `rejected` without restoring the original pre-repair claim/answer text.
   - Plain verdicts need side-by-side claim vs exact source sentence, root-cause agent, affected steps, before/after text, Accept/Reject, zero green ticks for non-verified states, keyboard accessibility, readable contrast, icon + text with every color, and phone-width layout.

7. **Item 7 — Honest Docs & Real LangGraph/Topologies**
   - Wire `langgraph.graph.StateGraph` into `orchestrator.py` and real `linear`/`star`/`mesh` execution routing so docs claim only what code executes.
   - Update `README.md`, `docs/STATUS.md`, and UI disclosures with measured Tier 1 latency, single-key same-provider verifier disclosure, and ML-unavailable disclosure.

8. **Item 8 — 3-Minute Demo Script (`docs/DEMO_SCRIPT.md`)**
   - Finance report narrative: Lab failure spreading → real repair → measured benchmark numbers → honest limits → one clean customer run.

## Rules Check
- Customer runs NEVER inject faults.
- Never weaken tests; never fake events, results, or numbers.
- No secrets read, logged, or committed.
- One failing-test-first cycle + verification + commit per item.
