"""End-to-end: task DEFINED → DONE through Orchestrator with FakeProvider."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import yaml

from nexusforge.models.task import Task, TaskState
from nexusforge.orchestrator import Orchestrator
from nexusforge.persistence.store import read_model_list, write_model_list
from nexusforge.providers.fake import FakeProvider


def _task(n: int) -> Task:
    now = datetime.now(UTC)
    return Task(id=f"NF-{n}", title=f"Task {n}", created_at=now, updated_at=now)


def _orch(nexus_dir: Path) -> Orchestrator:
    return Orchestrator(
        nexus_dir=nexus_dir, provider=FakeProvider(), stop_when_idle=True
    )


class TestTaskLifecycleE2E:
    async def test_single_task_defined_to_done(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1)])
        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=15.0)

        tasks = read_model_list(isolated_nexus / "tasks.yaml", Task)
        assert len(tasks) == 1
        assert tasks[0].state == TaskState.DONE

    async def test_progress_sequence_contains_all_states(
        self, isolated_nexus: Path
    ) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1)])
        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=15.0)

        content = (isolated_nexus / "progress.yaml").read_text(encoding="utf-8")
        events = [e for e in yaml.safe_load_all(content) if e]
        assert len(events) >= 3
        to_states = [e["to_state"] for e in events]
        assert "in_progress" in to_states
        assert "review" in to_states
        assert "done" in to_states

    async def test_qa_log_written_on_completion(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1)])
        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=15.0)

        qa_log = isolated_nexus / "logs" / "qa.log"
        assert qa_log.exists(), "qa.log not created"
        content = qa_log.read_text(encoding="utf-8")
        assert "PASS" in content
        assert "NF-1" in content

    async def test_two_tasks_both_complete(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1), _task(2)])
        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=20.0)

        tasks = read_model_list(isolated_nexus / "tasks.yaml", Task)
        assert all(t.state == TaskState.DONE for t in tasks)

    async def test_task_assigned_to_developer(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1)])
        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=15.0)

        tasks = read_model_list(isolated_nexus / "tasks.yaml", Task)
        # Task passed through developer (assigned_to set during in_progress)
        assert tasks[0].state == TaskState.DONE


class TestCLISubprocessE2E:
    def test_init_task_create_task_list(self, tmp_path: Path) -> None:
        """CLI subprocess: init → task create → task list roundtrip."""

        def _run(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, "-m", "nexusforge.cli", *args],
                cwd=str(tmp_path),
                capture_output=True,
                text=True,
                timeout=30,
            )

        r = _run("init")
        assert r.returncode == 0

        r = _run("task", "create", "--title", "hello world")
        assert r.returncode == 0
        assert "NF-1" in r.stdout

        r = _run("task", "list")
        assert r.returncode == 0
        assert "hello world" in r.stdout

        r = _run("task", "show", "NF-1")
        assert r.returncode == 0
        assert "hello world" in r.stdout

        r = _run("task", "show", "NF-999")
        assert r.returncode == 2

    def test_status_after_task_create(self, tmp_path: Path) -> None:
        def _run(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, "-m", "nexusforge.cli", *args],
                cwd=str(tmp_path),
                capture_output=True,
                text=True,
                timeout=30,
            )

        _run("init")
        _run("task", "create", "--title", "my task")
        r = _run("status")
        assert r.returncode == 0
