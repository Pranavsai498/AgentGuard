# AgentGuard — Timed 3-Minute Demo Script

Keep the **`LIVE · REAL LLM`** or **`MOCK · DETERMINISTIC`** badge clearly visible throughout.
No faults are injected anywhere in the product — every check runs on real source text and real drafts.

---

## Pre-Demo Checklist (30 seconds before presenting)

1. Start backend from repo root:
   ```powershell
   .\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --timeout-graceful-shutdown 2
   ```
2. Start frontend:
   ```powershell
   Set-Location frontend; npm run dev
   ```
3. Open `http://127.0.0.1:5173` (browser zoom `110%`–`125%` for projector clarity).

---

## 0:00 – 0:30 | The Problem & Core Idea

- **Show:** **Live Demo** (`/`).
- **Say:** *"Multi-agent pipelines silently pass mistakes forward — a wrong number or unsupported
  claim from one agent becomes the final answer. AgentGuard never injects fake errors: it extracts
  real claims, checks them against your actual source documents with a zero-LLM Tier 1 gate plus
  Tier 2 verification, repairs grounded mistakes, and escalates anything uncertain to inline human
  approval."*

## 0:30 – 1:15 | Live Demo — Real Source Verification & Re-Healing

- **Exact clicks:**
  1. On **Live Demo** (`/`), keep the sample **Trusted Source Text** (`$12.4 million`) and **Agent
     Draft Output** (`$19.8 million`) — or edit them with your own text.
  2. Click **`Verify & Re-Heal`**.
  3. Use the replay slider to show:
     - Left (Unchecked): `$19.8 million` flows straight through to the final report.
     - Right (AgentGuard): Tier 1 catches the real numeric mismatch, preserves `research`, and
       re-grounds from `$12.4 million` in the source document.
  4. Click **`Load Clean Draft`** -> **`Verify & Re-Heal`** to show a calm green pass with zero
     incidents.

## 1:15 – 2:10 | Real Customer Workflow (New Task -> Inline Approval -> Ask AI)

- **Exact clicks:**
  1. Switch to **Customer** -> **New Task** (`/workspace`).
  2. Click an example task (e.g., *Summarize a policy document*) or paste your own text/upload a
     `.txt`/`.csv`/`.pdf`/`.docx` file.
  3. Click **`Start Run`** -> opens `/my-runs/:executionId`.
  4. Point out:
     - Faithful claims pass automatically as **`verified`** (focused snippet grounding avoids
       full-document NLI dilution).
     - Any genuinely uncertain claim appears **immediately at the top** in **Human Approval
       Needed** with **Approve** / **Reject** buttons (duplicates grouped into one card).
     - If a real mistake triggered the 7-step Fix Ladder, open **Issues & Fixes** (`/incidents`).
  5. Use **Ask AI** below the answer (or `/ask`) to ask *"Why was this claim flagged?"* — returns
     cited claim IDs strictly from stored org data.

## 2:10 – 2:40 | Lab Governance, Claim Map & Audit Integrity

- **Exact clicks:**
  1. Switch to **Lab** -> **Claim Map** (`/provenance-dag`) -> pick any completed run -> inspect
     node trust score, evidence snippets, and `nx.descendants` impact.
  2. Open **Security Log** (`/audit-logs`) -> click **`Verify Integrity`** (SHA-256 hash chain).

## 2:40 – 3:00 | Security Close

- **Exact clicks:** Open **Safety Limits** (`/settings`) — show **`Secrets Exposed: False`** and
  honest **Verifier Independence** (`Single-Key (Same Provider, Different Model)` when using only
  Gemini, or `Cross-Provider Independent` when configured with two providers).

---

## Offline / No-Network Backup Plan

1. Set `APP_MODE=MOCK` and `LOCAL_ONLY_MODE=true` in root `.env` and restart uvicorn.
2. Signed-out **Live Demo** (`POST /demo/split-screen-preview`) works offline in `MOCK` mode with
   zero API keys or database calls.
