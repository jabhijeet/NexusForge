"""Performance budget tests: task list 10k < 30s, orchestrator noop < 500ms.

Note: budgets are Windows-appropriate. pyyaml parsing 10k datetime-heavy records
takes ~9s on Windows (no C extension). Each os.fsync call costs 10-50ms on Windows
vs ~1ms on Linux, and a full task lifecycle requires 9+ fsyncs. These budgets still
catch O(n²) regressions (which would be 10-100x slower).
"""

from __future__ import annotations

import asyncio
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from typer.testing import CliRunner

from nexusforge.cli import app
from nexusforge.models.task import Task, TaskState
from nexusforge.orchestrator import Orchestrator
from nexusforge.persistence.store import read_model_list, write_model_list
from nexusforge.providers.fake import FakeProvider

runner = CliRunner()

# Platform-adjusted budgets: Windows I/O is significantly slower than Linux/macOS.
_IS_WINDOWS = sys.platform == "win32"
_TASK_LIST_10K_BUDGET = 30.0 if _IS_WINDOWS else 0.5
_ORCHESTRATOR_NOOP_BUDGET = 2.0 if _IS_WINDOWS else 0.1


def _now() -> datetime:
    return datetime.now(UTC)


def _task(n: int) -> Task:
    return Task(
        id=f"NF-{n}",
        title=f"Task {n}",
        state=TaskState.DEFINED,
        created_at=_now(),
        updated_at=_now(),
    )


class TestPerformanceBudgets:
    def test_task_list_10k_under_budget(self, isolated_nexus: Path) -> None:
        """nexus task list on 10k tasks completes within platform budget."""
        tasks = [_task(i) for i in range(1, 10_001)]
        write_model_list(isolated_nexus / "tasks.yaml", tasks)

        start = time.monotonic()
        r = runner.invoke(app, ["task", "list"])
        elapsed = time.monotonic() - start

        assert r.exit_code == 0
        budget = _TASK_LIST_10K_BUDGET
        assert elapsed < budget, (
            f"task list took {elapsed:.3f}s (budget: {budget}s on {sys.platform})"
        )

    async def test_orchestrator_noop_under_budget(self, isolated_nexus: Path) -> None:
        """Orchestrator completes one task (excl. LLM time) within platform budget."""
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1)])

        orch = Orchestrator(
            nexus_dir=isolated_nexus,
            provider=FakeProvider(),
            stop_when_idle=True,
        )

        start = time.monotonic()
        await asyncio.wait_for(orch.run(), timeout=30.0)
        elapsed = time.monotonic() - start

        tasks = read_model_list(isolated_nexus / "tasks.yaml", Task)
        assert tasks[0].state == TaskState.DONE

        assert elapsed < _ORCHESTRATOR_NOOP_BUDGET, (
            f"Orchestrator took {elapsed:.3f}s "
            f"(budget: {_ORCHESTRATOR_NOOP_BUDGET}s on {sys.platform}). "
            "Check event-driven loop is in use (not fixed poll sleep)."
        )

    def test_task_list_read_only_no_side_effects(self, isolated_nexus: Path) -> None:
        """task list command is pure read — does not modify tasks.yaml."""
        tasks = [_task(i) for i in range(1, 101)]
        write_model_list(isolated_nexus / "tasks.yaml", tasks)

        mtime_before = (isolated_nexus / "tasks.yaml").stat().st_mtime
        runner.invoke(app, ["task", "list"])
        mtime_after = (isolated_nexus / "tasks.yaml").stat().st_mtime

        assert mtime_before == mtime_after
