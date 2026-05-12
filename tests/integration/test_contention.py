"""Locking contention tests: concurrent process appends to append-only logs."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import yaml

# Script run inside each worker subprocess
_APPEND_SCRIPT = """\
import sys
from pathlib import Path
from nexusforge.persistence.atomic import append_yaml_doc

nexus_dir = Path(sys.argv[1])
worker_id = int(sys.argv[2])
count = int(sys.argv[3])

for i in range(count):
    append_yaml_doc(
        nexus_dir / "memory.log",
        {"worker": worker_id, "seq": i, "data": "x" * 50},
    )
"""


class TestConcurrentAppends:
    def test_n_workers_no_data_loss(self, tmp_path: Path) -> None:
        """N worker processes append to memory.log simultaneously.

        All writes must land exactly once; no doc corruption.
        """
        workers = 5
        events_per_worker = 20
        total = workers * events_per_worker

        nexus_dir = tmp_path / ".nexus"
        nexus_dir.mkdir()

        script = tmp_path / "_append_worker.py"
        script.write_text(_APPEND_SCRIPT, encoding="utf-8")

        procs = [
            subprocess.Popen(
                [
                    sys.executable,
                    str(script),
                    str(nexus_dir),
                    str(worker_id),
                    str(events_per_worker),
                ],
                cwd=str(Path(__file__).resolve().parent.parent.parent),
            )
            for worker_id in range(workers)
        ]

        for p in procs:
            ret = p.wait(timeout=60)
            assert ret == 0, f"Worker exited with code {ret}"

        log = nexus_dir / "memory.log"
        assert log.exists()
        docs = [d for d in yaml.safe_load_all(log.read_text(encoding="utf-8")) if d]

        assert len(docs) == total, (
            f"Expected {total} docs, got {len(docs)} "
            f"(data loss or duplication under contention)"
        )

        # Verify each (worker, seq) pair appears exactly once
        seen: set[tuple[int, int]] = set()
        for doc in docs:
            key = (doc["worker"], doc["seq"])
            assert key not in seen, f"Duplicate entry: {key}"
            seen.add(key)

        assert len(seen) == total

    def test_concurrent_appends_do_not_corrupt_yaml(self, tmp_path: Path) -> None:
        """Each YAML doc must be well-formed after concurrent writes."""
        workers = 3
        events_per_worker = 10

        nexus_dir = tmp_path / ".nexus"
        nexus_dir.mkdir()

        script = tmp_path / "_append_worker.py"
        script.write_text(_APPEND_SCRIPT, encoding="utf-8")

        procs = [
            subprocess.Popen(
                [
                    sys.executable,
                    str(script),
                    str(nexus_dir),
                    str(wid),
                    str(events_per_worker),
                ],
                cwd=str(Path(__file__).resolve().parent.parent.parent),
            )
            for wid in range(workers)
        ]
        for p in procs:
            p.wait(timeout=30)

        log = nexus_dir / "memory.log"
        raw = log.read_text(encoding="utf-8")

        # Must parse without exception
        docs = list(yaml.safe_load_all(raw))
        valid_docs = [d for d in docs if d is not None]
        assert len(valid_docs) == workers * events_per_worker

        for doc in valid_docs:
            assert "worker" in doc
            assert "seq" in doc
            assert "data" in doc
