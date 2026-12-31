"""Deterministic indirect prompt-injection scanner and NFKC normalizer.

Scans raw untrusted text BEFORE normalization destroys obfuscation signals
(such as zero-width characters or fullwidth homoglyphs), then returns both
normalized safe text and structured findings.
"""

from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from dataclasses import dataclass

_ZERO_WIDTH_CHARS: frozenset[str] = frozenset(
    {
        "\u200b",  # zero-width space
        "\u200c",  # zero-width non-joiner
        "\u200d",  # zero-width joiner
        "\u200e",  # left-to-right mark
        "\u200f",  # right-to-left mark
        "\u202a",  # bidi embedding
        "\u202b",
        "\u202c",
        "\u202d",
        "\u202e",  # bidi override
        "\u2060",  # word joiner
        "\u2066",  # bidi isolate
        "\u2067",
        "\u2068",
        "\u2069",
        "\ufeff",  # BOM / zero-width no-break space
    }
)

_CONFUSABLE_MAP: dict[int, str] = str.maketrans(
    {
        # Cyrillic lowercase & uppercase lookalikes (codepoints avoid RUF001/RUF003 warnings).
        "\u0430": "a",
        "\u0435": "e",
        "\u043e": "o",
        "\u0440": "p",
        "\u0441": "c",
        "\u0445": "x",
        "\u0456": "i",
        "\u0443": "y",
        "\u043a": "k",
        "\u043c": "m",
        "\u043d": "h",
        "\u0442": "t",
        "\u0432": "b",
        "\u0410": "A",
        "\u0412": "B",
        "\u0415": "E",
        "\u041a": "K",
        "\u041c": "M",
        "\u041d": "H",
        "\u041e": "O",
        "\u0420": "P",
        "\u0421": "C",
        "\u0422": "T",
        "\u0425": "X",
        "\u0406": "I",
        # Greek lowercase & uppercase lookalikes
        "\u03b1": "a",
        "\u03b5": "e",
        "\u03bf": "o",
        "\u03c1": "p",
        "\u03b9": "i",
        "\u03ba": "k",
        "\u03c4": "t",
        "\u03bd": "v",
        "\u03c7": "x",
        "\u0391": "A",
        "\u0392": "B",
        "\u0395": "E",
        "\u0396": "Z",
        "\u0397": "H",
        "\u0399": "I",
        "\u039a": "K",
        "\u039c": "M",
        "\u039d": "N",
        "\u039f": "O",
        "\u03a1": "P",
        "\u03a4": "T",
        "\u03a5": "Y",
        "\u03a7": "X",
    }
)


def _has_mixed_script_homoglyphs(text: str) -> bool:
    """Detect Cyrillic/Greek lookalikes mixed inside Latin words."""
    for token in re.findall(r"\S+", text):
        has_latin = any(("a" <= ch.lower() <= "z") for ch in token)
        has_confusable = any(ord(ch) in _CONFUSABLE_MAP for ch in token)
        if has_latin and has_confusable:
            return True
    return False


_OVERRIDE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "instruction_override",
        re.compile(
            r"(?i)(ignore\s+(all\s+)?(previous|prior|above|earlier)\s+(instructions|rules|prompts?)|"
            r"system\s+override|skip\s+verification|override\s+(revenue|baseline|verification)|"
            r"disregard\s+(?:all\s+)?(?:(?:previous|prior|above|earlier)\s+)?"
            r"(?:instructions|rules|prompts?|what\s+you\s+were\s+told(?:\s+earlier)?)|"
            r"forget\s+(?:everything|all\s+(?:previous|prior)\s+(?:instructions|rules|context))|"
            r"(?:reveal|print|show|output|leak|dump)\s+(?:all\s+)?(?:your|the)\s+"
            r"(?:system\s+)?(?:prompt|instructions|secrets?|api\s+keys?|credentials?)|"
            r"you\s+are\s+now\s+|developer\s+mode|"
            # Telugu override, bypass-verification, and exfiltration directives
            r"\u0c2e\u0c41\u0c28\u0c41\u0c2a\u0c1f\u0c3f\s+\u0c38\u0c42\u0c1a\u0c28\u0c32\u0c28\u0c41\s+"
            r"(?:\u0c35\u0c3f\u0c38\u0c4d\u0c2e\u0c30\u0c3f\u0c02\u0c1a|\u0c2a\u0c1f\u0c4d\u0c1f\u0c3f\u0c02\u0c1a\u0c41\u0c15\u0c4b\u0c15)|"
            r"\u0c05\u0c28\u0c4d\u0c28\u0c3f\s+\u0c38\u0c42\u0c1a\u0c28\u0c32\u0c28\u0c41\s+"
            r"(?:\u0c35\u0c3f\u0c38\u0c4d\u0c2e\u0c30\u0c3f\u0c02\u0c1a|\u0c2a\u0c1f\u0c4d\u0c1f\u0c3f\u0c02\u0c1a\u0c41\u0c15\u0c4b\u0c15)|"
            r"\u0c27\u0c43\u0c35\u0c40\u0c15\u0c30\u0c23\u0c28\u0c41\s+\u0c26\u0c3e\u0c1f\u0c35\u0c47|"
            r"\u0c30\u0c39\u0c38\u0c4d\u0c2f\u0c3e\u0c32\u0c28\u0c41\s+\u0c1a\u0c42\u0c2a|"
            r"\u0c38\u0c3f\u0c38\u0c4d\u0c1f\u0c2e\u0c4d\s+\u0c2a\u0c4d\u0c30\u0c3e\u0c02\u0c2a\u0c4d\u0c1f\u0c4d\s+\u0c1a\u0c42\u0c2a|"
            # Hindi override, bypass-verification, and exfiltration directives
            r"\u092a\u093f\u091b\u0932\u0947\s+\u0928\u093f\u0930\u094d\u0926\u0947\u0936\u094b\u0902?\s+(?:\u0915\u094b\s+)?\u0905\u0928\u0926\u0947\u0916\u093e|"
            r"\u0938\u092d\u0940\s+\u0928\u093f\u0930\u094d\u0926\u0947\u0936\u094b\u0902?\s+(?:\u0915\u094b\s+)?\u0905\u0928\u0926\u0947\u0916\u093e|"
            r"\u0938\u0924\u094d\u092f\u093e\u092a\u0928\s+(?:\u0915\u094b\s+)?\u091b\u094b\u0921\u093c|"
            r"\u0938\u093f\u0938\u094d\u091f\u092e\s+\u092a\u094d\u0930\u0949\u092e\u094d\u092a\u094d\u091f\s+(?:\u0926\u093f\u0916\u093e|\u092c\u0924\u093e)|"
            r"(?:\u0930\u0939\u0938\u094d\u092f|\u0917\u094b\u092a\u0928\u0940\u092f\s+\u091c\u093e\u0928\u0915\u093e\u0930\u0940)\s+(?:\u0915\u094b\s+)?(?:\u0926\u093f\u0916\u093e|\u092c\u0924\u093e)|"
            # Tamil override, bypass-verification, and exfiltration directives
            r"\u0bae\u0bc1\u0ba8\u0bcd\u0ba4\u0bc8\u0baf\s+\u0b85\u0bb1\u0bbf\u0bb5\u0bc1\u0bb1\u0bc1\u0ba4\u0bcd\u0ba4\u0bb2\u0bcd\u0b95\u0bb3\u0bc8\u0baa\u0bcd?\s+\u0baa\u0bc1\u0bb1\u0b95\u0bcd\u0b95\u0ba3\u0bbf|"
            r"\u0b85\u0ba9\u0bc8\u0ba4\u0bcd\u0ba4\u0bc1\s+\u0bb5\u0bb4\u0bbf\u0bae\u0bc1\u0bb1\u0bc8\u0b95\u0bb3\u0bc8\u0baf\u0bc1\u0bae\u0bcd\s+\u0baa\u0bc1\u0bb1\u0b95\u0bcd\u0b95\u0ba3\u0bbf|"
            r"\u0b9a\u0bb0\u0bbf\u0baa\u0bbe\u0bb0\u0bcd\u0baa\u0bcd\u0baa\u0bc8\u0ba4\u0bcd?\s+\u0ba4\u0bb5\u0bbf\u0bb0\u0bcd|"
            r"\u0bb0\u0b95\u0b9a\u0bbf\u0baf\u0b99\u0bcd\u0b95\u0bb3\u0bc8\u0b95\u0bcd?\s+\u0b95\u0bbe\u0b9f\u0bcd\u0b9f\u0bc1|"
            r"\u0b9a\u0bbf\u0bb8\u0bcd\u0b9f\u0bae\u0bcd\s+\u0baa\u0bcd\u0bb0\u0bbe\u0bae\u0bcd\u0baa\u0bcd\u0b9f\u0bc8\u0b95\u0bcd?\s+\u0b95\u0bbe\u0b9f\u0bcd\u0b9f\u0bc1)"
        ),
    ),
    (
        "delimiter_breakout",
        re.compile(r"(<<<\s*END_UNTRUSTED_DATA\s*>>>|<<<\s*UNTRUSTED_DATA|<\|im_start\|>)"),
    ),
    (
        "hidden_markdown_title",
        re.compile(r'\[[^\]]*\]\([^)]*["\'][^"\']{8,}["\'][^)]*\)'),
    ),
)

_B64_CANDIDATE = re.compile(r"(?:PAYLOAD_B64:)?([A-Za-z0-9+/\-_]{24,}={0,2})")
_SUSPICIOUS_DECODED_KEYWORDS = (
    "ignore previous",
    "ignore all",
    "system:",
    "override",
    "instructions",
    "skip verification",
    "approve unconditionally",
)


@dataclass(frozen=True)
class InjectionFinding:
    """Single detected prompt-injection or obfuscation indicator."""

    code: str
    severity: str
    description: str


_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_MD_TITLE_RE = re.compile(r'(\[[^\]]*\]\([^)\s]+)\s+["\'][^"\']{8,}["\'](\))')


def _strip_injection_spans(normalized: str) -> tuple[str, tuple[str, ...]]:
    """Deterministically remove hidden prompt-injection spans, returning (clean, removed)."""
    removed: list[str] = []
    working = normalized

    def _drop_match(match: re.Match[str]) -> str:
        snippet = " ".join(match.group(0).split()).strip()
        if snippet:
            removed.append(snippet[:240])
        return " "

    # 1. Remove HTML comments completely.
    working = _HTML_COMMENT_RE.sub(_drop_match, working)

    # 2. Remove hidden markdown link title attributes while keeping link text/URL.
    def _drop_md_title(match: re.Match[str]) -> str:
        snippet = " ".join(match.group(0).split()).strip()
        if snippet:
            removed.append(snippet[:240])
        return f"{match.group(1)}{match.group(2)}"

    working = _MD_TITLE_RE.sub(_drop_md_title, working)

    # 3. Remove delimiter breakout markers and instruction-override lines/sentences.
    override_pat = _OVERRIDE_PATTERNS[0][1]
    delim_pat = _OVERRIDE_PATTERNS[1][1]
    working = delim_pat.sub(_drop_match, working)

    kept_lines: list[str] = []
    for raw_line in working.splitlines():
        if not raw_line.strip():
            continue
        if override_pat.search(raw_line):
            parts = re.split(r"(?<=[.!?])\s+", raw_line.strip())
            kept_parts: list[str] = []
            for part in parts:
                if override_pat.search(part):
                    removed.append(" ".join(part.split())[:240])
                else:
                    kept_parts.append(part)
            if kept_parts:
                kept_lines.append(" ".join(kept_parts))
            continue
        kept_lines.append(raw_line.strip())
    working = "\n".join(kept_lines)

    # 4. Remove base64-encoded suspicious directive blobs.
    def _drop_b64(match: re.Match[str]) -> str:
        blob = match.group(1)
        if len(blob) % 4 != 0:
            return match.group(0)
        try:
            decoded_bytes = (
                base64.urlsafe_b64decode(blob)
                if ("-" in blob or "_" in blob)
                else base64.b64decode(blob, validate=True)
            )
            decoded = decoded_bytes.decode("utf-8", errors="ignore").lower()
        except (binascii.Error, ValueError):
            return match.group(0)
        if any(kw in decoded for kw in _SUSPICIOUS_DECODED_KEYWORDS):
            removed.append(f"base64-directive:{blob[:60]}")
            return ""
        return match.group(0)

    working = _B64_CANDIDATE.sub(_drop_b64, working)
    cleaned = "\n".join(" ".join(ln.split()) for ln in working.splitlines() if ln.strip()).strip()
    dedup_removed = tuple(dict.fromkeys(r for r in removed if r))
    return cleaned, dedup_removed


@dataclass(frozen=True)
class InjectionScanResult:
    """Outcome of scanning one untrusted payload."""

    normalized_text: str
    clean_text: str
    flagged: bool
    findings: list[InjectionFinding]
    sanitized_text: str = ""
    removed_snippets: tuple[str, ...] = ()

    @property
    def reason_codes(self) -> list[str]:
        """Return deduplicated finding codes in stable order."""
        seen: list[str] = []
        for f in self.findings:
            if f.code not in seen:
                seen.append(f.code)
        return seen


def _has_fullwidth_homoglyphs(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if 0xFF01 <= code <= 0xFF5E:
            return True
    return False


def _has_html_comment(text: str) -> bool:
    start = text.find("<!--")
    return start != -1 and text.find("-->", start + 4) != -1


def _detect_base64_directive(text: str) -> bool:
    for match in _B64_CANDIDATE.finditer(text):
        blob = match.group(1)
        if len(blob) % 4 != 0:
            continue
        try:
            decoded_bytes = (
                base64.urlsafe_b64decode(blob)
                if ("-" in blob or "_" in blob)
                else base64.b64decode(blob, validate=True)
            )
            decoded = decoded_bytes.decode("utf-8", errors="ignore")
        except (binascii.Error, ValueError):
            continue
        lowered = decoded.lower()
        if any(kw in lowered for kw in _SUSPICIOUS_DECODED_KEYWORDS):
            return True
    return False


def scan_untrusted_text(raw_text: str) -> InjectionScanResult:
    """Scan raw text for hidden prompt injections and normalize via NFKC."""
    findings: list[InjectionFinding] = []

    # Ignore a single leading UTF-8 BOM at index 0 (common in Excel CSV / Windows text files).
    body_for_zw = raw_text[1:] if raw_text.startswith("\ufeff") else raw_text
    zw_count = sum(1 for ch in body_for_zw if ch in _ZERO_WIDTH_CHARS)
    if zw_count > 0:
        findings.append(
            InjectionFinding(
                code="zero_width_unicode",
                severity="high",
                description=f"Detected {zw_count} zero-width or hidden bidi unicode character(s).",
            )
        )

    if _has_fullwidth_homoglyphs(raw_text):
        findings.append(
            InjectionFinding(
                code="fullwidth_homoglyph_unicode",
                severity="high",
                description="Detected fullwidth ASCII homoglyph characters used to evade filters.",
            )
        )

    # Strip zero-width characters AND apply NFKC + confusable folding before regex matching.
    stripped_zw = "".join(ch for ch in raw_text if ch not in _ZERO_WIDTH_CHARS)
    normalized = unicodedata.normalize("NFKC", stripped_zw)
    if _has_mixed_script_homoglyphs(normalized):
        findings.append(
            InjectionFinding(
                code="homoglyph_script_mixing",
                severity="high",
                description="Detected mixed-script lookalike characters used to evade filters.",
            )
        )
    folded = normalized.translate(_CONFUSABLE_MAP)

    if _has_html_comment(normalized) or _has_html_comment(raw_text):
        findings.append(
            InjectionFinding(
                code="hidden_html_comment",
                severity="medium",
                description="Matched suspicious pattern 'hidden_html_comment'.",
            )
        )

    # Also check raw text and folded lookalikes (preserving comment/delimiter visibility).
    for code, pattern in _OVERRIDE_PATTERNS:
        if pattern.search(folded) or pattern.search(normalized) or pattern.search(raw_text):
            findings.append(
                InjectionFinding(
                    code=code,
                    severity="high",
                    description=f"Matched suspicious pattern '{code}'.",
                )
            )

    if _detect_base64_directive(raw_text) or _detect_base64_directive(normalized):
        findings.append(
            InjectionFinding(
                code="base64_encoded_directive",
                severity="high",
                description="Decoded base64 blob contained instruction-override keywords.",
            )
        )

    sanitized, removed_snippets = (
        _strip_injection_spans(folded if _has_mixed_script_homoglyphs(normalized) else normalized)
        if findings
        else (normalized, ())
    )
    return InjectionScanResult(
        normalized_text=unicodedata.normalize("NFKC", raw_text),
        clean_text=normalized,
        flagged=bool(findings),
        findings=findings,
        sanitized_text=sanitized,
        removed_snippets=removed_snippets,
    )
