"""Live provider integration tests — skipped unless NEXUS_LIVE_TESTS=1.

Run with:
    NEXUS_LIVE_TESTS=1 uv run pytest tests/integration/test_providers_live.py -v
"""

from __future__ import annotations

import os

import pytest

from nexusforge.providers.base import Message

pytestmark = pytest.mark.skipif(
    os.environ.get("NEXUS_LIVE_TESTS") != "1",
    reason="Set NEXUS_LIVE_TESTS=1 to run live provider tests",
)


@pytest.mark.skipif(
    not os.environ.get("ANTHROPIC_API_KEY"), reason="ANTHROPIC_API_KEY not set"
)
async def test_anthropic_live() -> None:
    """Minimal Anthropic completion roundtrip."""
    from nexusforge.providers.anthropic import AnthropicProvider

    key = os.environ["ANTHROPIC_API_KEY"]
    provider = AnthropicProvider(api_key=key, model_name="claude-haiku-4-5-20251001")
    result = await provider.complete(
        [Message(role="user", content="Reply with exactly the word: pong")],
        max_tokens=10,
    )
    assert result.text.strip().lower() == "pong"
    assert result.input_tokens > 0
    assert result.output_tokens > 0


@pytest.mark.skipif(
    not os.environ.get("OPENAI_API_KEY"), reason="OPENAI_API_KEY not set"
)
async def test_openai_live() -> None:
    """Minimal OpenAI chat completion roundtrip."""
    from nexusforge.providers.openai import OpenAIProvider

    key = os.environ["OPENAI_API_KEY"]
    provider = OpenAIProvider(api_key=key, model_name="gpt-4o-mini")
    result = await provider.complete(
        [Message(role="user", content="Reply with exactly the word: pong")],
        max_tokens=10,
    )
    assert "pong" in result.text.lower()
    assert result.input_tokens > 0


async def test_local_provider_live() -> None:
    """Ollama local provider roundtrip — requires running Ollama server."""
    from nexusforge.providers.local import LocalProvider

    base_url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
    model = os.environ.get("OLLAMA_MODEL", "llama3.2")
    provider = LocalProvider(model_name=model, base_url=base_url)
    result = await provider.complete(
        [Message(role="user", content="Reply with exactly the word: pong")],
        max_tokens=20,
    )
    assert result.text
    assert result.model == model
