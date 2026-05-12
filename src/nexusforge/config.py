"""Configuration loading and validation for NexusForge."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator

from nexusforge.errors import ConfigMissingError, ConfigValidationError

logger = logging.getLogger(__name__)

_DEFAULT_CONFIG_PATH = Path(".nexus") / "config.yaml"

ModelProvider = Literal["openai", "anthropic", "local", "fake"]

_ALLOWED_PROVIDERS = {"openai", "anthropic", "local", "fake"}


class NexusConfig(BaseModel):
    """Validated representation of .nexus/config.yaml."""

    phase: int = Field(ge=1, le=6)
    model_provider: ModelProvider = "anthropic"
    model_name: str = "claude-opus-4-7"
    max_context_tokens: int = Field(default=200_000, ge=1)
    request_timeout_seconds: int = Field(default=120, ge=1)

    # Phase 5: retry policy
    retry_max_attempts: int = Field(default=3, ge=1)
    retry_backoff_base: float = Field(default=2.0, gt=0)
    retry_backoff_max: float = Field(default=60.0, gt=0)

    # Phase 5: local provider base URL (Ollama-compatible)
    local_base_url: str = "http://localhost:11434"

    # Phase 6+: code execution settings
    # Shell command to run the project's test suite.
    # Empty string = LLM-simulated QA (for projects without a real test runner).
    # Examples: "uv run pytest -q", "npm test", "cargo test"
    test_command: str = ""

    # Maximum number of existing source files to include in agent prompts.
    # Higher values give agents more context but cost more tokens.
    max_context_files: int = Field(default=8, ge=1, le=50)

    @field_validator("model_provider", mode="before")
    @classmethod
    def _validate_provider(cls, v: object) -> object:
        if isinstance(v, str) and v not in _ALLOWED_PROVIDERS:
            raise ValueError(
                f"model_provider must be one of {_ALLOWED_PROVIDERS}, got {v!r}"
            )
        return v

    @field_validator("local_base_url")
    @classmethod
    def _validate_local_url(cls, v: str) -> str:
        """Reject non-localhost http:// URLs per §12 security rules."""
        if v.startswith("http://") and not (
            v.startswith("http://localhost") or v.startswith("http://127.")
        ):
            raise ValueError(
                f"Non-TLS URL rejected: {v!r}. "
                "Use https:// for external endpoints or http://localhost for local."
            )
        return v


def load_config(path: Path | None = None) -> NexusConfig:
    """Load and validate .nexus/config.yaml.

    Args:
        path: Override path to config.yaml. Defaults to .nexus/config.yaml.

    Returns:
        Validated NexusConfig instance.

    Raises:
        ConfigMissingError: Config file does not exist.
        ConfigValidationError: File cannot be parsed or fails validation.
    """
    config_path = path or _DEFAULT_CONFIG_PATH

    if not config_path.exists():
        raise ConfigMissingError(
            f"Config file not found: {config_path}. Run 'nexus init' first."
        )

    try:
        raw = config_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigValidationError(
            f"Cannot read config file {config_path}: {exc}"
        ) from exc

    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise ConfigValidationError(f"Malformed YAML in {config_path}: {exc}") from exc

    if not isinstance(data, dict):
        raise ConfigValidationError(
            f"Config file must be a YAML mapping, got {type(data).__name__}"
        )

    try:
        config = NexusConfig.model_validate(data)
    except Exception as exc:
        raise ConfigValidationError(f"Config validation failed: {exc}") from exc

    logger.debug("Loaded config from %s: phase=%d", config_path, config.phase)
    return config
