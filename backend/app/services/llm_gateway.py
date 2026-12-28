"""Model-agnostic LiteLLM gateway with caching, retries, timeouts, and token budgets."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import closing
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


def compute_cache_key(
    *,
    model: str,
    system_prompt: str,
    user_prompt: str,
    seed: int,
    schema_hash: str = "",
    max_tokens: int | None = None,
) -> str:
    """Compute a deterministic SHA-256 cache key for (model, prompt, seed, schema, max_tokens)."""
    canonical = json.dumps(
        {
            "model": model.strip(),
            "system": system_prompt,
            "prompt": user_prompt,
            "seed": seed,
            "schema_hash": schema_hash,
            "max_tokens": max_tokens,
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
            with closing(sqlite3.connect(cache_path)) as conn:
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
            with closing(sqlite3.connect(self._cache_path)) as conn:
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
            with closing(sqlite3.connect(self._cache_path)) as conn:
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
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", stripped, re.IGNORECASE)
    if fence_match is not None:
        return fence_match.group(1).strip()
    first_brace = stripped.find("{")
    last_brace = stripped.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        return stripped[first_brace : last_brace + 1].strip()
    return stripped


def _extract_finish_reason(response: Any) -> str:
    choices = getattr(response, "choices", None)
    if choices is None and isinstance(response, dict):
        choices = response.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        reason = (
            first.get("finish_reason")
            if isinstance(first, dict)
            else getattr(first, "finish_reason", None)
        )
        if reason is not None:
            return str(reason).lower()
    return ""


def _is_billing_exhausted_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    # Hard billing / zero-credit markers take priority over URL/endpoint strings.
    if any(
        hard in msg
        for hard in (
            "no credits remaining",
            "insufficient_quota",
            "credit balance is too low",
            "billing hard limit",
            "add credits to continue",
            "limit: 0",
        )
    ):
        return True
    # Gemini per-minute / free-tier HTTP 429 errors often say "exceeded your current quota";
    # treat those as retryable rate limits when explicit per-minute/retry hints are present.
    if any(
        rl_hint in msg
        for rl_hint in (
            "per minute",
            "per-minute",
            "retrydelay",
            "retry in ",
            "requests per",
            "tokens per",
            "rate_limit",
            "ratelimit",
            " rpm",
            " tpm",
        )
    ):
        return False
    return "exceeded your current quota" in msg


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
    status_code = getattr(exc, "status_code", None)
    if status_code in {408, 500, 502, 503, 504, 529}:
        return True
    name = type(exc).__name__.lower()
    return any(
        token in name
        for token in (
            "timeout",
            "apiconnection",
            "connecterror",
            "serviceunavailable",
            "internalserver",
        )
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
        call_timeout_seconds: float = 20.0,
        backoff_base_seconds: float = 0.5,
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
            provider = self._settings.llm_default_provider.lower()
            if provider in {"gemini", "google"}:
                secret = self._settings.gemini_api_key
            elif provider == "openai":
                secret = self._settings.openai_api_key
            elif provider in {"anthropic", "claude"}:
                secret = self._settings.anthropic_api_key
            else:
                raise MissingCredentialsError(
                    f"Unsupported LLM provider '{provider}' for model '{model}'."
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
        max_tokens: int | None = None,
        fallback_models: tuple[str, ...] = (),
    ) -> GatewayResult[TModel]:
        """Call LiteLLM (or replay cache) and validate JSON strictly with Pydantic."""
        if self._settings.local_only_mode:
            raise LocalOnlyModeError(
                "LIVE LLM calls are blocked while LOCAL_ONLY_MODE=true. "
                "Switch to MOCK mode or set LOCAL_ONLY_MODE=false in backend .env."
            )

        budget.check_available(kill_switch_active=self._settings.global_kill_switch)
        candidate_models: list[str] = [model]
        for fb in fallback_models:
            clean_fb = fb.strip()
            if clean_fb and clean_fb not in candidate_models:
                candidate_models.append(clean_fb)

        schema_json = json.dumps(
            output_model.model_json_schema(), ensure_ascii=True, sort_keys=True
        )
        schema_hash = hashlib.sha256(schema_json.encode("utf-8")).hexdigest()[:16]

        last_transient_error: LLMGatewayError | None = None
        for idx, active_model in enumerate(candidate_models):
            try:
                active_provider, active_api_key = self._resolve_provider_key(active_model)
            except MissingCredentialsError:
                if idx == 0:
                    raise
                continue

            cache_key = compute_cache_key(
                model=active_model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                seed=seed,
                schema_hash=schema_hash,
                max_tokens=max_tokens,
            )
            cached = self._cache.get(cache_key)
            if cached is not None:
                try:
                    parsed = output_model.model_validate(
                        json.loads(_extract_json_text(cached.raw_text))
                    )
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
                except (json.JSONDecodeError, ValidationError):
                    logger.warning("Ignoring corrupt or schema-mismatched cached LLM entry")

            augmented_system = (
                f"{system_prompt}\n\n"
                "Respond ONLY with valid JSON matching this JSON Schema "
                "(no markdown commentary):\n"
                f"{schema_json}"
            )
            messages: list[dict[str, str]] = [
                {"role": "system", "content": augmented_system},
                {"role": "user", "content": user_prompt},
            ]

            start = time.perf_counter()
            attempts = 0
            schema_failures = 0
            active_max_tokens = max_tokens
            total_prompt = 0
            total_completion = 0
            total_tokens = 0
            fallback_triggered = False

            while True:
                budget.check_available(kill_switch_active=self._settings.global_kill_switch)
                remaining = budget.remaining_seconds
                if remaining <= 0.0:
                    raise RunTimeoutError(
                        f"Run exceeded time limit of {budget.time_limit_seconds:.1f}s."
                    )
                call_timeout = min(self._call_timeout_seconds, remaining)

                for retry_idx in range(max_retries + 1):
                    budget.check_available(kill_switch_active=self._settings.global_kill_switch)
                    call_timeout = min(self._call_timeout_seconds, budget.remaining_seconds)
                    if call_timeout <= 0.0:
                        raise RunTimeoutError(
                            f"Run exceeded time limit of {budget.time_limit_seconds:.1f}s."
                        )
                    attempts += 1
                    try:
                        call_kwargs: dict[str, Any] = {
                            "model": active_model,
                            "messages": messages,
                            "api_key": active_api_key,
                            "seed": seed,
                            "temperature": 0.0,
                            "timeout": call_timeout,
                            "response_format": {"type": "json_object"},
                            "drop_params": True,
                            "max_retries": 0,
                        }
                        if active_max_tokens is not None:
                            call_kwargs["max_tokens"] = active_max_tokens
                        response = self._completion_fn(**call_kwargs)
                        break
                    except Exception as exc:
                        if _is_billing_exhausted_error(exc):
                            logger.warning(
                                "LLM provider billing exhausted; skipping retries",
                                extra={
                                    "provider": active_provider,
                                    "model": active_model,
                                    "error_type": type(exc).__name__,
                                },
                            )
                            # Allow fallback only to a DIFFERENT provider when billing is exhausted.
                            other_provider_exists = False
                            for next_m in candidate_models[idx + 1 :]:
                                try:
                                    np, _ = self._resolve_provider_key(next_m)
                                except MissingCredentialsError:
                                    continue
                                if np != active_provider:
                                    other_provider_exists = True
                                    break
                            if other_provider_exists:
                                fallback_triggered = True
                                break
                            raise BillingExhaustedError(
                                f"Provider '{active_provider}' has no remaining billing credits "
                                f"for '{active_model}'. Add credits or switch the model in "
                                "backend .env."
                            ) from exc
                        if _is_rate_limit_error(exc):
                            if retry_idx >= max_retries:
                                last_transient_error = RateLimitExhaustedError(
                                    f"Provider '{active_provider}' rate limit persisted after "
                                    f"{attempts} attempt(s). Please retry shortly."
                                )
                                if idx + 1 < len(candidate_models):
                                    fallback_triggered = True
                                    break
                                raise last_transient_error from exc
                            delay = min(
                                self._backoff_base_seconds * (2**retry_idx),
                                budget.remaining_seconds,
                            )
                            if self._sleep_fn is time.sleep:
                                budget.stop_event.wait(delay)
                            else:
                                self._sleep_fn(delay)
                            continue
                        if _is_transient_error(exc):
                            if retry_idx < max_retries:
                                delay = min(
                                    self._backoff_base_seconds * (2**retry_idx),
                                    budget.remaining_seconds,
                                )
                                if self._sleep_fn is time.sleep:
                                    budget.stop_event.wait(delay)
                                else:
                                    self._sleep_fn(delay)
                                continue
                            err_name = type(exc).__name__
                            last_transient_error = LLMGatewayError(
                                f"LLM call to '{active_model}' failed ({err_name} — provider "
                                "temporarily overloaded, please retry)."
                            )
                            if idx + 1 < len(candidate_models):
                                logger.warning(
                                    "Primary LLM transiently unavailable; trying fallback model",
                                    extra={
                                        "provider": active_provider,
                                        "model": active_model,
                                        "error_type": err_name,
                                    },
                                )
                                fallback_triggered = True
                                break
                            raise last_transient_error from exc
                        logger.warning(
                            "LLM call failed",
                            extra={
                                "provider": active_provider,
                                "model": active_model,
                                "error_type": type(exc).__name__,
                            },
                        )
                        raise LLMGatewayError(
                            f"LLM call to '{active_model}' failed ({type(exc).__name__})."
                        ) from exc

                if fallback_triggered:
                    break

                raw_text, p_tok, c_tok, tot_tok = _extract_response_fields(response)
                finish_reason = _extract_finish_reason(response)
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
                        if idx + 1 < len(candidate_models):
                            logger.warning(
                                "Primary LLM failed schema validation; trying fallback model",
                                extra={
                                    "provider": active_provider,
                                    "model": active_model,
                                    "finish_reason": finish_reason or "unknown",
                                },
                            )
                            last_transient_error = SchemaValidationError(
                                f"LLM output from '{active_model}' failed schema validation after "
                                f"{schema_failures} attempt(s)."
                            )
                            break
                        raise SchemaValidationError(
                            f"LLM output from '{active_model}' failed schema validation after "
                            f"{schema_failures} attempt(s)."
                        ) from exc
                    was_truncated = finish_reason == "length" or isinstance(
                        exc, json.JSONDecodeError
                    )
                    if was_truncated and active_max_tokens is not None:
                        active_max_tokens = min(max(active_max_tokens * 2, 1024), 4096)
                    reason_hint = (
                        "was truncated before closing the JSON object"
                        if was_truncated
                        else "did not match the required JSON schema"
                    )
                    messages.append({"role": "assistant", "content": raw_text[:4000]})
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                f"Your previous output {reason_hint}. "
                                "Return ONLY a concise, complete, valid JSON object matching "
                                "the schema (at most 12 key claims)."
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
                        model=active_model,
                    ),
                )
                return GatewayResult(
                    output=validated,
                    model=active_model,
                    tokens_used=total_tokens,
                    prompt_tokens=total_prompt,
                    completion_tokens=total_completion,
                    latency_ms=round(latency_ms, 2),
                    is_cached=False,
                    cache_key=cache_key,
                    attempts=attempts,
                )

        if last_transient_error is not None:
            raise last_transient_error
        raise MissingCredentialsError(f"No valid credentials available for '{model}'.")
