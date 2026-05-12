"""LLMProvider ABC and shared data types."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Message:
    """A single message in an LLM conversation."""

    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class CompletionResult:
    """Result of a single LLM completion call."""

    text: str
    input_tokens: int
    output_tokens: int
    model: str
    stop_reason: str


class LLMProvider(ABC):
    """Abstract base for all LLM provider implementations."""

    @abstractmethod
    async def complete(
        self,
        messages: list[Message],
        *,
        max_tokens: int,
        temperature: float = 0.0,
        stop: list[str] | None = None,
    ) -> CompletionResult:
        """Send messages to the LLM and return the completion.

        Args:
            messages: Conversation history.
            max_tokens: Maximum tokens in the response.
            temperature: Sampling temperature (0 = deterministic).
            stop: Optional stop sequences.

        Returns:
            CompletionResult with generated text and token counts.

        Raises:
            ProviderAuthError: Invalid or missing credentials.
            ProviderRateLimitError: Rate limit exceeded.
            ProviderTimeoutError: Request timed out.
            ProviderTransientError: Transient error (safe to retry).
        """

    @abstractmethod
    def name(self) -> str:
        """Return the provider's identifier string."""
