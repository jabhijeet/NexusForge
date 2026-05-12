"""Tests for the NexusForge error hierarchy."""

from __future__ import annotations

import pytest

from nexusforge.errors import (
    AgentError,
    AgentMessageError,
    AtomicWriteError,
    ConfigError,
    ConfigMissingError,
    ConfigValidationError,
    EntityNotFoundError,
    IllegalTransitionError,
    LockTimeoutError,
    NexusForgeError,
    PersistenceError,
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderTransientError,
    StateCorruptionError,
    StateError,
)


def _raises(exc_class: type[Exception], msg: str = "boom") -> None:
    with pytest.raises(exc_class):
        raise exc_class(msg)


def test_base_error() -> None:
    _raises(NexusForgeError)


def test_config_hierarchy() -> None:
    for cls in (ConfigError, ConfigValidationError, ConfigMissingError):
        exc = cls("x")
        assert isinstance(exc, NexusForgeError)
        assert isinstance(exc, ConfigError)


def test_config_validation_error() -> None:
    _raises(ConfigValidationError)


def test_config_missing_error() -> None:
    _raises(ConfigMissingError)


def test_state_hierarchy() -> None:
    for cls in (
        StateError,
        StateCorruptionError,
        IllegalTransitionError,
        EntityNotFoundError,
    ):
        exc = cls("x")
        assert isinstance(exc, NexusForgeError)
        assert isinstance(exc, StateError)


def test_state_corruption_error() -> None:
    _raises(StateCorruptionError)


def test_illegal_transition_error() -> None:
    _raises(IllegalTransitionError)


def test_entity_not_found_error() -> None:
    _raises(EntityNotFoundError)


def test_persistence_hierarchy() -> None:
    for cls in (PersistenceError, AtomicWriteError, LockTimeoutError):
        exc = cls("x")
        assert isinstance(exc, NexusForgeError)
        assert isinstance(exc, PersistenceError)


def test_atomic_write_error() -> None:
    _raises(AtomicWriteError)


def test_lock_timeout_error() -> None:
    _raises(LockTimeoutError)


def test_provider_hierarchy() -> None:
    for cls in (
        ProviderError,
        ProviderAuthError,
        ProviderRateLimitError,
        ProviderTimeoutError,
        ProviderTransientError,
    ):
        exc = cls("x")
        assert isinstance(exc, NexusForgeError)
        assert isinstance(exc, ProviderError)


def test_provider_auth_error() -> None:
    _raises(ProviderAuthError)


def test_provider_rate_limit_error() -> None:
    _raises(ProviderRateLimitError)


def test_provider_timeout_error() -> None:
    _raises(ProviderTimeoutError)


def test_provider_transient_error() -> None:
    _raises(ProviderTransientError)


def test_agent_hierarchy() -> None:
    for cls in (AgentError, AgentMessageError):
        exc = cls("x")
        assert isinstance(exc, NexusForgeError)
        assert isinstance(exc, AgentError)


def test_agent_message_error() -> None:
    _raises(AgentMessageError)
