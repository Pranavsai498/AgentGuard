"""Circuit breaker: critical-failure stop, cosine-similarity loop detector, and hard limits."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field

_WORD_RE = re.compile(r"[a-z0-9]+")


def text_cosine_similarity(text_a: str, text_b: str) -> float:
    """Compute deterministic bag-of-words cosine similarity in [0.0, 1.0]."""
    counts_a = Counter(_WORD_RE.findall(text_a.lower()))
    counts_b = Counter(_WORD_RE.findall(text_b.lower()))
    if not counts_a or not counts_b:
        return 0.0
    common = set(counts_a.keys()).intersection(counts_b.keys())
    dot = sum(counts_a[k] * counts_b[k] for k in common)
    norm_a = math.sqrt(sum(v * v for v in counts_a.values()))
    norm_b = math.sqrt(sum(v * v for v in counts_b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return round(dot / (norm_a * norm_b), 4)


@dataclass(frozen=True)
class CircuitBreakerTrip:
    """Structured record emitted whenever a safety stop condition fires."""

    reason_code: str
    message: str
    metric_value: float | None = None


@dataclass
class CircuitBreaker:
    """Enforces kill switch, hop/retry/token/time limits, critical stops, and loop detection."""

    max_hops: int = 12
    max_retries: int = 2
    token_budget: int = 20_000
    time_limit_seconds: float = 120.0
    max_critical_failures: int = 2
    loop_similarity_threshold: float = 0.90
    loop_repeat_limit: int = 2
    kill_switch_active: bool = False

    _recent_messages: list[str] = field(default_factory=list)
    _critical_failures: int = 0
    _loop_hits: int = 0

    def check_limits(
        self,
        *,
        hop_index: int,
        retries_used: int,
        tokens_used: int,
        elapsed_seconds: float,
    ) -> CircuitBreakerTrip | None:
        """Return a CircuitBreakerTrip if any hard guardrail limit is breached."""
        if self.kill_switch_active:
            return CircuitBreakerTrip(
                reason_code="kill_switch_active",
                message="Global kill switch halted execution immediately.",
            )
        if hop_index > self.max_hops:
            return CircuitBreakerTrip(
                reason_code="max_hops_exceeded",
                message=f"Exceeded maximum hops ({hop_index}/{self.max_hops}).",
                metric_value=float(hop_index),
            )
        if retries_used > self.max_retries:
            return CircuitBreakerTrip(
                reason_code="max_retries_exceeded",
                message=f"Exceeded maximum retries ({retries_used}/{self.max_retries}).",
                metric_value=float(retries_used),
            )
        if tokens_used > self.token_budget:
            return CircuitBreakerTrip(
                reason_code="token_budget_exceeded",
                message=f"Exceeded token budget ({tokens_used}/{self.token_budget}).",
                metric_value=float(tokens_used),
            )
        if elapsed_seconds > self.time_limit_seconds:
            return CircuitBreakerTrip(
                reason_code="time_limit_exceeded",
                message=f"Exceeded time limit ({elapsed_seconds:.2f}s/{self.time_limit_seconds}s).",
                metric_value=round(elapsed_seconds, 2),
            )
        return None

    def record_critical_failure(self, detail: str) -> CircuitBreakerTrip | None:
        """Track consecutive critical failures (injection, corruption, or hard errors)."""
        self._critical_failures += 1
        if self._critical_failures >= self.max_critical_failures:
            return CircuitBreakerTrip(
                reason_code="critical_failure_stop",
                message=(
                    f"Circuit breaker opened after {self._critical_failures} critical failure(s): "
                    f"{detail}"
                ),
                metric_value=float(self._critical_failures),
            )
        return None

    def record_message_and_check_loop(self, message_text: str) -> CircuitBreakerTrip | None:
        """Detect oscillating or stuck critique loops via cosine similarity."""
        if self._recent_messages:
            max_sim = max(
                text_cosine_similarity(message_text, prev) for prev in self._recent_messages[-4:]
            )
            if max_sim >= self.loop_similarity_threshold:
                self._loop_hits += 1
                if self._loop_hits >= self.loop_repeat_limit:
                    return CircuitBreakerTrip(
                        reason_code="cosine_loop_detected",
                        message=(
                            f"Loop breaker stopped execution: cosine similarity "
                            f"{max_sim:.2f} >= {self.loop_similarity_threshold:.2f} repeated "
                            f"{self._loop_hits} time(s)."
                        ),
                        metric_value=max_sim,
                    )
            else:
                self._loop_hits = 0
        self._recent_messages.append(message_text)
        return None
