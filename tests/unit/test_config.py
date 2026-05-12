"""Tests for config loading and validation."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from nexusforge.config import NexusConfig, load_config
from nexusforge.errors import ConfigMissingError, ConfigValidationError


def _write_config(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.dump(data, sort_keys=False, default_flow_style=False),
        encoding="utf-8",
    )


class TestLoadConfig:
    def test_valid_config(self, tmp_path: Path) -> None:
        cfg_path = tmp_path / "config.yaml"
        _write_config(
            cfg_path,
            {
                "phase": 1,
                "model_provider": "anthropic",
                "model_name": "claude-opus-4-7",
                "max_context_tokens": 200_000,
                "request_timeout_seconds": 120,
            },
        )
        cfg = load_config(cfg_path)
        assert cfg.phase == 1
        assert cfg.model_provider == "anthropic"

    def test_missing_file_raises(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigMissingError):
            load_config(tmp_path / "nonexistent.yaml")

    def test_malformed_yaml_raises(self, tmp_path: Path) -> None:
        cfg_path = tmp_path / "config.yaml"
        cfg_path.write_text("{bad: yaml: [", encoding="utf-8")
        with pytest.raises(ConfigValidationError):
            load_config(cfg_path)

    def test_missing_phase_raises(self, tmp_path: Path) -> None:
        cfg_path = tmp_path / "config.yaml"
        _write_config(cfg_path, {"model_provider": "openai"})
        with pytest.raises(ConfigValidationError):
            load_config(cfg_path)

    def test_invalid_provider_raises(self, tmp_path: Path) -> None:
        cfg_path = tmp_path / "config.yaml"
        _write_config(cfg_path, {"phase": 1, "model_provider": "bedrock"})
        with pytest.raises(ConfigValidationError):
            load_config(cfg_path)

    def test_phase_out_of_range_raises(self, tmp_path: Path) -> None:
        cfg_path = tmp_path / "config.yaml"
        _write_config(cfg_path, {"phase": 7})
        with pytest.raises(ConfigValidationError):
            load_config(cfg_path)

    def test_non_dict_yaml_raises(self, tmp_path: Path) -> None:
        cfg_path = tmp_path / "config.yaml"
        cfg_path.write_text("- item1\n- item2\n", encoding="utf-8")
        with pytest.raises(ConfigValidationError):
            load_config(cfg_path)

    def test_defaults_applied(self, tmp_path: Path) -> None:
        cfg_path = tmp_path / "config.yaml"
        _write_config(cfg_path, {"phase": 2})
        cfg = load_config(cfg_path)
        assert cfg.model_provider == "anthropic"
        assert cfg.max_context_tokens == 200_000


class TestNexusConfig:
    def test_valid_all_providers(self) -> None:
        for provider in ("openai", "anthropic", "local"):
            cfg = NexusConfig(phase=1, model_provider=provider)  # type: ignore[arg-type]
            assert cfg.model_provider == provider

    def test_phase_bounds(self) -> None:
        NexusConfig(phase=1)
        NexusConfig(phase=6)
        with pytest.raises(ValidationError):
            NexusConfig(phase=0)
        with pytest.raises(ValidationError):
            NexusConfig(phase=7)
