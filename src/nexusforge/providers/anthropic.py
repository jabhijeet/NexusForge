"""AnthropicProvider: LLM provider backed by the Anthropic Messages API."""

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


class AnthropicProvider(LLMProvider):
    """Provider backed by the Anthropic Messages API.

    Requires the ``anthropic`` package: ``uv add 'nexusforge[anthropic]'``.

    Args:
        api_key: Anthropic API key (starts with ``sk-ant-``).
        model_name: Model identifier, e.g. ``claude-opus-4-7``.
        timeout: Request timeout in seconds.
    """

    def __init__(
        self,
        api_key: str,
        model_name: str,
        timeout: float = 120.0,
    ) -> None:
        try:
            import anthropic

            self._client = anthropic.AsyncAnthropic(api_key=api_key, timeout=timeout)
        except ImportError as exc:
            raise ProviderError(
                "anthropic not installed. Run: uv add 'nexusforge[anthropic]'"
            ) from exc
        self._model = model_name

    def name(self) -> str:
        return "anthropic"

    async def complete(
        self,
        messages: list[Message],
        *,
        max_tokens: int,
        temperature: float = 0.0,
        stop: list[str] | None = None,
    ) -> CompletionResult:
        """Call Anthropic messages API.

        System messages are extracted and passed in the ``system`` parameter.
        Raises:
            ProviderAuthError: Invalid or missing API key.
            ProviderRateLimitError: Rate limit exceeded.
            ProviderTimeoutError: Request timed out.
            ProviderTransientError: Network or 5xx error.
        """
        try:
            import anthropic

            system_parts = [m.content for m in messages if m.role == "system"]
            user_messages = [
                {"role": m.role, "content": m.content}
                for m in messages
                if m.role != "system"
            ]
            kwargs: dict[str, object] = {
                "model": self._model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "messages": user_messages,
            }
            if system_parts:
                kwargs["system"] = "\n\n".join(system_parts)
            if stop:
                kwargs["stop_sequences"] = stop

            response = await self._client.messages.create(**kwargs)
        except anthropic.AuthenticationError as exc:
            raise ProviderAuthError(str(exc)) from exc
        except anthropic.RateLimitError as exc:
            raise ProviderRateLimitError(str(exc)) from exc
        except anthropic.APITimeoutError as exc:
            raise ProviderTimeoutError(str(exc)) from exc
        except anthropic.APIError as exc:
            raise ProviderTransientError(str(exc)) from exc

        text = ""
        for block in response.content:
            if hasattr(block, "text"):
                text += block.text

        return CompletionResult(
            text=text,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            model=response.model,
            stop_reason=response.stop_reason or "stop",
        )
