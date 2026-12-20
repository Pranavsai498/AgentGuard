# AgentGuard Metrics & Mathematical Definitions

Every number displayed in AgentGuard must come from real stored database runs. Never fabricate
statistics.

## 1. Node Trust Score (`beta_laplace_v1`)

For each agent node $a$, let:

- $v_a \ge 0$: claims emitted by $a$ with outcome `verified`
- $r_a \ge 0$: claims emitted by $a$ with outcome `rejected`
- $u_a \ge 0$: claims emitted by $a$ with outcome `needs_review` or `insufficient_evidence`
- $s_a \ge 0$: indirect prompt-injection findings attributed to $a$

With prior $\alpha_0 = 3.0$, $\beta_0 = 1.0$, and penalty weights $w_r = 2.5$, $w_u = 0.75$,
$w_s = 3.0$:

$$
T(a) = \text{clip}_{[0,1]}\!\left(
\frac{\alpha_0 + v_a}{\alpha_0 + \beta_0 + v_a + w_r r_a + w_u u_a + w_s s_a}
\right)
$$

- Initial score (no claims observed): $T_0 = 3 / 4 = 0.75$.
- **Quarantine rule:** `quarantined = true` if $T(a) < 0.45$, OR $s_a \ge 1$, OR $r_a \ge 2$.
- **Disclaimer:** $T(a)$ is an operational prioritization heuristic, not calibrated truth.

## 2. Live Customer & Protection Metrics (`customer_telemetry.py`)

Computed strictly from stored customer runs (`run_kind = "customer"`, excluding Lab runs):

- **Fix Success Rate:** fraction of incidents concluding with `fixed_and_verified`.
- **Avg Fix Attempts:** mean number of recorded Fix Ladder steps per incident.
- **Avg Time to Fix:** mean wall-clock `fix_latency_ms` across incidents.
- **Fix Cost (tokens):** total `fix_tokens_used` spent on incident remediation.
- **Provisional Rate:** fraction of runs delivering a `provisional` output after the ladder.
- **False Positive Rate:** fraction of verified/clean claims wrongly flagged in labeled checks.
- **Defense Overhead Ratio:** extra verification/fix tokens relative to total run tokens.

## 3. Tier 1 Verification Gate Signals (Zero LLM Calls)

1. **Injection Scanner:** pre-NFKC detection of zero-width/bidi unicode, homoglyphs, override
   phrases, hidden HTML/markdown directives, base64 blobs, and delimiter breakouts.
2. **Schema & Evidence Check:** confirms `evidence_ids` map to real captured `EvidenceRecord`
   rows.
3. **Rule-Based Numeric & Polarity Check:** parses comma-separated numbers (`18,400`, `$50,000`)
   and checks exact/derived values and direction polarity across the **full** anchored source text.
4. **Focused Snippet Grounding + MiniLM + DeBERTa:** `_select_best_evidence_snippet` selects the
   top 1–2 matching source lines/sentences before scoring with
   `sentence-transformers/all-MiniLM-L6-v2` and `cross-encoder/nli-deberta-v3-small`, avoiding
   full-document dilution.
   - Wrong numbers, polarity contradictions, injections, missing evidence, and NLI contradictions
     (`>= 0.65`) always fail strictly.
   - Model confidence scores are **signals only**, never proof of truth.

### Recent Real CPU Tier 1 Check (Focused Snippet Fix, 8 Sample Claims)

Measured locally on CPU with real `all-MiniLM-L6-v2` + `nli-deberta-v3-small` against real policy
and Q3 report excerpts:

- **7/7 true claims:** `verified` (similarity `0.68–1.00`, entailment `0.67–1.00`).
- **1/1 wrong number** (`$910K` / `21.0%` vs `$610K` / `14.5%`): `rejected` (`contradiction:1.00`,
  `numeric_check_passed=False`).
- **Latency note:** CPU inference averages ~`100–350 ms`/claim warm (above the original `50 ms`
  target), plus cold model warmup on first load.
