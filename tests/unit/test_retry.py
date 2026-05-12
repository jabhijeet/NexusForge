"""Tests for RetryingProvider: backoff, immediate-fail, exhaustion."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from nexusforge.errors import (
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderTransientError,
)
from nexusforge.providers.base import CompletionResult, LLMProvider
from nexusforge.providers.retry import RetryingProvider


def _result(text: str = "ok") -> CompletionResult:
    return CompletionResult(
        text=text, input_tokens=1, output_tokens=1, model="test", stop_reason="stop"
    )


class _CountingProvider(LLMProvider):
    """Provider that raises N times then succeeds."""

    def __init__(self, fail_times: int, exc: Exception) -> None:
        self.calls = 0
        self._fail_times = fail_times
        self._exc = exc

    def name(self) -> str:
        return "counting"

    async def complete(self, messages, *, max_tokens, temperature=0.0, stop=None):
        self.calls += 1
        if self.calls <= self._fail_times:
            raise self._exc
        return _result()


class TestRetryingProvider:
    async def test_succeeds_first_attempt(self) -> None:
        inner = _CountingProvider(fail_times=0, exc=ProviderRateLimitError("x"))
        retrying = RetryingProvider(inner, max_attempts=3)
        result = await retrying.complete([], max_tokens=10)
        assert result.text == "ok"
        assert inner.calls == 1

    async def test_retries_on_rate_limit(self) -> None:
        inner = _CountingProvider(fail_times=2, exc=ProviderRateLimitError("429"))
        retrying = RetryingProvider(inner, max_attempts=3)
        with patch("asyncio.sleep", new_callable=AsyncMock):
            result = await retrying.complete([], max_tokens=10)
        assert result.text == "ok"
        assert inner.calls == 3

    async def test_retries_on_transient_error(self) -> None:
        inner = _CountingProvider(fail_times=1, exc=ProviderTransientError("503"))
        retrying = RetryingProvider(inner, max_attempts=3)
        with patch("asyncio.sleep", new_callable=AsyncMock):
            await retrying.complete([], max_tokens=10)
        assert inner.calls == 2

    async def test_auth_error_no_retry(self) -> None:
        inner = _CountingProvider(fail_times=5, exc=ProviderAuthError("401"))
        retrying = RetryingProvider(inner, max_attempts=3)
        with pytest.raises(ProviderAuthError):
            await retrying.complete([], max_tokens=10)
        assert inner.calls == 1  # failed immediately, no retry

    async def test_exhausts_attempts_raises_last_error(self) -> None:
        inner = _CountingProvider(fail_times=10, exc=ProviderRateLimitError("429"))
        retrying = RetryingProvider(inner, max_attempts=3)
        with (
            patch("asyncio.sleep", new_callable=AsyncMock),
            pytest.raises(ProviderRateLimitError),
        ):
            await retrying.complete([], max_tokens=10)
        assert inner.calls == 3

    async def test_name_delegates_to_inner(self) -> None:
        inner = _CountingProvider(fail_times=0, exc=ProviderTransientError("x"))
        retrying = RetryingProvider(inner, max_attempts=1)
        assert retrying.name() == "counting"

    async def test_backoff_sleep_called_between_retries(self) -> None:
        inner = _CountingProvider(fail_times=2, exc=ProviderTransientError("x"))
        retrying = RetryingProvider(
            inner, max_attempts=3, backoff_base=2.0, backoff_max=60.0
        )
        sleep_calls: list[float] = []

        async def capture_sleep(delay: float) -> None:
            sleep_calls.append(delay)

        with patch("asyncio.sleep", side_effect=capture_sleep):
            await retrying.complete([], max_tokens=10)

        assert len(sleep_calls) == 2  # sleep between attempts 1→2 and 2→3

    async def test_max_attempts_one_no_retry(self) -> None:
        inner = _CountingProvider(fail_times=1, exc=ProviderTransientError("x"))
        retrying = RetryingProvider(inner, max_attempts=1)
        with pytest.raises(ProviderTransientError):
            await retrying.complete([], max_tokens=10)
        assert inner.calls == 1

    async def test_backoff_capped_at_max(self) -> None:
        inner = _CountingProvider(fail_times=10, exc=ProviderRateLimitError("x"))
        retrying = RetryingProvider(
            inner, max_attempts=4, backoff_base=1000.0, backoff_max=5.0
        )
        sleep_calls: list[float] = []

        async def capture_sleep(delay: float) -> None:
            sleep_calls.append(delay)

        with (
            patch("asyncio.sleep", side_effect=capture_sleep),
            pytest.raises(ProviderRateLimitError),
        ):
            await retrying.complete([], max_tokens=10)

        assert all(d <= 6.0 for d in sleep_calls)  # max + 1 for jitter tolerance
