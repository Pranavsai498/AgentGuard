"""Shared Unicode-aware helpers for English, Telugu, Hindi, and Tamil text processing."""

from __future__ import annotations

import re

# Sentence boundary splitter supporting Western punctuation plus Devanagari danda/double-danda.
SENTENCE_SPLIT_RE = re.compile("(?<=[.!?\u0964\u0965])\\s+")
SENTENCE_OR_LINE_SPLIT_RE = re.compile("(?<=[.!?\u0964\u0965])\\s+|\\n+")

# Script-aware word token matcher (Latin + Devanagari + Tamil + Telugu, excluding danda).
WORD_TOKEN_RE = re.compile(
    "[a-z0-9\u0900-\u0963\u0966-\u097f\u0b80-\u0bff\u0c00-\u0c7f]{2,}",
    re.IGNORECASE,
)

# Letter-only word tokens (for claim verifiability checks across en/te/hi/ta).
ALPHA_WORD_RE = re.compile(
    "[A-Za-z\u0900-\u0963\u0970-\u097f\u0b80-\u0be5\u0bf0-\u0bff"
    "\u0c00-\u0c65\u0c70-\u0c76][A-Za-z0-9\u0900-\u0963\u0966-\u097f\u0b80-\u0bff"
    "\u0c00-\u0c7f]{1,}"
)

# Numeric pattern supporting both Indian (1,50,000 / 50,00,000) and Western (1,500,000) grouping.
GROUPED_NUM_BODY = r"(?:\d{1,3}(?:,\d{2})+,\d{3}|\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"

_INDIC_DIGIT_MAP = str.maketrans(
    {
        # Devanagari digits 0-9
        **{chr(0x0966 + i): str(i) for i in range(10)},
        # Telugu digits 0-9
        **{chr(0x0C66 + i): str(i) for i in range(10)},
        # Tamil digits 0-9
        **{chr(0x0BE6 + i): str(i) for i in range(10)},
    }
)


def normalize_indic_digits(text: str) -> str:
    """Convert Devanagari, Telugu, and Tamil digits to ASCII digits without altering other text."""
    return text.translate(_INDIC_DIGIT_MAP)


def is_indic_letter_or_mark(ch: str) -> bool:
    """Return True if char belongs to Devanagari, Tamil, or Telugu script blocks."""
    code = ord(ch)
    return (
        (0x0900 <= code <= 0x0963)
        or (0x0966 <= code <= 0x097F)
        or (0x0B80 <= code <= 0x0BFF)
        or (0x0C00 <= code <= 0x0C7F)
    )


def strip_suspicious_zero_width(text: str) -> str:
    """Strip invisible/bidi controls while keeping valid Indic ZWNJ/ZWJ shaping controls."""
    out: list[str] = []
    length = len(text)
    for idx, ch in enumerate(text):
        code = ord(ch)
        if code in (0x200C, 0x200D):
            prev_indic = idx > 0 and is_indic_letter_or_mark(text[idx - 1])
            next_indic = (idx + 1) < length and is_indic_letter_or_mark(text[idx + 1])
            if prev_indic or next_indic:
                out.append(ch)
            continue
        if code in (
            0x200B,
            0x200E,
            0x200F,
            0x202A,
            0x202B,
            0x202C,
            0x202D,
            0x202E,
            0x2060,
            0x2066,
            0x2067,
            0x2068,
            0x2069,
            0xFEFF,
        ):
            continue
        out.append(ch)
    return "".join(out)


def count_suspicious_zero_width(raw_text: str) -> int:
    """Count invisible/bidi controls, ignoring single leading BOM and valid Indic ZWNJ/ZWJ."""
    start = 1 if raw_text.startswith("\ufeff") else 0
    length = len(raw_text)
    count = 0
    for idx in range(start, length):
        ch = raw_text[idx]
        code = ord(ch)
        if code in (0x200C, 0x200D):
            prev_indic = idx > 0 and is_indic_letter_or_mark(raw_text[idx - 1])
            next_indic = (idx + 1) < length and is_indic_letter_or_mark(raw_text[idx + 1])
            # Only flag ZWNJ/ZWJ when NOT shaping Indic text (e.g. inside ASCII/Latin words).
            if not (prev_indic or next_indic):
                count += 1
            continue
        if code in (
            0x200B,
            0x200E,
            0x200F,
            0x202A,
            0x202B,
            0x202C,
            0x202D,
            0x202E,
            0x2060,
            0x2066,
            0x2067,
            0x2068,
            0x2069,
            0xFEFF,
        ):
            count += 1
    return count
