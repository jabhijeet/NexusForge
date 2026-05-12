"""LocalProvider: Ollama-compatible LLM provider via HTTP."""

from __future__ import annotations

import logging

from nexusforge.errors import (
    ProviderError,
    ProviderTimeoutError,
    ProviderTransientError,
)
from nexusforge.providers.base import CompletionResult, LLMProvider, Message

logger = logging.getLogger(__name__)

_CHAT_PATH = "/api/chat"


class LocalProvider(LLMProvider):
    """Provider for locally-running Ollama-compatible servers.

    Uses the Ollama ``/api/chat`` endpoint with ``stream: false``.
    Requires the ``httpx`` package: ``uv add 'nexusforge[local]'``.

    Args:
        model_name: Ollama model name, e.g. ``llama3.2``.
        base_url: Base URL of the local server (default: http://localhost:11434).
        timeout: Request timeout in seconds.
    """

    def __init__(
        self,
        model_name: str,
        base_url: str = "http://localhost:11434",
        timeout: float = 120.0,
    ) -> None:
        try:
            import httpx

            self._client = httpx.AsyncClient(base_url=base_url, timeout=timeout)
        except ImportError as exc:
            raise ProviderError(
                "httpx package not installed. Install: uv add 'nexusforge[local]'"
            ) from exc
        self._model = model_name

    def name(self) -> str:
        return "local"

    async def complete(
        self,
        messages: list[Message],
        *,
        max_tokens: int,
        temperature: float = 0.0,
        stop: list[str] | None = None,
    ) -> CompletionResult:
        """POST to Ollama /api/chat with stream=false.

        Raises:
            ProviderTimeoutError: Request timed out.
            ProviderTransientError: Connection error or non-200 response.
        """
        try:
            import httpx

            payload: dict[str, object] = {
                "model": self._model,
                "messages": [{"role": m.role, "content": m.content} for m in messages],
                "stream": False,
                "options": {
                    "num_predict": max_tokens,
                    "temperature": temperature,
                },
            }
            if stop:
                payload["options"] = {**payload["options"], "stop": stop}  # type: ignore[dict-item]

            response = await self._client.post(_CHAT_PATH, json=payload)
            response.raise_for_status()
            data = response.json()

        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(f"Local provider timed out: {exc}") from exc
        except httpx.HTTPStatusError as exc:
            raise ProviderTransientError(
                f"Local provider returned {exc.response.status_code}: {exc}"
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderTransientError(
                f"Local provider connection error: {exc}"
            ) from exc

        message = data.get("message", {})
        text = message.get("content", "")
        prompt_tokens: int = data.get("prompt_eval_count", 0)
        completion_tokens: int = data.get("eval_count", 0)

        return CompletionResult(
            text=text,
            input_tokens=prompt_tokens,
            output_tokens=completion_tokens,
            model=self._model,
            stop_reason=data.get("done_reason", "stop"),
        )

    async def aclose(self) -> None:
        """Close the underlying HTTP client."""
        await self._client.aclose()
