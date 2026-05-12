"""RetryingProvider: exponential backoff wrapper for transient provider errors."""

from __future__ import annotations

import asyncio
import logging
import secrets

from nexusforge.errors import (
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderTransientError,
)
from nexusforge.providers.base import CompletionResult, LLMProvider, Message

logger = logging.getLogger(__name__)

# Errors that are safe to retry
_RETRYABLE = (ProviderRateLimitError, ProviderTransientError)


class RetryingProvider(LLMProvider):
    """Wraps another LLMProvider with exponential backoff retry logic.

    Retries on ProviderRateLimitError and ProviderTransientError.
    Immediately re-raises ProviderAuthError (no retry — credentials are wrong).
    Other ProviderError subclasses also fail immediately.

    Args:
        inner: The underlying provider to wrap.
        max_attempts: Total attempts before giving up (including the first).
        backoff_base: Base seconds for exponential backoff (attempt^backoff_base).
        backoff_max: Cap on computed backoff delay.
    """

    def __init__(
        self,
        inner: LLMProvider,
        *,
        max_attempts: int = 3,
        backoff_base: float = 2.0,
        backoff_max: float = 60.0,
    ) -> None:
        self._inner = inner
        self._max_attempts = max_attempts
        self._backoff_base = backoff_base
        self._backoff_max = backoff_max

    def name(self) -> str:
        return self._inner.name()

    async def complete(
        self,
        messages: list[Message],
        *,
        max_tokens: int,
        temperature: float = 0.0,
        stop: list[str] | None = None,
    ) -> CompletionResult:
        """Call inner.complete() with exponential backoff on transient errors.

        Args:
            messages: Conversation history.
            max_tokens: Maximum response tokens.
            temperature: Sampling temperature.
            stop: Optional stop sequences.

        Returns:
            CompletionResult from the inner provider.

        Raises:
            ProviderAuthError: Credentials invalid — not retried.
            ProviderRateLimitError: Rate limit hit and max_attempts exhausted.
            ProviderTransientError: Transient error and max_attempts exhausted.
        """
        last_exc: Exception | None = None

        for attempt in range(self._max_attempts):
            try:
                return await self._inner.complete(
                    messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    stop=stop,
                )
            except ProviderAuthError:
                raise  # Credentials wrong — no point retrying
            except _RETRYABLE as exc:
                last_exc = exc
                if attempt < self._max_attempts - 1:
                    jitter = secrets.randbelow(1001) / 1000.0  # 0.0-1.0
                    delay = min(
                        self._backoff_base**attempt + jitter,
                        self._backoff_max,
                    )
                    logger.warning(
                        "Provider %s attempt %d/%d failed (%s); retrying in %.1fs",
                        self._inner.name(),
                        attempt + 1,
                        self._max_attempts,
                        type(exc).__name__,
                        delay,
                    )
                    await asyncio.sleep(delay)

        if last_exc is None:  # pragma: no cover — loop always sets last_exc
            raise ProviderTransientError("Retry loop exited without exception")
        raise last_exc
