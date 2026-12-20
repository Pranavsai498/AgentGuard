"""Model-agnostic LiteLLM gateway with caching, retries, timeouts, and token budgets."""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, SecretStr, ValidationError

from app.core.config import Settings

logger = logging.getLogger(__name__)

TModel = TypeVar("TModel", bound=BaseModel)


class LLMGatewayError(RuntimeError):
    """Base error raised by the LLM gateway."""


class MissingCredentialsError(LLMGatewayError):
    """Raised when no valid API key is configured for the requested provider."""


class LocalOnlyModeError(LLMGatewayError):
    """Raised when an external LLM call is attempted under LOCAL_ONLY_MODE=true."""


class KillSwitchActiveError(LLMGatewayError):
    """Raised when GLOBAL_KILL_SWITCH blocks execution."""


class RunStoppedError(LLMGatewayError):
    """Raised when cooperative cancellation is requested."""


class BudgetExceededError(LLMGatewayError):
    """Raised when a run exceeds its configured token budget."""


class RunTimeoutError(LLMGatewayError):
    """Raised when a run exceeds its configured time limit."""


class RateLimitExhaustedError(LLMGatewayError):
    """Raised when bounded retries on rate-limit (HTTP 429) errors are exhausted."""


class BillingExhaustedError(LLMGatewayError):
    """Raised when a provider rejects requests due to zero credits or billing quota."""


class SchemaValidationError(LLMGatewayError):
    """Raised when LLM JSON fails strict Pydantic validation after bounded retries."""


@dataclass(frozen=True)
class GatewayResult[TModel: BaseModel]:
    """Result envelope returned by LiteLLMGateway.generate_structured."""

    output: TModel
    model: str
    tokens_used: int
    prompt_tokens: int
    completion_tokens: int
    latency_ms: float
    is_cached: bool
    cache_key: str
    attempts: int


class RunBudgetTracker:
    """Thread-safe per-run token budget, wall-clock timeout, and cancellation tracker."""

    def __init__(
        self,
        *,
        token_budget: int,
        time_limit_seconds: float,
        stop_event: threading.Event | None = None,
    ) -> None:
        self.token_budget = token_budget
        self.time_limit_seconds = time_limit_seconds
        self.stop_event = stop_event or threading.Event()
        self._lock = threading.Lock()
        self._start = time.monotonic()
        self._tokens_used = 0

    @property
    def tokens_used(self) -> int:
        """Total tokens recorded across all calls in this run."""
        with self._lock:
            return self._tokens_used

    @property
    def elapsed_seconds(self) -> float:
        """Elapsed wall-clock seconds since run start."""
        return time.monotonic() - self._start

    @property
    def remaining_seconds(self) -> float:
        """Seconds left before the run hits time_limit_seconds."""
        return max(0.0, self.time_limit_seconds - self.elapsed_seconds)

    def check_available(self, *, kill_switch_active: bool) -> None:
        """Assert kill switch, stop request, timeout, and token budget allow another call."""
        if kill_switch_active:
            raise KillSwitchActiveError("Execution blocked: GLOBAL_KILL_SWITCH is active.")
        if self.stop_event.is_set():
            raise RunStoppedError("Execution stopped by user request.")
        if self.elapsed_seconds >= self.time_limit_seconds:
            raise RunTimeoutError(f"Run exceeded time limit of {self.time_limit_seconds:.1f}s.")
        with self._lock:
            if self._tokens_used >= self.token_budget:
                raise BudgetExceededError(
                    f"Run exhausted token budget ({self._tokens_used}/{self.token_budget})."
                )

    def record_usage(self, tokens: int) -> None:
        """Accumulate tokens used and raise if the run exceeded its token budget."""
        safe_tokens = max(0, tokens)
        with self._lock:
            self._tokens_used += safe_tokens
            current = self._tokens_used
        if current > self.token_budget:
            raise BudgetExceededError(f"Run exceeded token budget ({current}/{self.token_budget}).")


def compute_cache_key(*, model: str, system_prompt: str, user_prompt: str, seed: int) -> str:
    """Compute a deterministic SHA-256 cache key for (model, prompt, seed)."""
    canonical = json.dumps(
        {
            "model": model.strip(),
            "system": system_prompt,
            "prompt": user_prompt,
            "seed": seed,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class CachedCompletion:
    """Cached raw LLM text and token metadata for deterministic replay."""

    raw_text: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    model: str


class ResponseCache:
    """Thread-safe deterministic cache (in-memory or SQLite-backed for offline replay)."""

    def __init__(self, cache_path: Path | None = None) -> None:
        self._lock = threading.Lock()
        self._memory: dict[str, CachedCompletion] = {}
        self._cache_path = cache_path
        if cache_path is not None:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(cache_path) as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS llm_cache (
                        cache_key TEXT PRIMARY KEY,
                        model TEXT NOT NULL,
                        raw_text TEXT NOT NULL,
                        prompt_tokens INTEGER NOT NULL,
                        completion_tokens INTEGER NOT NULL,
                        total_tokens INTEGER NOT NULL
                    )
                    """
                )
                conn.commit()

    def get(self, key: str) -> CachedCompletion | None:
        """Retrieve a cached completion by key, or None on miss."""
        with self._lock:
            if key in self._memory:
                return self._memory[key]
            if self._cache_path is None:
                return None
            with sqlite3.connect(self._cache_path) as conn:
                row = conn.execute(
                    "SELECT model, raw_text, prompt_tokens, completion_tokens, total_tokens "
                    "FROM llm_cache WHERE cache_key = ?",
                    (key,),
                ).fetchone()
            if row is None:
                return None
            entry = CachedCompletion(
                model=str(row[0]),
                raw_text=str(row[1]),
                prompt_tokens=int(row[2]),
                completion_tokens=int(row[3]),
                total_tokens=int(row[4]),
            )
            self._memory[key] = entry
            return entry

    def set(self, key: str, value: CachedCompletion) -> None:
        """Persist a completion under its deterministic cache key."""
        with self._lock:
            self._memory[key] = value
            if self._cache_path is None:
                return
            with sqlite3.connect(self._cache_path) as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO llm_cache
                    (cache_key, model, raw_text, prompt_tokens, completion_tokens, total_tokens)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        key,
                        value.model,
                        value.raw_text,
                        value.prompt_tokens,
                        value.completion_tokens,
                        value.total_tokens,
                    ),
                )
                conn.commit()


def _extract_json_text(raw: str) -> str:
    stripped = raw.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 2 and lines[-1].strip().startswith("```"):
            return "\n".join(lines[1:-1]).strip()
    return stripped


def _is_billing_exhausted_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        marker in msg
        for marker in (
            "no credits remaining",
            "insufficient_quota",
            "exceeded your current quota",
            "credit balance is too low",
            "billing hard limit",
            "add credits to continue",
        )
    )


def _is_rate_limit_error(exc: Exception) -> bool:
    if _is_billing_exhausted_error(exc):
        return False
    name = type(exc).__name__.lower()
    if "ratelimit" in name:
        return True
    status_code = getattr(exc, "status_code", None)
    if status_code == 429:
        return True
    msg = str(exc).lower()
    return "rate limit" in msg or "429" in msg or "quota exceeded" in msg


def _is_transient_error(exc: Exception) -> bool:
    name = type(exc).__name__.lower()
    return any(
        token in name
        for token in ("timeout", "apiconnection", "serviceunavailable", "internalserver")
    )


def _extract_response_fields(response: Any) -> tuple[str, int, int, int]:
    choices = getattr(response, "choices", None)
    if choices is None and isinstance(response, dict):
        choices = response.get("choices")
    if not choices:
        raise LLMGatewayError("LLM provider returned an empty response.")
    first = choices[0]
    message = first.get("message") if isinstance(first, dict) else getattr(first, "message", None)
    content = (
        message.get("content") if isinstance(message, dict) else getattr(message, "content", "")
    )
    raw_text = content if isinstance(content, str) else json.dumps(content)

    usage = (
        response.get("usage") if isinstance(response, dict) else getattr(response, "usage", None)
    )
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    if isinstance(usage, dict):
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)
        total_tokens = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))
    elif usage is not None:
        prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
        completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
        total_tokens = int(getattr(usage, "total_tokens", 0) or (prompt_tokens + completion_tokens))
    return raw_text, prompt_tokens, completion_tokens, total_tokens


CompletionFn = Callable[..., Any]


def _default_litellm_completion(**kwargs: Any) -> Any:
    import litellm  # imported lazily to keep startup and MOCK mode fast

    return litellm.completion(**kwargs)


class LiteLLMGateway:
    """Hardened LiteLLM adapter enforcing keys, local-only mode, retries, cache, and budgets."""

    def __init__(
        self,
        settings: Settings,
        *,
        cache: ResponseCache | None = None,
        completion_fn: CompletionFn | None = None,
        call_timeout_seconds: float = 30.0,
        backoff_base_seconds: float = 0.25,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._settings = settings
        self._cache = cache or ResponseCache()
        self._completion_fn = completion_fn or _default_litellm_completion
        self._call_timeout_seconds = call_timeout_seconds
        self._backoff_base_seconds = backoff_base_seconds
        self._sleep_fn = sleep_fn

    def _resolve_provider_key(self, model: str) -> tuple[str, str]:
        lowered = model.lower()
        provider: str
        secret: SecretStr | None
        if lowered.startswith(("gemini/", "google/", "vertex_ai/")):
            provider, secret = "gemini", self._settings.gemini_api_key
        elif lowered.startswith(("openai/", "gpt-")):
            provider, secret = "openai", self._settings.openai_api_key
        elif lowered.startswith(("anthropic/", "claude")):
            provider, secret = "anthropic", self._settings.anthropic_api_key
        else:
            provider, secret = (
                self._settings.llm_default_provider.lower(),
                (self._settings.gemini_api_key),
            )

        if secret is None:
            raise MissingCredentialsError(
                f"Missing API key for provider '{provider}' (model '{model}'). "
                "Add the key to backend .env or run in MOCK mode."
            )
        raw = secret.get_secret_value().strip()
        if not raw or raw.startswith("your-"):
            raise MissingCredentialsError(
                f"Placeholder or empty API key for provider '{provider}' (model '{model}'). "
                "Add a valid key to backend .env or run in MOCK mode."
            )
        return provider, raw

    def generate_structured(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        output_model: type[TModel],
        seed: int,
        budget: RunBudgetTracker,
        max_retries: int = 2,
        max_schema_retries: int = 1,
    ) -> GatewayResult[TModel]:
        """Call LiteLLM (or replay cache) and validate JSON strictly with Pydantic."""
        if self._settings.local_only_mode:
            raise LocalOnlyModeError(
                "LIVE LLM calls are blocked while LOCAL_ONLY_MODE=true. "
                "Switch to MOCK mode or set LOCAL_ONLY_MODE=false in backend .env."
            )

        budget.check_available(kill_switch_active=self._settings.global_kill_switch)
        provider, api_key = self._resolve_provider_key(model)

        cache_key = compute_cache_key(
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            seed=seed,
        )
        cached = self._cache.get(cache_key)
        if cached is not None:
            parsed = output_model.model_validate(json.loads(_extract_json_text(cached.raw_text)))
            budget.record_usage(cached.total_tokens)
            return GatewayResult(
                output=parsed,
                model=cached.model,
                tokens_used=cached.total_tokens,
                prompt_tokens=cached.prompt_tokens,
                completion_tokens=cached.completion_tokens,
                latency_ms=0.0,
                is_cached=True,
                cache_key=cache_key,
                attempts=0,
            )

        schema_json = json.dumps(output_model.model_json_schema(), ensure_ascii=True)
        augmented_system = (
            f"{system_prompt}\n\n"
            "Respond ONLY with valid JSON matching this JSON Schema (no markdown commentary):\n"
            f"{schema_json}"
        )
        messages: list[dict[str, str]] = [
            {"role": "system", "content": augmented_system},
            {"role": "user", "content": user_prompt},
        ]

        start = time.perf_counter()
        attempts = 0
        schema_failures = 0
        total_prompt = 0
        total_completion = 0
        total_tokens = 0

        while True:
            budget.check_available(kill_switch_active=self._settings.global_kill_switch)
            remaining = budget.remaining_seconds
            if remaining <= 0.0:
                raise RunTimeoutError(
                    f"Run exceeded time limit of {budget.time_limit_seconds:.1f}s."
                )
            call_timeout = min(self._call_timeout_seconds, remaining)

            for retry_idx in range(max_retries + 1):
                attempts += 1
                try:
                    response = self._completion_fn(
                        model=model,
                        messages=messages,
                        api_key=api_key,
                        seed=seed,
                        temperature=0.0,
                        timeout=call_timeout,
                        response_format={"type": "json_object"},
                        drop_params=True,
                        max_retries=0,
                    )
                    break
                except Exception as exc:
                    if _is_billing_exhausted_error(exc):
                        logger.warning(
                            "LLM provider billing exhausted; skipping retries",
                            extra={
                                "provider": provider,
                                "model": model,
                                "error_type": type(exc).__name__,
                            },
                        )
                        raise BillingExhaustedError(
                            f"Provider '{provider}' has no remaining billing credits for "
                            f"'{model}'. Add credits or switch the model in backend .env."
                        ) from exc
                    if _is_rate_limit_error(exc):
                        if retry_idx >= max_retries:
                            raise RateLimitExhaustedError(
                                f"Provider '{provider}' rate limit persisted after "
                                f"{attempts} attempt(s). Please retry shortly."
                            ) from exc
                        self._sleep_fn(self._backoff_base_seconds * (2**retry_idx))
                        continue
                    if _is_transient_error(exc) and retry_idx < max_retries:
                        self._sleep_fn(self._backoff_base_seconds * (2**retry_idx))
                        continue
                    logger.warning(
                        "LLM call failed",
                        extra={
                            "provider": provider,
                            "model": model,
                            "error_type": type(exc).__name__,
                        },
                    )
                    raise LLMGatewayError(
                        f"LLM call to '{model}' failed ({type(exc).__name__})."
                    ) from exc

            raw_text, p_tok, c_tok, tot_tok = _extract_response_fields(response)
            total_prompt += p_tok
            total_completion += c_tok
            total_tokens += tot_tok
            budget.record_usage(tot_tok)

            try:
                parsed_obj = json.loads(_extract_json_text(raw_text))
                validated = output_model.model_validate(parsed_obj)
            except (json.JSONDecodeError, ValidationError) as exc:
                schema_failures += 1
                if schema_failures > max_schema_retries:
                    raise SchemaValidationError(
                        f"LLM output from '{model}' failed schema validation after "
                        f"{schema_failures} attempt(s)."
                    ) from exc
                messages.append({"role": "assistant", "content": raw_text[:4000]})
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "Your previous output failed JSON schema validation. "
                            "Return ONLY corrected JSON matching the schema."
                        ),
                    }
                )
                continue

            latency_ms = (time.perf_counter() - start) * 1000.0
            self._cache.set(
                cache_key,
                CachedCompletion(
                    raw_text=raw_text,
                    prompt_tokens=total_prompt,
                    completion_tokens=total_completion,
                    total_tokens=total_tokens,
                    model=model,
                ),
            )
            return GatewayResult(
                output=validated,
                model=model,
                tokens_used=total_tokens,
                prompt_tokens=total_prompt,
                completion_tokens=total_completion,
                latency_ms=round(latency_ms, 2),
                is_cached=False,
                cache_key=cache_key,
                attempts=attempts,
            )
