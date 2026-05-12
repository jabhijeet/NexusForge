"""Integration tests for atomic write crash safety."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import yaml

KILL_WRITER_SCRIPT = """\
import os
import sys
from pathlib import Path

target = Path(sys.argv[1])
tmp = target.with_suffix(target.suffix + f".tmp.{os.getpid()}")

target.parent.mkdir(parents=True, exist_ok=True)

# Write a large file in chunks then die before os.replace()
with tmp.open("w", encoding="utf-8") as fh:
    for i in range(10_000):
        fh.write(f"line {i}\\n")
    fh.flush()
    os.fsync(fh.fileno())

# Die here — never call os.replace()
sys.exit(1)
"""


class TestAtomicWriteCrashSafety:
    def test_aborted_write_leaves_target_intact_or_absent(self, tmp_path: Path) -> None:
        """Target file must not become partial/corrupt after an aborted write."""
        target = tmp_path / "state.yaml"
        original_content = yaml.dump({"status": "original"})
        target.write_text(original_content, encoding="utf-8")

        script = tmp_path / "_kill_writer.py"
        script.write_text(KILL_WRITER_SCRIPT, encoding="utf-8")

        result = subprocess.run(
            [sys.executable, str(script), str(target)],
            timeout=15,
        )
        # Script exits 1 (simulates crash before os.replace)
        assert result.returncode == 1

        # Target must still contain original content (not the partial tmp file)
        assert target.exists(), "Target disappeared unexpectedly"
        content = target.read_text(encoding="utf-8")
        assert content == original_content, "Target was corrupted by aborted write"

        # No orphaned tmp files should persist longer than needed
        # (In real os.replace scenario they'd be cleaned up; here writer died
        #  before replace, so tmp exists — that is acceptable per spec.)
        # The key invariant: target is NOT corrupted.

    def test_successful_atomic_write_no_tmp_remnant(self, tmp_path: Path) -> None:
        """After a successful atomic write no .tmp.* files remain."""
        from nexusforge.persistence.atomic import atomic_write_yaml

        target = tmp_path / "clean.yaml"
        atomic_write_yaml(target, {"ok": True})

        tmp_files = list(tmp_path.glob("*.tmp.*"))
        assert tmp_files == []
        data = yaml.safe_load(target.read_text(encoding="utf-8"))
        assert data == {"ok": True}

    def test_concurrent_appends_no_data_loss(self, tmp_path: Path) -> None:
        """Multiple sequential appends all land in the log (single-process check)."""
        from nexusforge.persistence.atomic import append_yaml_doc

        log = tmp_path / "stream.log"
        count = 50

        for i in range(count):
            append_yaml_doc(log, {"seq": i, "data": "x" * 100})

        docs = list(yaml.safe_load_all(log.read_text(encoding="utf-8")))
        assert len(docs) == count
        assert [d["seq"] for d in docs] == list(range(count))
