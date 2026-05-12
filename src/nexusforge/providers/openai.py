"""OpenAIProvider: LLM provider backed by the OpenAI chat completions API."""

from __future__ import annotations

import logging

from nexusforge.errors import (
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderTransientError,
)
from nexusforge.providers.base import CompletionResult, LLMProvider, Message

logger = logging.getLogger(__name__)


class OpenAIProvider(LLMProvider):
    """Provider backed by the OpenAI chat completions API.

    Requires the ``openai`` package: ``uv add 'nexusforge[openai]'``.

    Args:
        api_key: OpenAI API key (starts with ``sk-``).
        model_name: Model identifier, e.g. ``gpt-4o``.
        timeout: Request timeout in seconds.
    """

    def __init__(
        self,
        api_key: str,
        model_name: str,
        timeout: float = 120.0,
    ) -> None:
        try:
            import openai

            self._client = openai.AsyncOpenAI(api_key=api_key, timeout=timeout)
        except ImportError as exc:
            raise ProviderError(
                "openai not installed. Run: uv add 'nexusforge[openai]'"
            ) from exc
        self._model = model_name

    def name(self) -> str:
        return "openai"

    async def complete(
        self,
        messages: list[Message],
        *,
        max_tokens: int,
        temperature: float = 0.0,
        stop: list[str] | None = None,
    ) -> CompletionResult:
        """Call OpenAI chat completions.

        Raises:
            ProviderAuthError: 401 / invalid API key.
            ProviderRateLimitError: 429 rate limit.
            ProviderTimeoutError: Request timed out.
            ProviderTransientError: 5xx or other network error.
        """
        try:
            import openai

            response = await self._client.chat.completions.create(
                model=self._model,
                messages=[{"role": m.role, "content": m.content} for m in messages],
                max_tokens=max_tokens,
                temperature=temperature,
                stop=stop or openai.NOT_GIVEN,
            )
        except openai.AuthenticationError as exc:
            raise ProviderAuthError(str(exc)) from exc
        except openai.RateLimitError as exc:
            raise ProviderRateLimitError(str(exc)) from exc
        except openai.APITimeoutError as exc:
            raise ProviderTimeoutError(str(exc)) from exc
        except openai.APIError as exc:
            raise ProviderTransientError(str(exc)) from exc

        choice = response.choices[0]
        return CompletionResult(
            text=choice.message.content or "",
            input_tokens=response.usage.prompt_tokens if response.usage else 0,
            output_tokens=response.usage.completion_tokens if response.usage else 0,
            model=response.model,
            stop_reason=choice.finish_reason or "stop",
        )
