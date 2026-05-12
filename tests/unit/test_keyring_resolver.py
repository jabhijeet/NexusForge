"""Tests for keyring URI resolver."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from nexusforge.errors import ConfigMissingError, ConfigValidationError
from nexusforge.providers.keyring_resolver import resolve_api_key


class TestResolveApiKey:
    def test_literal_value_returned_as_is(self) -> None:
        assert resolve_api_key("sk-literal-key") == "sk-literal-key"

    def test_env_fallback_used_when_value_empty(self) -> None:
        assert resolve_api_key("", env_fallback="env-key") == "env-key"

    def test_empty_without_fallback_raises(self) -> None:
        with pytest.raises(ConfigMissingError):
            resolve_api_key("")

    def test_keyring_uri_resolved(self) -> None:
        mock_keyring = MagicMock()
        mock_keyring.get_password.return_value = "secret-from-keyring"

        with patch.dict("sys.modules", {"keyring": mock_keyring}):
            result = resolve_api_key("keyring:nexusforge:ANTHROPIC_API_KEY")

        assert result == "secret-from-keyring"
        mock_keyring.get_password.assert_called_once_with(
            "nexusforge", "ANTHROPIC_API_KEY"
        )

    def test_keyring_not_found_raises(self) -> None:
        mock_keyring = MagicMock()
        mock_keyring.get_password.return_value = None
        with (
            patch.dict("sys.modules", {"keyring": mock_keyring}),
            pytest.raises(ConfigMissingError),
        ):
            resolve_api_key("keyring:mysvc:mykey")

    def test_keyring_error_raises_config_validation(self) -> None:
        mock_keyring = MagicMock()
        mock_keyring.get_password.side_effect = RuntimeError(
            "keyring daemon not running"
        )
        with (
            patch.dict("sys.modules", {"keyring": mock_keyring}),
            pytest.raises(ConfigValidationError),
        ):
            resolve_api_key("keyring:svc:key")

    def test_malformed_keyring_uri_raises(self) -> None:
        mock_keyring = MagicMock()
        with (
            patch.dict("sys.modules", {"keyring": mock_keyring}),
            pytest.raises(ConfigValidationError),
        ):
            resolve_api_key("keyring:onlyonepart")

    def test_keyring_not_installed_raises(self) -> None:
        with (
            patch.dict("sys.modules", {"keyring": None}),
            pytest.raises(ConfigValidationError),
        ):
            resolve_api_key("keyring:svc:key")
