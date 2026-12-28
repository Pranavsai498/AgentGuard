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

Lead with **real LIVE Gemini results** (with real `sentence-transformers/all-MiniLM-L6-v2` +
`cross-encoder/nli-deberta-v3-small` on CPU; `scripts/run_benchmark.py` fails loudly if models
cannot load):

**LIVE Mode — Gemini (`hf_cpu_real`, `32/32` completed: `12` clean, `20` faulted, `0` errored runs):**

| Metric | Before | After |
|---|---:|---:|
| Errored / timed-out runs | `11 / 32` | **`0 / 32`** |
| Fault catch rate | `50.0%` (`10/20`) | **`95.0%` (`19/20`)** |
| Fault repair success | `50.0%` (`10/20`) | **`85.0%` (`17/20`)** |
| Clean false alarm rate | `8.3%` (`1/12`) | `8.3%` (`1/12`, `clean-retention`) |
| Avg full LIVE latency | `95.2 s` | **`25.6 s`** |
| Real Tier 1 CPU latency (`154` checks) | mean `220.9 ms`, p95 `296.2 ms` | mean **`35.7 ms`**, p95 **`132.2 ms`** *(p95 above 50 ms)* |

- Non-perfect LIVE cases (disclose honestly): `clean-retention` (`1` false alarm), `fault-date-2`
  & `fault-contra-3` (`provisional`), `fault-date-4` (`needs_attention` / counted as miss).
- **Stage Backup:** if live Wi-Fi or Gemini fails on stage, click **`Replay Recorded Run`** on
  **Live Demo** (`GET /demo/recorded-run`), clearly badged **`Recorded run`**.

**Secondary MOCK Mode (`hf_cpu_real`, `32/32` cases: `12` clean, `20` faulted):**
- Unprotected `0/20` · 3x Majority Vote `8/20` (`40.0%`) · **AgentGuard `20/20` caught & repaired, `0/12` false alarms** (Tier 1 median **`75.74 ms`**, p95 **`105.20 ms`**, avg run **`357.73 ms`**).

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
