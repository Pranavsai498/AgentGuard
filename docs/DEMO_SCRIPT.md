# AgentGuard — Timed 3-Minute Demo Script

Keep the **`LIVE · REAL LLM`** or **`MOCK · DETERMINISTIC`** badge visible at all times.
Customer runs **never** inject faults. Seeded mistakes appear only in the **Admin/Analyst Lab Demo**
and carry the **`LAB / SIMULATED MISTAKE`** badge.

---

## Pre-Demo Setup (30 seconds before presenting)

```powershell
Set-Location C:\Users\saipr\Downloads\AgentGuard
.\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --timeout-graceful-shutdown 2

# Separate terminal:
Set-Location C:\Users\saipr\Downloads\AgentGuard\frontend
npm run dev
```

Open `http://127.0.0.1:5173` (signed in as `admin` or `analyst`).

---

## 0:00 – 0:30 | The Finance Report Story

- **Say:** *"Imagine a 4-agent team preparing a Q3 board summary: Research reads the report
  (Nova Retail Q3 2026 revenue reached `$12.4 million`), Analysis summarizes it, Verification
  double-checks, and Report publishes the final answer. If Analysis slips — turning `$12.4M` into
  `$99.4M`, flipping a date, or adding an invented CFO — an unprotected pipeline silently passes
  that mistake to the board."*
- **Show:** **Lab → Live Demo** (`/`).

## 0:30 – 1:15 | Watch the Lab Failure Spread & Real Repair

1. Keep the source text: `Quarterly revenue reached $12.4 million with 142 enterprise customers.`
2. Under **Lab Simulated Mistake**, pick **`Wrong number`**, Target Agent **`Analysis`**, and
   click **`Verify & Re-Heal`**.
3. Point out the **`LAB / SIMULATED MISTAKE`** badge and step through the replay slider:
   - **Left (Unprotected):** real 4-agent pipeline runs unchecked — `$99.4 million` spreads through
     `analysis -> verification -> report` into the final answer.
   - **Right (AgentGuard):** real 4-agent pipeline catches the mismatch via strict unit/metric/
     value rules, preserves `research`, patches the root claim from the exact source sentence,
     **genuinely re-executes** only `verification` and `report` (attempt #2 rows in DB), and
     re-verifies `$12.4 million`.

## 1:15 – 1:45 | Measured Benchmark Numbers (`experiments/benchmark_summary.md`)

Run with **real** `sentence-transformers/all-MiniLM-L6-v2` + `cross-encoder/nli-deberta-v3-small` on CPU
(fails loudly if models cannot load): `.\.venv\Scripts\python.exe scripts\run_benchmark.py --mode MOCK`

**MOCK Mode (`hf_cpu_real`, `32/32` cases: `12` clean, `20` faulted across all 5 fault types):**

| System | Catch Rate | False Alarm Rate | Repair Success | Avg Affected Steps |
|---|---:|---:|---:|---:|
| Unprotected | `0.0%` (0/20) | `0.0%` (0/12) | `0.0%` (0/20) | `3.2` |
| 3x Majority Vote | `40.0%` (8/20) | `0.0%` (0/12) | `0.0%` (0/20) | `4.0` |
| AgentGuard | `100.0%` (20/20) | `0.0%` (0/12) | `100.0%` (20/20) | `1.8` |

- Real Tier 1 CPU latency (`184` checks): median **`113.544 ms`**, mean **`118.619 ms`**, p95 **`158.806 ms`** (cold load: `23.4 s`).
- Unsupported claims and hidden instructions are now **removed**, affected agents re-run, remaining facts re-verified, and removed text disclosed explicitly.

**LIVE Mode — Gemini (`hf_cpu_real`, `32/32` attempted: `12` clean, `20` faulted, `--live-only-agentguard`):**
- Real Tier 1 CPU latency (`106` checks): median **`236.184 ms`**, p95 **`296.178 ms`** (cold load: `15.5 s`).
- Raw across all 32 attempts (incl. provider/timeout errors): `50.0%` catch/repair (`10/20`), `8.3%` false alarm (`1/12`, `clean-retention`), `11` Gemini `ServiceUnavailableError`/`APIConnectionError`/`90s` timeout errors (including all `4` `hidden_instruction` cases).
- Completed without provider error (`21/32`: `11` clean, `10` faulted): **`10/10` caught & repaired (`0` missed faults)**, **`1/11` false alarm (`9.1%`)**.

## 1:45 – 2:15 | Honest Limits

- Open **Lab → Safety Limits** (`/settings`):
  - Disclose **Single-Key (Same Provider, Different Model)** when `ALLOW_SAME_PROVIDER_VERIFIER=true`
    — weaker independence than cross-provider.
  - Disclose **ML unavailable (rules-only)** on lean Vercel deployments (`ENABLE_TIER1_ML=false`)
    vs ~`200–464 ms`/claim on local CPU ML.
  - Show **`Secrets Exposed: False`** and note **Security Log → Verify Integrity**.

## 2:15 – 3:00 | One Clean Customer Run (Zero False Alarms)

1. Switch to **Customer → New Task** (`/workspace`).
2. Paste: `Nova Retail Q3 2026 revenue reached $12.4 million with 142 enterprise customers.`
   Task: `Report Q3 revenue and enterprise customer count.`
3. Run it -> opens `/my-runs/:executionId`:
   - Zero faults injected, zero false alarms (`All Clear`).
   - Show the **Claim vs Matched Source Sentence** side-by-side view and plain verdict.
   - Mention that if a customer ever disagrees with a repair, **`Reject & Restore Original`**
     restores the exact pre-repair text and marks the claim unverified.
