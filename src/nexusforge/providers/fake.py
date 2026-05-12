"""FakeProvider: deterministic canned responses for testing."""

from __future__ import annotations

from nexusforge.providers.base import CompletionResult, LLMProvider, Message

_DEFAULT_RESPONSE = "Task acknowledged. Proceeding as planned."


class FakeProvider(LLMProvider):
    """Test provider returning deterministic canned responses.

    Matches the last user message content against registered prefixes.
    Falls back to a default response when no prefix matches.

    The `last_prompt` attribute records the last user message content for
    assertion in tests.

    Args:
        responses: Mapping of prompt-prefix → response text.
    """

    def __init__(self, responses: dict[str, str] | None = None) -> None:
        self._responses: dict[str, str] = responses or {}
        self.last_prompt: str | None = None

    async def complete(
        self,
        messages: list[Message],
        *,
        max_tokens: int,
        temperature: float = 0.0,
        stop: list[str] | None = None,
    ) -> CompletionResult:
        content = messages[-1].content if messages else ""
        self.last_prompt = content
        response_text = _DEFAULT_RESPONSE
        for prefix, text in self._responses.items():
            if content.startswith(prefix):
                response_text = text
                break
        return CompletionResult(
            text=response_text,
            input_tokens=max(1, len(content) // 4),
            output_tokens=max(1, len(response_text) // 4),
            model="fake-model-1.0",
            stop_reason="stop",
        )

    def name(self) -> str:
        return "fake"
