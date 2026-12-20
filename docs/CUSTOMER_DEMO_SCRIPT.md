# AgentGuard Demo Scripts

## A. 2-Minute Customer Mode Demo (Zero Forced Faults)

Keep the **`LIVE · REAL LLM`** (or **`MOCK · DETERMINISTIC`**) badge visible throughout.

| Time | Click / Action | What Judges See |
| --- | --- | --- |
| `0:00–0:20` | Open `http://127.0.0.1:5173` -> **Sign In** -> sign up & **Create Workspace** | Server assigns **`customer`** role automatically (never trusts client roles). Lab views are hidden and blocked (`403`). |
| `0:20–0:50` | On **New Task** (`/workspace`), click **"Check metrics against a report"** (or paste/upload `.txt`/`.csv`/`.pdf`/`.docx` + optional public URL) -> click **Start Run** | Zero faults injected. Dynamic **Planner/Router** builds the team & DAG from the user's real document. Clean facts verify cleanly via focused-snippet Tier 1 (`MiniLM` + `DeBERTa` + numeric/polarity rules). |
| `0:50–1:30` | Review the run output (`/my-runs/:executionId`) and **Issues & Fixes** (`/incidents`) | If any claim is genuinely uncertain, **Human Approval Needed** appears immediately at the top (duplicates grouped) with **Approve** / **Reject** buttons. Real mistakes run the 7-step Fix Ladder (re-ground from source snippet, soften unsupported claims — never invent, or escalate `Provisional`). |
| `1:30–2:00` | Scroll to **Ask AI** (or open `/ask`) and ask:<br/>1. *"Why was a claim flagged?"*<br/>2. *"Please re-verify this claim with Tier 2."* | Q1 cites exact claim/evidence IDs strictly from stored org data (deterministic retrieval — zero hallucinated citations). Q2 requires explicit confirmation via an HMAC confirmation token. |

---

## B. 1-Minute Admin / Lab Demo (4 Focused Governance Views)

1. **Live Demo** (`/`): compare **Trusted Source Text** (`$12.4 million`) vs **Agent Draft** (`$19.8 million`) and click **Verify & Re-Heal** (no fault injection). Click **Load Clean Draft** -> **Verify & Re-Heal** for a calm green pass. Also shows real DB org totals, recent security events, and **Admin Showcase** replays.
2. **Claim Map** (`/provenance-dag`): select any completed run -> inspect interactive React Flow graph, trust scores, evidence snippets, and `nx.descendants` blast radius.
3. **Security Log** (`/audit-logs`): click **Verify Integrity** to validate the SHA-256 hash-chained append-only audit log.
4. **Safety Limits** (`/settings`): show **`Secrets Exposed: False`**, active mode, kill switch, caps, and honest **Verifier Independence** (`Single-Key (Same Provider, Different Model)` when using only Gemini, or `Cross-Provider Independent` when two providers are configured).
