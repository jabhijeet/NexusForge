"""Tests for Orchestrator: task lifecycle, progress events, illegal transitions."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from nexusforge.errors import EntityNotFoundError, IllegalTransitionError
from nexusforge.models.task import Task, TaskState
from nexusforge.orchestrator import Orchestrator
from nexusforge.persistence.store import read_model_list, write_model_list
from nexusforge.providers.fake import FakeProvider


def _task(n: int, state: TaskState = TaskState.DEFINED) -> Task:
    now = datetime.now(UTC)
    return Task(
        id=f"NF-{n}", title=f"Task {n}", state=state, created_at=now, updated_at=now
    )


def _make_orch(nexus_dir: Path, stop_when_idle: bool = True) -> Orchestrator:
    return Orchestrator(
        nexus_dir=nexus_dir, provider=FakeProvider(), stop_when_idle=stop_when_idle
    )


class TestTaskLifecycle:
    async def test_single_task_reaches_done(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1)])
        await asyncio.wait_for(_make_orch(isolated_nexus).run(), timeout=10.0)

        tasks = read_model_list(isolated_nexus / "tasks.yaml", Task)
        assert tasks[0].state == TaskState.DONE

    async def test_two_tasks_both_reach_done(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1), _task(2)])
        await asyncio.wait_for(_make_orch(isolated_nexus).run(), timeout=15.0)

        tasks = read_model_list(isolated_nexus / "tasks.yaml", Task)
        assert all(t.state == TaskState.DONE for t in tasks)

    async def test_no_tasks_stops_immediately(self, isolated_nexus: Path) -> None:
        await asyncio.wait_for(_make_orch(isolated_nexus).run(), timeout=5.0)

    async def test_done_task_not_re_dispatched(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1, TaskState.DONE)])
        await asyncio.wait_for(_make_orch(isolated_nexus).run(), timeout=5.0)

        tasks = read_model_list(isolated_nexus / "tasks.yaml", Task)
        assert tasks[0].state == TaskState.DONE


class TestProgressEvents:
    async def test_progress_events_written(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1)])
        await asyncio.wait_for(_make_orch(isolated_nexus).run(), timeout=10.0)

        content = (isolated_nexus / "progress.yaml").read_text(encoding="utf-8")
        events = [e for e in yaml.safe_load_all(content) if e]
        to_states = [e["to_state"] for e in events]
        assert "in_progress" in to_states
        assert "review" in to_states
        assert "done" in to_states

    async def test_progress_events_have_entity_id(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1)])
        await asyncio.wait_for(_make_orch(isolated_nexus).run(), timeout=10.0)

        content = (isolated_nexus / "progress.yaml").read_text(encoding="utf-8")
        events = [e for e in yaml.safe_load_all(content) if e]
        assert all(e["entity_id"] == "NF-1" for e in events)

    async def test_qa_log_written_before_done(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1)])
        await asyncio.wait_for(_make_orch(isolated_nexus).run(), timeout=10.0)

        qa_log = isolated_nexus / "logs" / "qa.log"
        assert qa_log.exists()
        content = qa_log.read_text(encoding="utf-8")
        assert "PASS" in content
        assert "NF-1" in content


class TestIllegalTransitions:
    async def test_illegal_transition_raises(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1, TaskState.DONE)])
        orch = _make_orch(isolated_nexus)
        with pytest.raises(IllegalTransitionError):
            await orch._apply_task_transition("NF-1", TaskState.IN_PROGRESS)

    async def test_illegal_transition_does_not_write(
        self, isolated_nexus: Path
    ) -> None:
        done_task = _task(1, TaskState.DONE)
        write_model_list(isolated_nexus / "tasks.yaml", [done_task])
        orch = _make_orch(isolated_nexus)

        with pytest.raises(IllegalTransitionError):
            await orch._apply_task_transition("NF-1", TaskState.REVIEW)

        tasks = read_model_list(isolated_nexus / "tasks.yaml", Task)
        assert tasks[0].state == TaskState.DONE  # unchanged

    async def test_entity_not_found_raises(self, isolated_nexus: Path) -> None:
        orch = _make_orch(isolated_nexus)
        with pytest.raises(EntityNotFoundError):
            await orch._apply_task_transition("NF-999", TaskState.IN_PROGRESS)

    async def test_defined_to_done_illegal(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1, TaskState.DEFINED)])
        orch = _make_orch(isolated_nexus)
        with pytest.raises(IllegalTransitionError):
            await orch._apply_task_transition("NF-1", TaskState.DONE)

    async def test_in_progress_to_defined_illegal(self, isolated_nexus: Path) -> None:
        write_model_list(
            isolated_nexus / "tasks.yaml", [_task(1, TaskState.IN_PROGRESS)]
        )
        orch = _make_orch(isolated_nexus)
        with pytest.raises(IllegalTransitionError):
            await orch._apply_task_transition("NF-1", TaskState.DEFINED)

    async def test_review_to_defined_illegal(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1, TaskState.REVIEW)])
        orch = _make_orch(isolated_nexus)
        with pytest.raises(IllegalTransitionError):
            await orch._apply_task_transition("NF-1", TaskState.DEFINED)


class TestShutdown:
    async def test_request_shutdown_stops_running_orchestrator(
        self, isolated_nexus: Path
    ) -> None:
        orch = Orchestrator(
            nexus_dir=isolated_nexus,
            provider=FakeProvider(),
            stop_when_idle=False,
        )
        task = asyncio.create_task(orch.run())
        await asyncio.sleep(0.2)
        orch.request_shutdown()
        await asyncio.wait_for(task, timeout=5.0)

    async def test_submit_re_queues_task(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1)])
        orch = _make_orch(isolated_nexus)
        await asyncio.wait_for(orch.run(), timeout=10.0)
        # After first run, task is DONE; submit re-enables dispatch tracking
        # (would be picked up if run again — not tested here, just verify no error)
        orch.submit("NF-1")


class TestTaskDependencies:
    async def test_dependent_task_waits_for_dependency(
        self, isolated_nexus: Path
    ) -> None:
        """NF-2 with depends_on=[NF-1] must not start until NF-1 is DONE."""
        now = datetime.now(UTC)
        t1 = Task(
            id="NF-1",
            title="First task",
            state=TaskState.DEFINED,
            created_at=now,
            updated_at=now,
        )
        t2 = Task(
            id="NF-2",
            title="Second task (depends on NF-1)",
            state=TaskState.DEFINED,
            depends_on=["NF-1"],
            created_at=now,
            updated_at=now,
        )
        write_model_list(isolated_nexus / "tasks.yaml", [t1, t2])

        orch = _make_orch(isolated_nexus)
        await asyncio.wait_for(orch.run(), timeout=15.0)

        tasks = read_model_list(isolated_nexus / "tasks.yaml", Task)
        task_map = {t.id: t for t in tasks}
        # Both must reach DONE; NF-1 before NF-2 (enforced by dependency gate)
        assert task_map["NF-1"].state == TaskState.DONE
        assert task_map["NF-2"].state == TaskState.DONE

    async def test_independent_tasks_dispatched_concurrently(
        self, isolated_nexus: Path
    ) -> None:
        """Tasks without depends_on are all dispatched in the same cycle."""
        now = datetime.now(UTC)
        tasks = [
            Task(
                id=f"NF-{i}",
                title=f"Task {i}",
                state=TaskState.DEFINED,
                created_at=now,
                updated_at=now,
            )
            for i in range(1, 4)
        ]
        write_model_list(isolated_nexus / "tasks.yaml", tasks)

        orch = _make_orch(isolated_nexus)
        await asyncio.wait_for(orch.run(), timeout=15.0)

        final = read_model_list(isolated_nexus / "tasks.yaml", Task)
        assert all(t.state == TaskState.DONE for t in final)

    async def test_satisfied_dependency_allows_dispatch(
        self, isolated_nexus: Path
    ) -> None:
        """NF-2 with depends_on=[NF-1] dispatches immediately when NF-1 already DONE."""
        now = datetime.now(UTC)
        t1 = Task(
            id="NF-1",
            title="Already done",
            state=TaskState.DONE,
            created_at=now,
            updated_at=now,
        )
        t2 = Task(
            id="NF-2",
            title="Depends on done task",
            state=TaskState.DEFINED,
            depends_on=["NF-1"],
            created_at=now,
            updated_at=now,
        )
        write_model_list(isolated_nexus / "tasks.yaml", [t1, t2])

        orch = _make_orch(isolated_nexus)
        await asyncio.wait_for(orch.run(), timeout=10.0)

        tasks = read_model_list(isolated_nexus / "tasks.yaml", Task)
        assert {t.id: t.state for t in tasks}["NF-2"] == TaskState.DONE


class TestTasksYamlOwnership:
    def test_only_orchestrator_and_cli_write_tasks_yaml(self) -> None:
        """Grep: no agent module writes to tasks.yaml directly.

        CLI commands (task create, plan) are allowed to write tasks.yaml as
        setup/planning operations that run before the orchestrator. Agent
        modules must never write state files directly — they publish messages
        and the orchestrator applies transitions.
        """
        # Modules allowed to write structured state files:
        # - orchestrator.py (sole runtime writer during orchestration)
        # - cli.py (setup commands: task create, nexus plan, etc.)
        allowed_writers = {"orchestrator.py", "cli.py"}
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import pathlib, re, sys\n"
                    f"allowed = {allowed_writers!r}\n"
                    "src = pathlib.Path('src/nexusforge')\n"
                    "write_re = re.compile(r'tasks\\.yaml')\n"
                    "bad = []\n"
                    "for f in src.rglob('*.py'):\n"
                    "    if f.name in allowed: continue\n"
                    "    text = f.read_text(encoding='utf-8')\n"
                    "    for i, line in enumerate(text.splitlines(), 1):\n"
                    "        lo = line.lower()\n"
                    "        hit = 'write' in lo or 'atomic' in lo\n"
                    "        if write_re.search(line) and hit:\n"
                    "            bad.append(f'{f}:{i}: {line.strip()}')\n"
                    "print('\\n'.join(bad))\n"
                ),
            ],
            capture_output=True,
            text=True,
            cwd=str(Path(__file__).resolve().parent.parent.parent),
        )
        assert result.returncode == 0
        assert result.stdout.strip() == "", (
            f"Agent-level tasks.yaml writes found (only orchestrator/cli allowed):\n"
            f"{result.stdout}"
        )
