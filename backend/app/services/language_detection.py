"""Deterministic Unicode-script language detector for en, te, hi, and ta (zero external deps)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

SupportedLang = Literal["en", "te", "hi", "ta"]
_INDIC_LANGS: tuple[SupportedLang, ...] = ("te", "hi", "ta")
_ALL_LANGS: tuple[SupportedLang, ...] = ("te", "hi", "ta", "en")


@dataclass(frozen=True)
class LanguageDetectionResult:
    """Detected primary language and script composition without mutating source text."""

    primary_language: SupportedLang
    detected_languages: tuple[SupportedLang, ...]
    is_mixed: bool
    script_ratios: dict[str, float]
    confidence: float


def _char_script(ch: str) -> SupportedLang | None:
    code = ord(ch)
    if 0x0C00 <= code <= 0x0C7F:
        return "te"
    if 0x0900 <= code <= 0x097F:
        return "hi"
    if 0x0B80 <= code <= 0x0BFF:
        return "ta"
    if ("A" <= ch <= "Z") or ("a" <= ch <= "z"):
        return "en"
    return None


def detect_language(text: str) -> LanguageDetectionResult:
    """Identify primary language and mixed-language status from Unicode script counts."""
    counts: dict[SupportedLang, int] = {"en": 0, "te": 0, "hi": 0, "ta": 0}
    for ch in text:
        script = _char_script(ch)
        if script is not None:
            counts[script] += 1

    total = sum(counts.values())
    if total == 0:
        return LanguageDetectionResult(
            primary_language="en",
            detected_languages=("en",),
            is_mixed=False,
            script_ratios={"en": 1.0, "te": 0.0, "hi": 0.0, "ta": 0.0},
            confidence=0.0,
        )

    ratios: dict[str, float] = {k: round(v / total, 4) for k, v in counts.items()}
    # Rank Indic scripts slightly ahead when an Indic document contains a small share of
    # Latin acronyms/IDs (e.g., "Q3", "SOC2", "AgentGuard", "$4.2M").
    present_indic: list[SupportedLang] = [lang for lang in _INDIC_LANGS if counts[lang] > 0]
    significant_langs: tuple[SupportedLang, ...] = tuple(
        lang for lang in _ALL_LANGS if counts[lang] >= 3 and (counts[lang] / total) >= 0.1
    )
    if not significant_langs:
        top_only: SupportedLang = max(counts, key=lambda k: counts[k])
        significant_langs = (top_only,)

    primary: SupportedLang
    if present_indic:
        top_indic = max(present_indic, key=lambda k: counts[k])
        if counts[top_indic] / total >= 0.25 or counts[top_indic] >= counts["en"]:
            primary = top_indic
        else:
            primary = "en"
    else:
        primary = "en"

    is_mixed = len(significant_langs) > 1
    confidence = round(counts[primary] / total, 4)
    return LanguageDetectionResult(
        primary_language=primary,
        detected_languages=significant_langs,
        is_mixed=is_mixed,
        script_ratios=ratios,
        confidence=confidence,
    )
