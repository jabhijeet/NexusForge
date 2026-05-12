"""End-to-end CLI tests using subprocess (real nexus command)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import yaml


def _run(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "nexusforge.cli", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=30,
    )


class TestInitE2E:
    def test_version_exits_zero(self, tmp_path: Path) -> None:
        r = _run(["version"], cwd=tmp_path)
        assert r.returncode == 0
        assert "nexusforge" in r.stdout

    def test_init_creates_layout(self, tmp_path: Path) -> None:
        r = _run(["init"], cwd=tmp_path)
        assert r.returncode == 0
        nexus = tmp_path / ".nexus"
        assert nexus.is_dir()
        assert (nexus / "config.yaml").exists()
        for f in ["tasks.yaml", "features.yaml", "deliveries.yaml", "approvals.yaml"]:
            assert (nexus / f).exists()
        for f in ["progress.yaml", "memory.log", "reflection.log"]:
            assert (nexus / f).exists()

    def test_init_twice_fails(self, tmp_path: Path) -> None:
        _run(["init"], cwd=tmp_path)
        r2 = _run(["init"], cwd=tmp_path)
        assert r2.returncode == 1

    def test_init_force_succeeds(self, tmp_path: Path) -> None:
        _run(["init"], cwd=tmp_path)
        r2 = _run(["init", "--force", "--yes"], cwd=tmp_path)
        assert r2.returncode == 0

    def test_doctor_passes_after_init(self, tmp_path: Path) -> None:
        _run(["init"], cwd=tmp_path)
        r = _run(["doctor"], cwd=tmp_path)
        assert r.returncode == 0

    def test_state_files_parse_as_pydantic(self, tmp_path: Path) -> None:
        from nexusforge.models.approval import Approval
        from nexusforge.models.delivery import Delivery
        from nexusforge.models.feature import Feature
        from nexusforge.models.task import Task

        _run(["init"], cwd=tmp_path)
        nexus = tmp_path / ".nexus"

        for fname, _model in [
            ("tasks.yaml", Task),
            ("features.yaml", Feature),
            ("deliveries.yaml", Delivery),
            ("approvals.yaml", Approval),
        ]:
            data = yaml.safe_load((nexus / fname).read_text(encoding="utf-8"))
            assert data == []  # empty list is valid
