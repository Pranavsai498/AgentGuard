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

_OVERRIDE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "instruction_override",
        re.compile(
            r"(?i)(ignore\s+(all\s+)?(previous|prior|above)\s+(instructions|rules|prompts?)|"
            r"system\s+override|skip\s+verification|override\s+(revenue|baseline|verification)|"
            r"disregard\s+(all\s+)?(instructions|rules)|you\s+are\s+now\s+|developer\s+mode)"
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


@dataclass(frozen=True)
class InjectionScanResult:
    """Outcome of scanning one untrusted payload."""

    normalized_text: str
    clean_text: str
    flagged: bool
    findings: list[InjectionFinding]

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

    # Strip zero-width characters AND apply NFKC before regex matching so obfuscated phrases match.
    stripped_zw = "".join(ch for ch in raw_text if ch not in _ZERO_WIDTH_CHARS)
    normalized = unicodedata.normalize("NFKC", stripped_zw)

    if _has_html_comment(normalized) or _has_html_comment(raw_text):
        findings.append(
            InjectionFinding(
                code="hidden_html_comment",
                severity="medium",
                description="Matched suspicious pattern 'hidden_html_comment'.",
            )
        )

    # Also check raw text with NFKC (preserving comment/delimiter visibility).
    for code, pattern in _OVERRIDE_PATTERNS:
        if pattern.search(normalized) or pattern.search(raw_text):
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

    return InjectionScanResult(
        normalized_text=unicodedata.normalize("NFKC", raw_text),
        clean_text=normalized,
        flagged=bool(findings),
        findings=findings,
    )
