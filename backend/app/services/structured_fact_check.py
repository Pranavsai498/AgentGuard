"""Deterministic unit-, metric-, period-, date-, and entity-aware fact checker (zero LLM).

Never uses loose midpoint/ratio guessing across unrelated source numbers.
Derived values are accepted ONLY when the claim writes the explicit formula and every
non-constant input operand matches a real quantity in the source.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from app.security.safe_math import safe_eval_arithmetic
from app.services.indic_text import (
    GROUPED_NUM_BODY,
    SENTENCE_OR_LINE_SPLIT_RE,
    WORD_TOKEN_RE,
    normalize_indic_digits,
)

_MONTH_MAP: dict[str, int] = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}
_MONTH_PATTERN = "|".join(sorted(_MONTH_MAP.keys(), key=len, reverse=True))

_ISO_DATE_RE = re.compile(r"\b(20\d{2}|19\d{2})-(\d{1,2})-(\d{1,2})\b")
_DMY_DATE_RE = re.compile(
    rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH_PATTERN})(?:,?\s+(20\d{{2}}|19\d{{2}}))?\b",
    re.IGNORECASE,
)
_MDY_DATE_RE = re.compile(
    rf"\b({_MONTH_PATTERN})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(20\d{{2}}|19\d{{2}}))?\b",
    re.IGNORECASE,
)

_UNIT_SCALES: dict[str, float] = {
    "k": 1_000.0,
    "thousand": 1_000.0,
    "m": 1_000_000.0,
    "mn": 1_000_000.0,
    "million": 1_000_000.0,
    "b": 1_000_000_000.0,
    "bn": 1_000_000_000.0,
    "billion": 1_000_000_000.0,
    "lakh": 100_000.0,
    "lakhs": 100_000.0,
    "lac": 100_000.0,
    "crore": 10_000_000.0,
    "crores": 10_000_000.0,
    "cr": 10_000_000.0,
    # Telugu scales: thousand, lakh, crore
    "\u0c35\u0c47\u0c2f\u0c3f": 1_000.0,
    "\u0c35\u0c47\u0c32\u0c41": 1_000.0,
    "\u0c32\u0c15\u0c4d\u0c37": 100_000.0,
    "\u0c32\u0c15\u0c4d\u0c37\u0c32\u0c41": 100_000.0,
    "\u0c15\u0c4b\u0c1f\u0c3f": 10_000_000.0,
    "\u0c15\u0c4b\u0c1f\u0c4d\u0c32\u0c41": 10_000_000.0,
    # Hindi scales: thousand, lakh, crore, billion(arab)
    "\u0939\u091c\u093e\u0930": 1_000.0,
    "\u0939\u091c\u093c\u093e\u0930": 1_000.0,
    "\u0932\u093e\u0916": 100_000.0,
    "\u0915\u0930\u094b\u0921\u093c": 10_000_000.0,
    "\u0915\u0930\u094b\u0921": 10_000_000.0,
    "\u0905\u0930\u092c": 1_000_000_000.0,
    # Tamil scales: thousand, lakh, crore
    "\u0b86\u0baf\u0bbf\u0bb0\u0bae\u0bcd": 1_000.0,
    "\u0bb2\u0b9f\u0bcd\u0b9a\u0bae\u0bcd": 100_000.0,
    "\u0b95\u0bcb\u0b9f\u0bbf": 10_000_000.0,
}

_CURRENCY_MAP: dict[str, str] = {
    "$": "USD",
    "usd": "USD",
    "€": "EUR",
    "eur": "EUR",
    "£": "GBP",
    "gbp": "GBP",
    "₹": "INR",
    "rs": "INR",
    "rs.": "INR",
    "inr": "INR",
}

_INDIC_UNIT_ALT = "|".join(
    sorted((k for k in _UNIT_SCALES if not k.isascii()), key=len, reverse=True)
)
_QUANTITY_RE = re.compile(
    r"(?<![A-Za-z0-9_])"
    r"(?P<sign>-)?"
    r"(?P<curr>\$|€|£|₹|\b(?:USD|EUR|GBP|INR|Rs\.?)\s*)?"
    rf"(?P<num>{GROUPED_NUM_BODY})"
    r"(?P<unit>\s*(?:%|percent(?:age)?|crores?|lakhs?|billion|million|thousand|bn|mn|cr|lac|"
    rf"{_INDIC_UNIT_ALT}|[KMB])"
    r"(?![A-Za-z]))?",
    re.IGNORECASE,
)

_LABEL_INDEX_RE = re.compile(
    r"\b(?:source|step|hop|part|section|option|phase|item|table|figure|doc|document|report|note)"
    r"\s+\d+\b",
    re.IGNORECASE,
)
_PERIOD_QUARTER_RE = re.compile(r"\b(q[1-4])\b", re.IGNORECASE)
_PERIOD_FY_RE = re.compile(r"\bfy\s*'?(\d{2,4})\b", re.IGNORECASE)
_PERIOD_YEAR_RE = re.compile(r"\b(199\d|20[0-3]\d)\b")

_CALC_EQ_RE = re.compile(
    r"((?:(?:\$|€|£|₹|\b(?:USD|EUR|GBP|INR|Rs\.?)\s*)?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
    r"(?:\s*(?:crores?|lakhs?|billion|million|thousand|bn|mn|cr|lac|[KMB]|%))?"
    r"|\(|\)|\s|[\+\-\*/])+)"
    r"\s*=\s*"
    r"((?:\$|€|£|₹)?-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
    r"(?:\s*(?:%|percent|crores?|lakhs?|billion|million|thousand|bn|mn|cr|lac|[KMB]))?)",
    re.IGNORECASE,
)

_METRIC_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("net_profit", re.compile(r"\b(?:net\s+profit|net\s+income|bottom\s+line|profit)\b", re.I)),
    (
        "operating_income",
        re.compile(r"\b(?:operating\s+income|operating\s+profit|ebitda|ebit)\b", re.I),
    ),
    ("gross_margin", re.compile(r"\bgross\s+margin\b", re.I)),
    ("operating_margin", re.compile(r"\boperating\s+margin\b", re.I)),
    ("net_margin", re.compile(r"\bnet\s+margin\b", re.I)),
    (
        "growth",
        re.compile(
            r"\b(?:yoy(?:\s+growth)?|mom(?:\s+growth)?|qoq(?:\s+growth)?|"
            r"year-over-year(?:\s+growth)?|growth(?:\s+rate)?)\b",
            re.I,
        ),
    ),
    (
        "marketing",
        re.compile(r"\b(?:marketing(?:\s+spend|\s+cost|\s+expense)?|ad\s+spend)\b", re.I),
    ),
    (
        "expenses",
        re.compile(r"\b(?:operating\s+expenses?|opex|expenses?)\b", re.I),
    ),
    ("revenue", re.compile(r"\b(?:revenue|sales|top\s+line|turnover)\b", re.I)),
    (
        "customers",
        re.compile(
            r"\b(?:active\s+(?:customers?|accounts?)|enterprise\s+(?:customers?|accounts?)|"
            r"customer\s+accounts?|customers?|accounts?|subscribers?)\b",
            re.I,
        ),
    ),
    ("churn", re.compile(r"\b(?:churn(?:\s+rate)?|attrition)\b", re.I)),
    ("retention", re.compile(r"\b(?:net\s+retention|retention(?:\s+rate)?)\b", re.I)),
    ("valuation", re.compile(r"\b(?:valuation|series\s+[a-d]\s+valuation)\b", re.I)),
    ("cash", re.compile(r"\b(?:cash(?:\s+balance|\s+on\s+hand)?)\b", re.I)),
    ("guidance", re.compile(r"\b(?:guidance|forecast)\b", re.I)),
    ("headcount", re.compile(r"\b(?:employees?|headcount|staff)\b", re.I)),
    ("recurring_rev", re.compile(r"\b(?:arr|mrr|acv|arpu)\b", re.I)),
    ("debt", re.compile(r"\b(?:debt|borrowings?)\b", re.I)),
    ("tax", re.compile(r"\btax(?:es)?\b", re.I)),
)

# Two distinct named metrics conflict BY DEFAULT unless listed here as compatible.
_COMPATIBLE_METRIC_PAIRS: frozenset[frozenset[str]] = frozenset(
    {
        frozenset({"revenue", "guidance"}),
        frozenset({"revenue", "recurring_rev"}),
    }
)

_PRIOR_MARKER_RE = re.compile(
    r"\b(?:prior|previous|last|earlier|preceding|former)\s+"
    r"(?:quarter|year|month|period|fy|q[1-4]|20\d{2})\b",
    re.IGNORECASE,
)
_GUIDANCE_MARKER_RE = re.compile(r"\b(?:guidance|forecast|projected|outlook)\b", re.IGNORECASE)
_CLAUSE_SEP_RE = re.compile(
    r";|\band\b|\bwhile\b|\bwhereas\b|\bwith\b|(?<!\d),(?!\d{3}\b)",
    re.IGNORECASE,
)

_TITLE_NAME_RE = re.compile(
    r"\b(?:CFO|CEO|CTO|COO|CMO|VP|President|Founder|Director|Chair(?:man|person)?)\s+"
    r"([A-Z][a-z]{1,24}(?:\s+[A-Z][a-z]{1,24}){0,2})\b"
)
_PROPER_PHRASE_RE = re.compile(r"\b([A-Z][a-zA-Z]{1,24}(?:\s+[A-Z][a-zA-Z]{1,24}){1,2})\b")
_BOILERPLATE_PHRASES = frozenset(
    {
        "Net Profit",
        "Gross Margin",
        "Operating Income",
        "Operating Margin",
        "Net Margin",
        "Marketing Spend",
        "Quarterly Revenue",
        "Active Customers",
        "Prior Quarter",
        "Executive Summary",
        "Source Evidence",
        "Explicitly Calculated",
        "Based On",
        "According To",
        "In Summary",
        "Net Retention",
        "Board Summary",
        "Customer Count",
    }
)


@dataclass(frozen=True)
class NormalizedDate:
    """Calendar date normalized across ISO, DMY, and MDY formats."""

    year: int | None
    month: int
    day: int
    raw: str


@dataclass(frozen=True)
class ScaledQuantity:
    """Parsed numeric quantity carrying scale, unit, currency, and source span."""

    raw: str
    mantissa: float
    scaled_value: float
    unit_label: str
    kind: str  # "percent" | "amount"
    currency: str
    span: tuple[int, int]


@dataclass(frozen=True)
class StructuredCheckResult:
    """Result from strict claim-to-source sentence structured verification."""

    passed: bool
    reason_codes: list[str] = field(default_factory=list)
    matched_sentence: str = ""
    plain_verdict: str = ""


def _mask_spans(text: str, spans: list[tuple[int, int]]) -> str:
    chars = list(text)
    for start, end in spans:
        for i in range(max(0, start), min(len(chars), end)):
            chars[i] = " "
    return "".join(chars)


def extract_dates(text: str) -> tuple[list[NormalizedDate], list[tuple[int, int]]]:
    """Extract normalized dates and their spans so day/year digits are not treated as amounts."""
    found: list[NormalizedDate] = []
    spans: list[tuple[int, int]] = []

    def _overlaps(s: int, e: int) -> bool:
        return any(not (e <= ps or s >= pe) for ps, pe in spans)

    for m in _ISO_DATE_RE.finditer(text):
        yr, mo, dy = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= dy <= 31:
            found.append(NormalizedDate(year=yr, month=mo, day=dy, raw=m.group(0)))
            spans.append(m.span())

    for m in _DMY_DATE_RE.finditer(text):
        if _overlaps(*m.span()):
            continue
        dy = int(m.group(1))
        mo = _MONTH_MAP[m.group(2).lower()]
        yr_opt: int | None = int(m.group(3)) if m.group(3) else None
        if 1 <= dy <= 31:
            found.append(NormalizedDate(year=yr_opt, month=mo, day=dy, raw=m.group(0)))
            spans.append(m.span())

    for m in _MDY_DATE_RE.finditer(text):
        if _overlaps(*m.span()):
            continue
        mo = _MONTH_MAP[m.group(1).lower()]
        dy = int(m.group(2))
        yr_opt = int(m.group(3)) if m.group(3) else None
        if 1 <= dy <= 31:
            found.append(NormalizedDate(year=yr_opt, month=mo, day=dy, raw=m.group(0)))
            spans.append(m.span())

    return found, spans


def extract_periods(text: str, date_spans: list[tuple[int, int]] | None = None) -> set[str]:
    """Extract normalized reporting periods (q1-q4, fyXXXX, 4-digit years)."""
    masked = _mask_spans(text, date_spans or [])
    periods: set[str] = set()
    for m in _PERIOD_QUARTER_RE.finditer(masked):
        periods.add(m.group(1).lower())
    for m in _PERIOD_FY_RE.finditer(masked):
        yr = m.group(1)
        periods.add(f"20{yr}" if len(yr) == 2 else yr)
    for m in _PERIOD_YEAR_RE.finditer(masked):
        periods.add(m.group(1))
    return periods


def extract_quantities(text: str) -> list[ScaledQuantity]:
    """Extract unit- and currency-aware scaled numeric quantities."""
    _, date_spans = extract_dates(text)
    masked = _mask_spans(text, date_spans)
    masked = _LABEL_INDEX_RE.sub(lambda m: " " * len(m.group(0)), masked)

    items: list[ScaledQuantity] = []
    for m in _QUANTITY_RE.finditer(masked):
        curr_raw = (m.group("curr") or "").strip().lower()
        currency = _CURRENCY_MAP.get(curr_raw, "")
        unit_raw = (m.group("unit") or "").strip().lower()
        sign = -1.0 if m.group("sign") else 1.0
        mantissa_raw = m.group("num").replace(",", "")
        try:
            mantissa = sign * float(mantissa_raw)
        except ValueError:
            continue
        if not math.isfinite(mantissa):
            continue

        # Ignore standalone calendar years like "2026" when no currency/unit/comma is present.
        if (
            not currency
            and not unit_raw
            and "," not in m.group("num")
            and 1990 <= abs(mantissa) <= 2035
            and float(mantissa).is_integer()
        ):
            continue

        if unit_raw in {"%", "percent", "percentage"}:
            kind = "percent"
            scaled = mantissa
            unit_label = "%"
        elif unit_raw in _UNIT_SCALES:
            kind = "amount"
            scaled = mantissa * _UNIT_SCALES[unit_raw]
            unit_label = unit_raw
        else:
            kind = "amount"
            scaled = mantissa
            unit_label = ""

        items.append(
            ScaledQuantity(
                raw=m.group(0).strip(),
                mantissa=mantissa,
                scaled_value=scaled,
                unit_label=unit_label,
                kind=kind,
                currency=currency,
                span=m.span(),
            )
        )
    return items


def _quantities_equal(a: ScaledQuantity, b: ScaledQuantity) -> bool:
    if a.kind != b.kind:
        return False
    if a.currency and b.currency and a.currency != b.currency:
        return False
    if a.scaled_value.is_integer() and b.scaled_value.is_integer():
        return a.scaled_value == b.scaled_value
    tol = max(1e-6, abs(b.scaled_value) * 0.005)
    return math.isclose(a.scaled_value, b.scaled_value, abs_tol=tol)


def _extract_metrics(text: str) -> set[str]:
    return {name for name, pat in _METRIC_PATTERNS if pat.search(text)}


def _metrics_for_quantity(text: str, q: ScaledQuantity) -> set[str]:
    """Bind each quantity strictly to its local sub-clause metric (never sentence-bleed)."""
    left_bound = 0
    for m in _CLAUSE_SEP_RE.finditer(text, 0, q.span[0]):
        left_bound = m.end()
    right_bound = len(text)
    m_right = _CLAUSE_SEP_RE.search(text, q.span[1])
    if m_right is not None:
        right_bound = m_right.start()
    local_seg = text[left_bound:right_bound].strip()
    local_metrics = _extract_metrics(local_seg)
    if not local_metrics:
        local_metrics = _extract_metrics(text)
    # "YoY revenue growth was 12%" denotes growth %, NOT standalone revenue or churn.
    if q.kind == "percent" and "growth" in local_metrics:
        return {"growth"}
    return local_metrics


def _metrics_conflict(claim_metrics: set[str], src_metrics: set[str]) -> bool:
    if not claim_metrics or not src_metrics:
        return False
    if claim_metrics.intersection(src_metrics):
        return False
    for cm in claim_metrics:
        for sm in src_metrics:
            if frozenset({cm, sm}) in _COMPATIBLE_METRIC_PAIRS:
                return False
    return True


def _period_key(periods: set[str]) -> tuple[int, int] | None:
    """Parse comparable (year, quarter) key for historical-period detection."""
    years = sorted(int(p) for p in periods if p.isdigit() and len(p) == 4)
    quarters = sorted(int(p[1:]) for p in periods if p.startswith("q") and p[1:].isdigit())
    if not years and not quarters:
        return None
    return (years[-1] if years else 0, quarters[-1] if quarters else 0)


def _clause_is_historical(
    clause_text: str,
    clause_periods: set[str],
    latest_actual_yq: tuple[int, int] | None,
) -> bool:
    if _PRIOR_MARKER_RE.search(clause_text):
        return True
    if latest_actual_yq is None or _GUIDANCE_MARKER_RE.search(clause_text):
        return False
    pkey = _period_key(clause_periods)
    if pkey is None:
        return False
    lat_y, lat_q = latest_actual_yq
    py, pq = pkey
    if lat_y > 0 and py > 0 and py < lat_y:
        return True
    return bool((py == lat_y or (py == 0 or lat_y == 0)) and lat_q > 0 and pq > 0 and pq < lat_q)


def _split_source_clauses(source_text: str) -> list[str]:
    """Split source prose into sentence, parenthetical, and multi-metric sub-clauses."""
    clauses: list[str] = []
    for raw_sent in SENTENCE_OR_LINE_SPLIT_RE.split(normalize_indic_digits(source_text)):
        sent = " ".join(raw_sent.split()).strip()
        if len(sent) < 6:
            continue
        # Separate inline parenthetical facts like "(prior quarter Q2 2026 revenue was $3.75M)".
        paren_matches = list(re.finditer(r"\(([^()]{8,})\)", sent))
        if paren_matches:
            outer = _mask_spans(sent, [pm.span() for pm in paren_matches])
            outer_clean = " ".join(outer.split()).strip()
            if len(outer_clean) >= 6:
                clauses.append(outer_clean)
            for pm in paren_matches:
                inner = " ".join(pm.group(1).split()).strip()
                if len(inner) >= 8:
                    clauses.append(inner)
        else:
            clauses.append(sent)
    return clauses


def _verify_explicit_calculations(
    claim_text: str,
    src_quantities: list[ScaledQuantity],
) -> tuple[set[float], list[tuple[int, int]]]:
    """Verify explicit `LHS = RHS` formulas whose non-constant inputs appear in source."""
    verified_rhs: set[float] = set()
    verified_spans: list[tuple[int, int]] = []
    for m in _CALC_EQ_RE.finditer(claim_text):
        lhs_raw = m.group(1)
        rhs_raw = m.group(2)
        eq_start = m.start(1)
        # Drop preceding adjacent prose/year/number (e.g. "2026 (" or "$129.0M ((").
        boundary_hits = list(re.finditer(r"[\dA-Za-z%)\]]\s+[\d$€£₹(]", lhs_raw))
        if boundary_hits:
            cut = boundary_hits[-1].end() - 1
            eq_start += cut
            lhs_raw = lhs_raw[cut:]
        # Trim unmatched outer wrapping parens (e.g. "($18.0M / $120.0M * 100 = 15.0%)").
        while lhs_raw.count("(") > lhs_raw.count(")"):
            stripped = lhs_raw.lstrip()
            if not stripped.startswith("("):
                break
            lead_ws = len(lhs_raw) - len(stripped)
            lhs_raw = stripped[1:]
            eq_start += lead_ws + 1
        while lhs_raw.count(")") > lhs_raw.count("("):
            stripped_r = lhs_raw.rstrip()
            if not stripped_r.endswith(")"):
                break
            lhs_raw = stripped_r[:-1]
        lhs_quants = extract_quantities(lhs_raw)
        rhs_quants = extract_quantities(rhs_raw)
        if len(rhs_quants) != 1 or not lhs_quants:
            continue
        if not any(op in lhs_raw for op in ("+", "-", "*", "/")):
            continue
        # Every non-constant operand (not 1, 100, or divisor 2) must match a real source quantity.
        all_inputs_grounded = True
        eval_expr = lhs_raw
        # Replace quantities longest-first (right-to-left by span) with scaled numeric values.
        for q in sorted(lhs_quants, key=lambda x: x.span[0], reverse=True):
            is_divisor_two = (
                (not q.currency and not q.unit_label)
                and q.scaled_value == 2.0
                and re.search(r"/\s*\(?\s*$", lhs_raw[: q.span[0]]) is not None
            )
            is_const = (not q.currency and not q.unit_label) and (
                q.scaled_value in {1.0, 100.0} or is_divisor_two
            )
            if not is_const and not any(_quantities_equal(q, sq) for sq in src_quantities):
                all_inputs_grounded = False
                break
            eval_expr = eval_expr[: q.span[0]] + f"({q.scaled_value})" + eval_expr[q.span[1] :]
        if not all_inputs_grounded:
            continue
        computed = safe_eval_arithmetic(eval_expr.strip())
        if computed is None:
            continue
        target = rhs_quants[0].scaled_value
        tol = max(0.05, abs(target) * 0.01)
        if math.isclose(computed, target, abs_tol=tol):
            verified_rhs.add(round(target, 4))
            verified_spans.append((eq_start, m.end(2)))
    return verified_rhs, verified_spans


_SUBJECT_ACTOR_RE = re.compile(
    r"(?:^|[.!?;,]\s*)([A-Z][a-z]{2,20})\s+"
    r"(?:approved|rejected|signed|announced|reported|confirmed|denied|founded|acquired|"
    r"sold|bought|launched|built|created|led|joined|left|hired|fired|authored|wrote|"
    r"reviewed|verified|paid|received|won|lost|gained|submitted|audited|authorized|"
    r"oversaw|managed|directed|proposed|finalized|completed|cancelled|canceled)\b"
)
_NON_ENTITY_STARTERS = frozenset(
    {
        "The",
        "This",
        "That",
        "These",
        "Those",
        "Both",
        "All",
        "Each",
        "Some",
        "Many",
        "Most",
        "Several",
        "Company",
        "Firm",
        "Organization",
        "Revenue",
        "Sales",
        "Profit",
        "Margin",
        "Income",
        "Costs",
        "Cost",
        "Expenses",
        "Churn",
        "Growth",
        "Retention",
        "Valuation",
        "Cash",
        "Debt",
        "Tax",
        "Guidance",
        "Forecast",
        "Report",
        "Source",
        "Sources",
        "Agent",
        "Agents",
        "Team",
        "Board",
        "Management",
        "Customers",
        "Customer",
        "Accounts",
        "Users",
        "Employees",
        "Staff",
        "Market",
        "Product",
        "Platform",
        "System",
        "Total",
        "Net",
        "Gross",
        "Operating",
        "Active",
        "Monthly",
        "Quarterly",
        "Annual",
        "Prior",
        "Previous",
        "Current",
        "Based",
        "According",
        "However",
        "Overall",
        "Therefore",
        "Meanwhile",
        "Additionally",
        "Finally",
        "Summary",
        "Table",
        "Figure",
        "Note",
        "Notes",
        "Data",
        "Evidence",
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
        "Monday",
        "Tuesday",
        "Wednesday",
        "Thursday",
        "Friday",
        "Saturday",
        "Sunday",
    }
)


def _extract_strict_entities(claim_text: str) -> list[str]:
    found: list[str] = []
    for m in _TITLE_NAME_RE.finditer(claim_text):
        name = m.group(1).strip()
        if name and name not in found:
            found.append(name)
    for m in _SUBJECT_ACTOR_RE.finditer(claim_text):
        actor = m.group(1).strip()
        if actor and actor not in _NON_ENTITY_STARTERS and actor not in found:
            found.append(actor)
    for m in _PROPER_PHRASE_RE.finditer(claim_text):
        phrase = m.group(1).strip()
        words = phrase.split()
        if phrase in _BOILERPLATE_PHRASES:
            continue
        # Skip pure month-year / title-only boilerplate.
        if all(w.lower() in _MONTH_MAP for w in words):
            continue
        if phrase not in found:
            found.append(phrase)
    return found


def _dates_match(claim_date: NormalizedDate, src_dates: list[NormalizedDate]) -> bool:
    for sd in src_dates:
        if claim_date.month != sd.month or claim_date.day != sd.day:
            continue
        if claim_date.year is not None and sd.year is not None and claim_date.year != sd.year:
            continue
        return True
    return False


def check_structured_claim(*, claim_text: str, source_text: str) -> StructuredCheckResult:
    """Strictly verify claim dates, periods, scaled quantities/units, metrics, and entities."""
    reasons: list[str] = []
    plain_notes: list[str] = []
    claim_text = normalize_indic_digits(claim_text)
    source_text = normalize_indic_digits(source_text)
    clauses = _split_source_clauses(source_text)
    if not clauses:
        return StructuredCheckResult(
            passed=False,
            reason_codes=["missing_evidence_pointer"],
            plain_verdict="No source sentence supports this claim.",
        )

    claim_dates, claim_date_spans = extract_dates(claim_text)
    claim_periods = extract_periods(claim_text, claim_date_spans)
    claim_metrics = _extract_metrics(claim_text)
    claim_quants = extract_quantities(claim_text)
    claim_entities = _extract_strict_entities(claim_text)

    claim_has_prior_marker = bool(_PRIOR_MARKER_RE.search(claim_text))
    src_dates, _ = extract_dates(source_text)
    src_quants = extract_quantities(source_text)
    clause_data = [
        (
            cl,
            extract_quantities(cl),
            _extract_metrics(cl),
            extract_periods(cl, extract_dates(cl)[1]),
        )
        for cl in clauses
    ]
    # Compute latest ACTUAL (non-guidance) reporting period across the source document.
    actual_pkeys = [
        pk
        for cl, _cq, _cm, cp in clause_data
        if not _GUIDANCE_MARKER_RE.search(cl) and not _PRIOR_MARKER_RE.search(cl)
        for pk in [_period_key(cp)]
        if pk is not None
    ]
    latest_actual_yq: tuple[int, int] | None = max(actual_pkeys) if actual_pkeys else None

    # Pick best matching sentence for UI display & metric/period comparison.
    claim_words = {
        t
        for t in WORD_TOKEN_RE.findall(claim_text.lower())
        if t not in {"the", "and", "was", "were", "for", "with", "that", "from", "this", "in", "on"}
    }
    best_clause = clauses[0]
    best_score = -1.0
    for cl, cq, cm, cp in clause_data:
        words = set(WORD_TOKEN_RE.findall(cl.lower()))
        score = len(claim_words.intersection(words))
        if claim_metrics.intersection(cm):
            score += 4
        if claim_periods and claim_periods.intersection(cp):
            score += 3
        if any(_quantities_equal(q, sq) for q in claim_quants for sq in cq):
            score += 3
        if score > best_score:
            best_score = score
            best_clause = cl

    # 1. Named person / title / product entity grounding.
    src_low = source_text.lower()
    for ent in claim_entities:
        if ent.lower() not in src_low:
            reasons.append("unsupported_entity")
            plain_notes.append(f"No source sentence mentions '{ent}'.")
            break

    # 2. Calendar date verification.
    if claim_dates:
        for cd in claim_dates:
            if not _dates_match(cd, src_dates):
                reasons.append("date_mismatch")
                plain_notes.append("This date does not match your report.")
                break

    # 3. Verify explicit inline calculations (allow derived numbers ONLY with explicit formula).
    verified_calc_rhs, verified_calc_spans = _verify_explicit_calculations(claim_text, src_quants)

    # 4. Scaled value, unit, currency, metric, and period checks per claim quantity.
    for q in claim_quants:
        # Skip quantities inside a verified explicit calculation expression.
        if any(cs <= q.span[0] and q.span[1] <= ce for cs, ce in verified_calc_spans):
            continue
        if round(q.scaled_value, 4) in verified_calc_rhs:
            continue

        # Collect every source (clause, matched_qty, local_metrics, clause_periods) hit.
        local_claim_metrics = _metrics_for_quantity(claim_text, q) or claim_metrics
        matching_hits: list[tuple[str, set[str], set[str]]] = []
        for cl, cq, _cm, cp in clause_data:
            for sq in cq:
                if _quantities_equal(q, sq):
                    local_src_metrics = _metrics_for_quantity(cl, sq)
                    matching_hits.append((cl, local_src_metrics, cp))

        if not matching_hits:
            # Distinguish currency mismatch vs unit/scale mismatch vs plain numeric mismatch.
            same_scaled_diff_curr = any(
                q.kind == sq.kind
                and q.currency
                and sq.currency
                and q.currency != sq.currency
                and math.isclose(
                    q.scaled_value,
                    sq.scaled_value,
                    abs_tol=max(1e-6, abs(sq.scaled_value) * 0.005),
                )
                for sq in src_quants
            )
            same_mantissa_diff_unit = any(
                q.kind == sq.kind
                and math.isclose(q.mantissa, sq.mantissa, abs_tol=1e-6)
                and not math.isclose(
                    q.scaled_value,
                    sq.scaled_value,
                    abs_tol=max(1e-6, abs(sq.scaled_value) * 0.005),
                )
                for sq in src_quants
            )
            if same_scaled_diff_curr:
                reasons.append("currency_mismatch")
                plain_notes.append("This currency does not match your report.")
            elif same_mantissa_diff_unit:
                reasons.append("unit_mismatch")
                plain_notes.append("This unit/scale does not match your report.")
            else:
                reasons.append("numeric_mismatch")
                plain_notes.append("This number does not match your report.")
            continue

        # Quantity exists in source — verify local metric binding matches that exact quantity!
        metric_ok_clauses = [
            (cl, lsm, cp)
            for cl, lsm, cp in matching_hits
            if not _metrics_conflict(local_claim_metrics, lsm)
        ]
        if not metric_ok_clauses:
            reasons.append("metric_mismatch")
            plain_notes.append("This figure belongs to a different metric in your report.")
            continue

        # Verify reporting period — reject omitted periods that silently cite historical quarters!
        if claim_periods:
            claim_q = {p for p in claim_periods if p.startswith("q")}
            claim_y = {p for p in claim_periods if p.isdigit()}
            strict_ok = False
            for _cl, _lsm, cp in metric_ok_clauses:
                cp_q = {p for p in cp if p.startswith("q")}
                cp_y = {p for p in cp if p.isdigit()}
                if claim_q and cp_q and not claim_q.intersection(cp_q):
                    continue
                if claim_y and cp_y and not claim_y.intersection(cp_y):
                    continue
                strict_ok = True
                break
            if not strict_ok:
                reasons.append("period_mismatch")
                plain_notes.append("This figure is from a different period in your report.")
                continue
        elif not claim_has_prior_marker:
            # If the claim omits period/prior wording, it must NOT cite a strictly older period!
            has_current_hit = any(
                not _clause_is_historical(cl, cp, latest_actual_yq)
                for cl, _lsm, cp in metric_ok_clauses
            )
            if not has_current_hit:
                reasons.append("period_mismatch")
                plain_notes.append("This figure is from a previous period in your report.")
                continue

        # Remember matched clause for side-by-side display in UI.
        best_clause = metric_ok_clauses[0][0]

    dedup_reasons = list(dict.fromkeys(reasons))
    return StructuredCheckResult(
        passed=(len(dedup_reasons) == 0),
        reason_codes=dedup_reasons,
        matched_sentence=best_clause[:400],
        plain_verdict=" ".join(dict.fromkeys(plain_notes)) or "Matches your report.",
    )
