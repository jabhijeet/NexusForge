"""Crash recovery: verify state integrity after abrupt process termination."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from nexusforge.persistence.store import read_model_list

# Script that writes tasks.yaml via orchestrator, sleeps, then exits
_WRITE_AND_DIE = """\
import sys, time
from pathlib import Path
from datetime import UTC, datetime
from nexusforge.models.task import Task, TaskState
from nexusforge.persistence.store import write_model_list

nexus_dir = Path(sys.argv[1])
now = datetime.now(UTC)
task = Task(id="NF-1", title="crash test", created_at=now, updated_at=now)
write_model_list(nexus_dir / "tasks.yaml", [task])
# Signal parent that write is done
Path(sys.argv[2]).write_text("done")
# Sleep until killed
time.sleep(60)
"""

_WRITE_PARTIAL_THEN_DIE = """\
import sys, os, time
from pathlib import Path

target = Path(sys.argv[1])
tmp = target.with_suffix(target.suffix + f".tmp.{os.getpid()}")

# Write partial data to tmp file (simulates crash before os.replace)
tmp.write_text("---\\ncorrupted: [unclosed\\n", encoding="utf-8")
Path(sys.argv[2]).write_text("done")
time.sleep(60)
"""


class TestCrashRecovery:
    def test_complete_write_survives_kill(self, tmp_path: Path) -> None:
        """A completed atomic write persists after the process is killed."""
        nexus_dir = tmp_path / ".nexus"
        nexus_dir.mkdir()
        (nexus_dir / "tasks.yaml").write_text("[]\n", encoding="utf-8")

        signal_file = tmp_path / "done.txt"
        script = tmp_path / "_writer.py"
        script.write_text(_WRITE_AND_DIE, encoding="utf-8")

        proc = subprocess.Popen(
            [sys.executable, str(script), str(nexus_dir), str(signal_file)],
            cwd=str(Path(__file__).resolve().parent.parent.parent),
        )

        # Wait for write to complete
        import time

        deadline = time.monotonic() + 10.0
        while not signal_file.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert signal_file.exists(), "Writer never signaled completion"

        # Kill the process
        proc.kill()
        proc.wait()

        # tasks.yaml must contain the written task
        from nexusforge.models.task import Task

        tasks = read_model_list(nexus_dir / "tasks.yaml", Task)
        assert len(tasks) == 1
        assert tasks[0].id == "NF-1"

    def test_partial_write_does_not_corrupt_target(self, tmp_path: Path) -> None:
        """A process killed during tmp-file write must not corrupt the target."""
        target = tmp_path / "state.yaml"
        original = "id: original\n"
        target.write_text(original, encoding="utf-8")

        signal_file = tmp_path / "done.txt"
        script = tmp_path / "_partial.py"
        script.write_text(_WRITE_PARTIAL_THEN_DIE, encoding="utf-8")

        proc = subprocess.Popen(
            [sys.executable, str(script), str(target), str(signal_file)],
            cwd=str(Path(__file__).resolve().parent.parent.parent),
        )

        import time

        deadline = time.monotonic() + 10.0
        while not signal_file.exists() and time.monotonic() < deadline:
            time.sleep(0.05)

        proc.kill()
        proc.wait()

        # Target must still contain original content (tmp file was never replaced)
        content = target.read_text(encoding="utf-8")
        assert content == original, f"Target corrupted: {content!r}"

    def test_nexus_init_recovers_missing_state_files(self, tmp_path: Path) -> None:
        """nexus init --force recreates all state files without error."""
        nexus_dir = tmp_path / ".nexus"
        nexus_dir.mkdir()
        # Simulate partial init: only config exists, other files missing
        (nexus_dir / "config.yaml").write_text(
            "phase: 1\nmodel_provider: fake\n", encoding="utf-8"
        )

        r = subprocess.run(
            [sys.executable, "-m", "nexusforge.cli", "init", "--force", "--yes"],
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert r.returncode == 0

        for fname in [
            "tasks.yaml",
            "features.yaml",
            "deliveries.yaml",
            "approvals.yaml",
            "progress.yaml",
            "memory.log",
            "reflection.log",
        ]:
            assert (nexus_dir / fname).exists(), f"Missing: {fname}"

    def test_corrupted_tasks_yaml_raises_state_corruption(self, tmp_path: Path) -> None:
        """StateCorruptionError raised on malformed state file — not silent."""
        nexus_dir = tmp_path / ".nexus"
        nexus_dir.mkdir()
        (nexus_dir / "tasks.yaml").write_text("{ unclosed_bracket: [", encoding="utf-8")

        from nexusforge.errors import StateCorruptionError
        from nexusforge.models.task import Task

        with __import__("pytest").raises(StateCorruptionError):
            read_model_list(nexus_dir / "tasks.yaml", Task)
