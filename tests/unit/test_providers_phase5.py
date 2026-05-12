"""Tests for Phase 5 provider implementations (no real API calls)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from nexusforge.errors import (
    ProviderAuthError,
    ProviderError,
    ProviderTimeoutError,
)
from nexusforge.providers.base import Message


class TestOpenAIProviderMissingPackage:
    def test_import_error_raises_provider_error(self) -> None:
        with patch.dict("sys.modules", {"openai": None}):
            from nexusforge.providers.openai import OpenAIProvider

            with pytest.raises(ProviderError, match="openai"):
                OpenAIProvider(api_key="sk-test", model_name="gpt-4o")


class TestAnthropicProviderMissingPackage:
    def test_import_error_raises_provider_error(self) -> None:
        with patch.dict("sys.modules", {"anthropic": None}):
            from nexusforge.providers.anthropic import AnthropicProvider

            with pytest.raises(ProviderError, match="anthropic"):
                AnthropicProvider(api_key="sk-ant-test", model_name="claude-x")


class TestLocalProviderMissingPackage:
    def test_import_error_raises_provider_error(self) -> None:
        with patch.dict("sys.modules", {"httpx": None}):
            from nexusforge.providers.local import LocalProvider

            with pytest.raises(ProviderError, match="httpx"):
                LocalProvider(model_name="llama3")


class TestOpenAIProviderErrors:
    def _make_provider(self) -> nexusforge.providers.openai.OpenAIProvider:  # noqa: F821
        from nexusforge.providers.openai import OpenAIProvider

        mock_openai = MagicMock()
        mock_openai.AsyncOpenAI.return_value = MagicMock()
        mock_openai.NOT_GIVEN = None
        mock_openai.AuthenticationError = type("AuthenticationError", (Exception,), {})
        mock_openai.RateLimitError = type("RateLimitError", (Exception,), {})
        mock_openai.APITimeoutError = type("APITimeoutError", (Exception,), {})
        mock_openai.APIError = type("APIError", (Exception,), {})

        with patch.dict("sys.modules", {"openai": mock_openai}):
            provider = OpenAIProvider(api_key="sk-test", model_name="gpt-4o")
            provider._openai = mock_openai  # type: ignore[attr-defined]
            return provider

    async def test_auth_error_mapped(self) -> None:
        provider = self._make_provider()
        mock_openai = MagicMock()
        mock_openai.NOT_GIVEN = None

        auth_error_cls = type("AuthenticationError", (Exception,), {})
        mock_openai.AuthenticationError = auth_error_cls
        mock_openai.RateLimitError = type("RateLimitError", (Exception,), {})
        mock_openai.APITimeoutError = type("APITimeoutError", (Exception,), {})
        mock_openai.APIError = auth_error_cls

        provider._client.chat = MagicMock()
        provider._client.chat.completions = MagicMock()
        provider._client.chat.completions.create = AsyncMock(
            side_effect=auth_error_cls("401")
        )

        with (
            patch.dict("sys.modules", {"openai": mock_openai}),
            pytest.raises(ProviderAuthError),
        ):
            await provider.complete([Message(role="user", content="hi")], max_tokens=5)

    def test_name_returns_openai(self) -> None:
        provider = self._make_provider()
        assert provider.name() == "openai"


class TestAnthropicProviderErrors:
    def test_name_returns_anthropic(self) -> None:
        mock_anthropic = MagicMock()
        mock_anthropic.AsyncAnthropic.return_value = MagicMock()

        with patch.dict("sys.modules", {"anthropic": mock_anthropic}):
            from nexusforge.providers.anthropic import AnthropicProvider

            provider = AnthropicProvider(api_key="key", model_name="claude-x")
            assert provider.name() == "anthropic"


class TestLocalProviderErrors:
    def test_name_returns_local(self) -> None:
        mock_httpx = MagicMock()
        mock_httpx.AsyncClient.return_value = MagicMock()

        with patch.dict("sys.modules", {"httpx": mock_httpx}):
            from nexusforge.providers.local import LocalProvider

            provider = LocalProvider(model_name="llama3")
            assert provider.name() == "local"

    async def test_timeout_mapped(self) -> None:
        mock_httpx = MagicMock()
        client = MagicMock()
        timeout_exc_cls = type("TimeoutException", (Exception,), {})
        http_status_err_cls = type("HTTPStatusError", (Exception,), {})
        request_err_cls = type("RequestError", (Exception,), {})
        mock_httpx.AsyncClient.return_value = client
        mock_httpx.TimeoutException = timeout_exc_cls
        mock_httpx.HTTPStatusError = http_status_err_cls
        mock_httpx.RequestError = request_err_cls
        client.post = AsyncMock(side_effect=timeout_exc_cls("timeout"))

        with patch.dict("sys.modules", {"httpx": mock_httpx}):
            from nexusforge.providers.local import LocalProvider

            provider = LocalProvider(model_name="llama3")
            with pytest.raises(ProviderTimeoutError):
                await provider.complete(
                    [Message(role="user", content="hi")], max_tokens=5
                )


class TestConfigWithNewFields:
    def test_retry_defaults_in_config(self, tmp_path: Path) -> None:
        from nexusforge.config import load_config

        cfg_path = tmp_path / "config.yaml"
        cfg_path.write_text("phase: 1\n", encoding="utf-8")
        cfg = load_config(cfg_path)
        assert cfg.retry_max_attempts == 3
        assert cfg.retry_backoff_base == 2.0
        assert cfg.retry_backoff_max == 60.0

    def test_custom_retry_config(self, tmp_path: Path) -> None:
        from nexusforge.config import load_config

        cfg_path = tmp_path / "config.yaml"
        cfg_path.write_text(
            "phase: 1\nretry_max_attempts: 5\nretry_backoff_base: 3.0\n",
            encoding="utf-8",
        )
        cfg = load_config(cfg_path)
        assert cfg.retry_max_attempts == 5
        assert cfg.retry_backoff_base == 3.0

    def test_local_base_url_default(self, tmp_path: Path) -> None:
        from nexusforge.config import load_config

        cfg_path = tmp_path / "config.yaml"
        cfg_path.write_text("phase: 1\n", encoding="utf-8")
        cfg = load_config(cfg_path)
        assert cfg.local_base_url == "http://localhost:11434"

    def test_non_localhost_http_rejected(self, tmp_path: Path) -> None:
        from nexusforge.config import load_config
        from nexusforge.errors import ConfigValidationError

        cfg_path = tmp_path / "config.yaml"
        cfg_path.write_text(
            "phase: 1\nlocal_base_url: http://external.example.com/ollama\n",
            encoding="utf-8",
        )
        with pytest.raises(ConfigValidationError):
            load_config(cfg_path)

    def test_https_external_url_allowed(self, tmp_path: Path) -> None:
        from nexusforge.config import load_config

        cfg_path = tmp_path / "config.yaml"
        cfg_path.write_text(
            "phase: 1\nmodel_provider: local\nlocal_base_url: https://my-server.com\n",
            encoding="utf-8",
        )
        cfg = load_config(cfg_path)
        assert cfg.local_base_url == "https://my-server.com"
