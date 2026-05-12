"""Tests for CLI commands: version, init, doctor."""

from __future__ import annotations

from pathlib import Path

import yaml
from typer.testing import CliRunner

from nexusforge.cli import app

runner = CliRunner()


class TestVersion:
    def test_prints_version(self) -> None:
        result = runner.invoke(app, ["version"])
        assert result.exit_code == 0
        assert "nexusforge" in result.stdout
        assert "0.1.0" in result.stdout


class TestInit:
    def test_creates_nexus_dir(self, tmp_path: Path) -> None:
        with runner.isolated_filesystem(temp_dir=tmp_path):
            r = runner.invoke(app, ["init"], catch_exceptions=False)
            assert r.exit_code == 0
            assert Path(".nexus").exists()

    def test_creates_all_state_files(self, tmp_path: Path) -> None:
        with runner.isolated_filesystem(temp_dir=tmp_path):
            runner.invoke(app, ["init"], catch_exceptions=False)
            nexus = Path(".nexus")
            for name in [
                "tasks.yaml",
                "features.yaml",
                "deliveries.yaml",
                "approvals.yaml",
            ]:
                p = nexus / name
                assert p.exists(), f"Missing {name}"
                data = yaml.safe_load(p.read_text(encoding="utf-8"))
                assert data == [] or data is None

            for name in ["progress.yaml", "memory.log", "reflection.log"]:
                assert (nexus / name).exists(), f"Missing {name}"

            assert (nexus / "config.yaml").exists()
            assert (nexus / "logs").is_dir()
            assert (nexus / "reviews").is_dir()

    def test_config_yaml_valid(self, tmp_path: Path) -> None:
        with runner.isolated_filesystem(temp_dir=tmp_path):
            runner.invoke(app, ["init"], catch_exceptions=False)
            cfg_data = yaml.safe_load(
                Path(".nexus/config.yaml").read_text(encoding="utf-8")
            )
            assert cfg_data["phase"] == 1
            assert "model_provider" in cfg_data

    def test_fails_if_already_exists(self, tmp_path: Path) -> None:
        with runner.isolated_filesystem(temp_dir=tmp_path):
            runner.invoke(app, ["init"], catch_exceptions=False)
            r2 = runner.invoke(app, ["init"], catch_exceptions=False)
            assert r2.exit_code == 1

    def test_force_flag_allows_reinit(self, tmp_path: Path) -> None:
        with runner.isolated_filesystem(temp_dir=tmp_path):
            runner.invoke(app, ["init"], catch_exceptions=False)
            r2 = runner.invoke(
                app, ["init", "--force", "--yes"], catch_exceptions=False
            )
            assert r2.exit_code == 0


class TestDoctor:
    def test_fails_without_nexus_dir(self, tmp_path: Path) -> None:
        with runner.isolated_filesystem(temp_dir=tmp_path):
            r = runner.invoke(app, ["doctor"], catch_exceptions=False)
            assert r.exit_code == 1

    def test_passes_after_init(self, tmp_path: Path) -> None:
        with runner.isolated_filesystem(temp_dir=tmp_path):
            runner.invoke(app, ["init"], catch_exceptions=False)
            r = runner.invoke(app, ["doctor"], catch_exceptions=False)
            assert r.exit_code == 0
            assert "OK" in r.stdout


class TestStubCommands:
    """Phase 2+ commands should exit with code 1 (not crash)."""

    def test_start_stub(self, tmp_path: Path) -> None:
        with runner.isolated_filesystem(temp_dir=tmp_path):
            r = runner.invoke(app, ["start"])
            assert r.exit_code == 1

    def test_stop_stub(self, tmp_path: Path) -> None:
        with runner.isolated_filesystem(temp_dir=tmp_path):
            r = runner.invoke(app, ["stop"])
            assert r.exit_code == 1

    def test_status_stub(self, tmp_path: Path) -> None:
        with runner.isolated_filesystem(temp_dir=tmp_path):
            r = runner.invoke(app, ["status"])
            assert r.exit_code == 1
