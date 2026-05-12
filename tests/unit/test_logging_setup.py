"""Tests for logging setup and secret redaction."""

from __future__ import annotations

import logging

from nexusforge.logging_setup import _redact, configure


class TestRedact:
    def test_openai_key_redacted(self) -> None:
        result = _redact("OPENAI_API_KEY=sk-abc123xyz")
        assert "sk-abc123xyz" not in result
        assert "[REDACTED]" in result

    def test_anthropic_key_redacted(self) -> None:
        result = _redact("ANTHROPIC_API_KEY=ant-key-secret")
        assert "ant-key-secret" not in result
        assert "[REDACTED]" in result

    def test_bearer_token_redacted(self) -> None:
        result = _redact("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig")
        assert "eyJhbGciOiJIUzI1NiJ9" not in result
        assert "[REDACTED]" in result

    def test_sk_prefix_redacted(self) -> None:
        result = _redact("Using key sk-abcdefghijklmnopqrstuvwx")
        assert "sk-abcdefghijklmnopqrstuvwx" not in result

    def test_safe_string_unchanged(self) -> None:
        safe = "This is a perfectly safe log message about dogs"
        assert _redact(safe) == safe

    def test_empty_string(self) -> None:
        assert _redact("") == ""


class TestConfigure:
    def test_configure_does_not_crash(self) -> None:
        configure(level=logging.DEBUG)

    def test_configure_idempotent(self) -> None:
        configure()
        handler_count_before = len(logging.getLogger().handlers)
        configure()
        # Should not add duplicate handlers
        assert len(logging.getLogger().handlers) == handler_count_before
