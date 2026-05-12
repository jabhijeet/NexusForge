"""Typed exception hierarchy for NexusForge."""

from __future__ import annotations


class NexusForgeError(Exception):
    """Base for all NexusForge errors."""


# Config errors
class ConfigError(NexusForgeError):
    """Base for configuration errors."""


class ConfigValidationError(ConfigError):
    """Config value is present but invalid (e.g. http:// URL, bad enum)."""


class ConfigMissingError(ConfigError):
    """Required config key is absent."""


# State errors
class StateError(NexusForgeError):
    """Base for runtime state errors."""


class StateCorruptionError(StateError):
    """Malformed YAML or pydantic schema validation failure on a state file."""


class IllegalTransitionError(StateError):
    """Attempted lifecycle transition is not permitted from the current state."""


class EntityNotFoundError(StateError):
    """Referenced entity (task, feature, delivery) does not exist."""


# Persistence errors
class PersistenceError(NexusForgeError):
    """Base for file I/O errors."""


class AtomicWriteError(PersistenceError):
    """Atomic write failed at the OS level."""


class LockTimeoutError(PersistenceError):
    """Advisory lock could not be acquired within the timeout."""


# Provider errors
class ProviderError(NexusForgeError):
    """Base for LLM provider errors."""


class ProviderAuthError(ProviderError):
    """Authentication failed; credentials are missing or invalid."""


class ProviderRateLimitError(ProviderError):
    """Provider returned a rate-limit response."""


class ProviderTimeoutError(ProviderError):
    """Request to the provider timed out."""


class ProviderTransientError(ProviderError):
    """Transient provider error (network glitch, 5xx); safe to retry."""


# Agent errors
class AgentError(NexusForgeError):
    """Base for agent errors."""


class AgentMessageError(AgentError):
    """Malformed or unknown agent message kind."""
