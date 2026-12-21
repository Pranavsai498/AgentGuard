# Phase 14 Plan — Agent Ring Live View & Design System Refresh

## 1. Goals & Scope
1. Build one shared, reusable **`AgentRingLiveView`** component used on:
   - **Customer** Run Detail / live run view (`/my-runs/:executionId`).
   - **Lab** Live Demo (`/` via `SplitScreenDemo`).
2. Refresh the dark cybersecurity design system once via shared CSS variables and utility
   classes in `frontend/src/index.css` so all Customer (5) and Lab (5) pages feel unified,
   readable on a projector, and responsive across desktop, tablet, and phone widths.
3. Preserve every existing route, API contract, security invariant, and honesty rule:
   - Plain-text rendering only (zero `dangerouslySetInnerHTML`).
   - `LIVE` / `MOCK`, `Local-Only`, and `LAB / SIMULATED MISTAKE` badges clearly displayed.
   - Zero timers/random scripts driving animations during real runs — every frame comes from
     real backend events (SSE or stored DB records).
   - Idle walkthrough (`"Watch how it works"`) is explicitly labeled
     `"Illustration, not a real run"`.
   - Zero forced faults in customer runs.

## 2. Real Backend Event → Ring Animation State Mapping

| Real Backend Event (`ExecutionEvent.event_type`) | Producer | Ring Animation State | Core & Packet Effect | Active 7-Step Strip |
| --- | --- | --- | --- | --- |
| `run_started` | `customer_runner.py` / `executions.py` | All agents → `idle` | Core chamber wakes; radar sweep active | `Watch` |
| `plan_ready` | `customer_runner.py` | Ring populates 3–8 planned roles & topology (`linear`/`star`/`mesh`) | Connections draw for real topology | `Watch` |
| `step_started` | `customer_runner.py` *(added Phase 14)* | Target agent → `working` | Rotating dashed orbit + outer pulse | `Watch` |
| `step_completed` | `customer_runner.py` / `executions.py` | Sender → `message_sent` (then `checking` at core) | Glowing packet leaves sender → center core | `Watch` |
| `injection_flagged` | `customer_runner.py` *(added Phase 14)* | Origin / task → `mistake_detected` → `contained` | Red flash, shield bubble & lock, alert logged | `Detect` / `Contain` |
| `claim_extracted` | `customer_runner.py` *(added Phase 14)* | Origin agent → `checking` | Core beam locks onto packet with scan line | `Trace` |
| `tier1_result` | `customer_runner.py` *(added Phase 14)* | `verified` → green ripple; `needs_review`/`insufficient_evidence` → amber `?`; `rejected` → `mistake_detected` | Packet turns green / amber / red at core | `Verify` |
| `tier2_result` | `customer_runner.py` *(added Phase 14)* | Same as `tier1_result` with verifier model note | Updates trust ring & rationale | `Verify` |
| `circuit_breaker` | `customer_runner.py` *(added Phase 14)* | Target agent → `contained` | Core freezes outbound packet; dashed lines | `Contain` |
| `root_cause_found` | `fix_ladder.py` *(added Phase 14)* | Root agent → `contained` (shield + lock); `affected_agents` → orange tint | Faulty edges dim & turn dashed | `Detect` / `Contain` |
| `fix_attempt` | `fix_ladder.py` *(added Phase 14)* | Root agent → `healing` (ring progress `step / 7`) | Green repair beam fires from core with particles | `Recover` |
| `rerun_step` | `fix_ladder.py` *(added Phase 14)* | ONLY affected downstream agents → `rerun` (topological order); others stay `verified`/`idle` | Solid green pulse skips untouched agents | `Recover` |
| `reverified` | `fix_ladder.py` *(added Phase 14)* | `verified` → `healed` (bubble dissolves); else → `provisional` (green-amber split ring) | Trust ring recovers or escalates | `Verify` / `Recover` |
| `run_completed` | `customer_runner.py` / `executions.py` | Clean → `clean_wave` around ring; healed → `healed`; provisional → `provisional` | Summary card populates from stored metrics | `Measure` |

### Out-of-order, Duplicate & Disconnect Handling
- The pure TypeScript reducer (`frontend/src/components/agentRing/ringReducer.ts`) tracks
  `processedSeqs: Set<number>` and drops duplicates idempotently.
- Out-of-order events are buffered/sorted by `seq` before applying when replaying or merging.
- SSE disconnects trigger a visible `"Reconnecting..."` banner and automatically resync
  from `GET /orgs/{org_id}/customer/runs/{execution_id}` (stored DB state).

## 3. Component Structure
- `frontend/src/components/agentRing/ringTypes.ts` — event, node, packet, summary types.
- `frontend/src/components/agentRing/ringReducer.ts` — pure deterministic event → state
  reducer, stored-run replay converter, Lab Live Demo frame converter, and clearly labeled
  illustrative idle walkthrough events.
- `frontend/src/components/agentRing/ringGeometry.ts` — pure trigonometry placement for 3–8
  agents + Linear (arc path), Star (hub & spokes), and Mesh (chords) path generators that
  route message packets through the center AgentGuard core.
- `frontend/src/components/agentRing/AgentRingLiveView.tsx` — shared interactive SVG +
  `framer-motion` stage, 7-step top strip, narration caption bar (`aria-live`), legend,
  speed control (`Normal` / `Slow-motion`), replay scrubber, collapsible right panel
  (timeline, selected agent/claim plain-text details, evidence snippet, before/after text,
  tokens/time), guided 5-step skippable tour (`localStorage`), and `"What AgentGuard did"`
  summary card.

## 4. Security & Accessibility
- All agent, claim, evidence, and before/after text rendered strictly as React text nodes.
- Authenticated SSE only (`stream_token` short-lived per-org token; `customer` role allowed
  strictly on own org's execution IDs).
- Honors `prefers-reduced-motion` (replaces motion with clean color/icon state changes) and
  pauses continuous CSS animations when `document.hidden === true`.
- Keyboard-focusable agent buttons with color + icon + text labels for every state.

## 5. Verification Plan
- Backend: `ruff format --check`, `ruff check`, `bandit`, `pytest` (including SSE customer
  auth + real event emission tests).
- Frontend: `npm run lint`, `npm run build` (`tsc -b && vite build`), `npm test` (`vitest`
  covering reducer, out-of-order/dupes, resync, 3/4/6/8 layouts, Linear/Star/Mesh edges,
  XSS plain-text safety, reduced motion, clean vs fault sequences, customer RBAC hiding),
  and `npm audit`.
- Responsive visual check at desktop (`1440px`), tablet (`768px`), and phone (`390px`) via
  the browser subagent.
