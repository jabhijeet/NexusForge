"""Mock-based tests for provider complete() success paths — boosts coverage."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from nexusforge.providers.base import Message


def _make_openai_response(text: str = "hello") -> MagicMock:
    choice = MagicMock()
    choice.message.content = text
    choice.finish_reason = "stop"
    usage = MagicMock()
    usage.prompt_tokens = 5
    usage.completion_tokens = 3
    response = MagicMock()
    response.choices = [choice]
    response.usage = usage
    response.model = "gpt-4o"
    return response


def _make_anthropic_response(text: str = "hello") -> MagicMock:
    block = MagicMock()
    block.text = text
    response = MagicMock()
    response.content = [block]
    response.usage.input_tokens = 5
    response.usage.output_tokens = 3
    response.model = "claude-opus-4-7"
    response.stop_reason = "end_turn"
    return response


def _make_httpx_response(text: str = "hello") -> MagicMock:
    resp = MagicMock()
    resp.json.return_value = {
        "message": {"content": text},
        "prompt_eval_count": 5,
        "eval_count": 3,
        "done_reason": "stop",
    }
    resp.raise_for_status = MagicMock()
    return resp


class TestOpenAIProviderSuccess:
    async def test_complete_success(self) -> None:
        mock_openai = MagicMock()
        mock_openai.AsyncOpenAI.return_value = MagicMock()
        mock_openai.NOT_GIVEN = None
        mock_openai.AuthenticationError = type("AuthenticationError", (Exception,), {})
        mock_openai.RateLimitError = type("RateLimitError", (Exception,), {})
        mock_openai.APITimeoutError = type("APITimeoutError", (Exception,), {})
        mock_openai.APIError = type("APIError", (Exception,), {})

        with patch.dict("sys.modules", {"openai": mock_openai}):
            from nexusforge.providers.openai import OpenAIProvider

            provider = OpenAIProvider(api_key="sk-test", model_name="gpt-4o")
            provider._client.chat.completions.create = AsyncMock(
                return_value=_make_openai_response("world")
            )

            result = await provider.complete(
                [Message(role="user", content="hi")], max_tokens=10
            )

        assert result.text == "world"
        assert result.input_tokens == 5
        assert result.output_tokens == 3
        assert result.model == "gpt-4o"
        assert result.stop_reason == "stop"

    async def test_complete_with_stop_sequences(self) -> None:
        mock_openai = MagicMock()
        mock_openai.AsyncOpenAI.return_value = MagicMock()
        mock_openai.NOT_GIVEN = None
        for exc in (
            "AuthenticationError",
            "RateLimitError",
            "APITimeoutError",
            "APIError",
        ):
            setattr(mock_openai, exc, type(exc, (Exception,), {}))

        with patch.dict("sys.modules", {"openai": mock_openai}):
            from nexusforge.providers.openai import OpenAIProvider

            provider = OpenAIProvider(api_key="sk-test", model_name="gpt-4o")
            provider._client.chat.completions.create = AsyncMock(
                return_value=_make_openai_response()
            )

            result = await provider.complete(
                [Message(role="user", content="hi")],
                max_tokens=10,
                stop=["STOP"],
            )
        assert result.text == "hello"

    async def test_rate_limit_error_mapped(self) -> None:
        from nexusforge.errors import ProviderRateLimitError

        mock_openai = MagicMock()
        mock_openai.AsyncOpenAI.return_value = MagicMock()
        mock_openai.NOT_GIVEN = None
        rate_limit_cls = type("RateLimitError", (Exception,), {})
        mock_openai.AuthenticationError = type("AuthenticationError", (Exception,), {})
        mock_openai.RateLimitError = rate_limit_cls
        mock_openai.APITimeoutError = type("APITimeoutError", (Exception,), {})
        mock_openai.APIError = type("APIError", (Exception,), {})

        with patch.dict("sys.modules", {"openai": mock_openai}):
            from nexusforge.providers.openai import OpenAIProvider

            provider = OpenAIProvider(api_key="sk-test", model_name="gpt-4o")
            provider._client.chat.completions.create = AsyncMock(
                side_effect=rate_limit_cls("429")
            )
            with pytest.raises(ProviderRateLimitError):
                await provider.complete(
                    [Message(role="user", content="hi")], max_tokens=5
                )


class TestAnthropicProviderSuccess:
    async def test_complete_success(self) -> None:
        mock_anthropic = MagicMock()
        mock_anthropic.AsyncAnthropic.return_value = MagicMock()
        for exc in (
            "AuthenticationError",
            "RateLimitError",
            "APITimeoutError",
            "APIError",
        ):
            setattr(mock_anthropic, exc, type(exc, (Exception,), {}))

        with patch.dict("sys.modules", {"anthropic": mock_anthropic}):
            from nexusforge.providers.anthropic import AnthropicProvider

            provider = AnthropicProvider(api_key="key", model_name="claude-x")
            provider._client.messages.create = AsyncMock(
                return_value=_make_anthropic_response("world")
            )

            result = await provider.complete(
                [Message(role="user", content="hello")], max_tokens=10
            )

        assert result.text == "world"
        assert result.input_tokens == 5
        assert result.model == "claude-opus-4-7"

    async def test_complete_with_system_message(self) -> None:
        mock_anthropic = MagicMock()
        mock_anthropic.AsyncAnthropic.return_value = MagicMock()
        for exc in (
            "AuthenticationError",
            "RateLimitError",
            "APITimeoutError",
            "APIError",
        ):
            setattr(mock_anthropic, exc, type(exc, (Exception,), {}))

        with patch.dict("sys.modules", {"anthropic": mock_anthropic}):
            from nexusforge.providers.anthropic import AnthropicProvider

            provider = AnthropicProvider(api_key="key", model_name="claude-x")
            create_mock = AsyncMock(return_value=_make_anthropic_response())
            provider._client.messages.create = create_mock

            await provider.complete(
                [
                    Message(role="system", content="You are helpful."),
                    Message(role="user", content="hi"),
                ],
                max_tokens=10,
            )

        call_kwargs = create_mock.call_args.kwargs
        assert "system" in call_kwargs
        assert "You are helpful." in call_kwargs["system"]

    async def test_rate_limit_mapped(self) -> None:
        from nexusforge.errors import ProviderRateLimitError

        mock_anthropic = MagicMock()
        mock_anthropic.AsyncAnthropic.return_value = MagicMock()
        rate_cls = type("RateLimitError", (Exception,), {})
        mock_anthropic.AuthenticationError = type(
            "AuthenticationError", (Exception,), {}
        )
        mock_anthropic.RateLimitError = rate_cls
        mock_anthropic.APITimeoutError = type("APITimeoutError", (Exception,), {})
        mock_anthropic.APIError = type("APIError", (Exception,), {})

        with patch.dict("sys.modules", {"anthropic": mock_anthropic}):
            from nexusforge.providers.anthropic import AnthropicProvider

            provider = AnthropicProvider(api_key="key", model_name="claude-x")
            provider._client.messages.create = AsyncMock(side_effect=rate_cls("429"))

            with pytest.raises(ProviderRateLimitError):
                await provider.complete(
                    [Message(role="user", content="hi")], max_tokens=5
                )


class TestLocalProviderSuccess:
    async def test_complete_success(self) -> None:
        mock_httpx = MagicMock()
        client = MagicMock()
        mock_httpx.AsyncClient.return_value = client
        mock_httpx.TimeoutException = type("TimeoutException", (Exception,), {})
        mock_httpx.HTTPStatusError = type("HTTPStatusError", (Exception,), {})
        mock_httpx.RequestError = type("RequestError", (Exception,), {})
        client.post = AsyncMock(return_value=_make_httpx_response("pong"))

        with patch.dict("sys.modules", {"httpx": mock_httpx}):
            from nexusforge.providers.local import LocalProvider

            provider = LocalProvider(model_name="llama3")
            result = await provider.complete(
                [Message(role="user", content="ping")], max_tokens=10
            )

        assert result.text == "pong"
        assert result.model == "llama3"

    async def test_complete_with_stop_sequences(self) -> None:
        mock_httpx = MagicMock()
        client = MagicMock()
        mock_httpx.AsyncClient.return_value = client
        mock_httpx.TimeoutException = type("TimeoutException", (Exception,), {})
        mock_httpx.HTTPStatusError = type("HTTPStatusError", (Exception,), {})
        mock_httpx.RequestError = type("RequestError", (Exception,), {})
        client.post = AsyncMock(return_value=_make_httpx_response())

        with patch.dict("sys.modules", {"httpx": mock_httpx}):
            from nexusforge.providers.local import LocalProvider

            provider = LocalProvider(model_name="llama3")
            result = await provider.complete(
                [Message(role="user", content="hi")],
                max_tokens=10,
                stop=["END"],
            )
        assert result.text == "hello"

    async def test_http_status_error_mapped(self) -> None:
        from nexusforge.errors import ProviderTransientError

        mock_httpx = MagicMock()
        client = MagicMock()
        mock_httpx.AsyncClient.return_value = client
        mock_httpx.TimeoutException = type("TimeoutException", (Exception,), {})
        http_err_cls = type(
            "HTTPStatusError",
            (Exception,),
            {"response": MagicMock(status_code=503)},
        )
        mock_httpx.HTTPStatusError = http_err_cls
        mock_httpx.RequestError = type("RequestError", (Exception,), {})
        exc = http_err_cls("503")
        exc.response = MagicMock(status_code=503)
        client.post = AsyncMock(side_effect=exc)

        with patch.dict("sys.modules", {"httpx": mock_httpx}):
            from nexusforge.providers.local import LocalProvider

            provider = LocalProvider(model_name="llama3")
            with pytest.raises(ProviderTransientError):
                await provider.complete(
                    [Message(role="user", content="hi")], max_tokens=5
                )
