"""Tests for Phase 2 CLI commands: task list/show/create, status, logs."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import yaml
from typer.testing import CliRunner

from nexusforge.cli import app
from nexusforge.models.task import Task, TaskState
from nexusforge.persistence.store import write_model_list

runner = CliRunner()


def _task(n: int, state: TaskState = TaskState.DEFINED) -> Task:
    now = datetime.now(UTC)
    return Task(
        id=f"NF-{n}", title=f"Task {n}", state=state, created_at=now, updated_at=now
    )


class TestTaskList:
    def test_empty_tasks_exits_zero(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["task", "list"])
        assert r.exit_code == 0

    def test_lists_all_tasks(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1), _task(2)])
        r = runner.invoke(app, ["task", "list"])
        assert r.exit_code == 0
        assert "NF-1" in r.output
        assert "NF-2" in r.output

    def test_filter_by_state_done(self, isolated_nexus: Path) -> None:
        write_model_list(
            isolated_nexus / "tasks.yaml",
            [_task(1, TaskState.DEFINED), _task(2, TaskState.DONE)],
        )
        r = runner.invoke(app, ["task", "list", "--state", "done"])
        assert r.exit_code == 0
        assert "NF-2" in r.output
        assert "NF-1" not in r.output

    def test_filter_by_agent(self, isolated_nexus: Path) -> None:
        now = datetime.now(UTC)
        t1 = Task(
            id="NF-1",
            title="T1",
            state=TaskState.IN_PROGRESS,
            assigned_to="developer",
            created_at=now,
            updated_at=now,
        )
        t2 = _task(2)
        write_model_list(isolated_nexus / "tasks.yaml", [t1, t2])
        r = runner.invoke(app, ["task", "list", "--agent", "developer"])
        assert r.exit_code == 0
        assert "NF-1" in r.output
        assert "NF-2" not in r.output


class TestTaskShow:
    def test_shows_existing_task(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1)])
        r = runner.invoke(app, ["task", "show", "NF-1"])
        assert r.exit_code == 0
        assert "NF-1" in r.output
        assert "Task 1" in r.output

    def test_not_found_exits_2(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["task", "show", "NF-999"])
        assert r.exit_code == 2

    def test_shows_acceptance_criteria(self, isolated_nexus: Path) -> None:
        now = datetime.now(UTC)
        t = Task(
            id="NF-1",
            title="T",
            acceptance_criteria=["Must pass all tests"],
            created_at=now,
            updated_at=now,
        )
        write_model_list(isolated_nexus / "tasks.yaml", [t])
        r = runner.invoke(app, ["task", "show", "NF-1"])
        assert r.exit_code == 0
        assert "Must pass all tests" in r.output


class TestTaskCreate:
    def test_creates_first_task(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["task", "create", "--title", "My first task"])
        assert r.exit_code == 0
        assert "NF-1" in r.output

        raw = yaml.safe_load(
            (isolated_nexus / "tasks.yaml").read_text(encoding="utf-8")
        )
        assert len(raw) == 1
        assert raw[0]["id"] == "NF-1"
        assert raw[0]["title"] == "My first task"
        assert raw[0]["state"] == "defined"

    def test_auto_increments_from_existing(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(5)])
        r = runner.invoke(app, ["task", "create", "--title", "Next"])
        assert r.exit_code == 0
        raw = yaml.safe_load(
            (isolated_nexus / "tasks.yaml").read_text(encoding="utf-8")
        )
        ids = {t["id"] for t in raw}
        assert "NF-6" in ids

    def test_create_with_feature_id(self, isolated_nexus: Path) -> None:
        r = runner.invoke(
            app, ["task", "create", "--title", "Feature task", "--feature", "NF-F1"]
        )
        assert r.exit_code == 0
        raw = yaml.safe_load(
            (isolated_nexus / "tasks.yaml").read_text(encoding="utf-8")
        )
        assert raw[0]["feature_id"] == "NF-F1"

    def test_create_multiple_tasks(self, isolated_nexus: Path) -> None:
        runner.invoke(app, ["task", "create", "--title", "First"])
        runner.invoke(app, ["task", "create", "--title", "Second"])
        raw = yaml.safe_load(
            (isolated_nexus / "tasks.yaml").read_text(encoding="utf-8")
        )
        assert len(raw) == 2
        assert raw[0]["id"] == "NF-1"
        assert raw[1]["id"] == "NF-2"


class TestStatus:
    def test_empty_exits_zero(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["status"])
        assert r.exit_code == 0

    def test_shows_in_progress_tasks(self, isolated_nexus: Path) -> None:
        write_model_list(
            isolated_nexus / "tasks.yaml",
            [_task(1, TaskState.IN_PROGRESS), _task(2, TaskState.DONE)],
        )
        r = runner.invoke(app, ["status"])
        assert r.exit_code == 0
        assert "NF-1" in r.output

    def test_shows_counts(self, isolated_nexus: Path) -> None:
        write_model_list(
            isolated_nexus / "tasks.yaml",
            [_task(1, TaskState.DEFINED), _task(2, TaskState.DONE)],
        )
        r = runner.invoke(app, ["status"])
        assert r.exit_code == 0
        assert "defined" in r.output
        assert "done" in r.output


class TestLogs:
    def test_no_logs_dir_exits_zero(self, isolated_nexus: Path) -> None:
        # Remove logs dir to test graceful handling
        logs_dir = isolated_nexus / "logs"
        logs_dir.rmdir()
        r = runner.invoke(app, ["logs"])
        assert r.exit_code == 0

    def test_shows_log_content(self, isolated_nexus: Path) -> None:
        log_path = isolated_nexus / "logs" / "planner.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("line1\nline2\nline3\n", encoding="utf-8")
        r = runner.invoke(app, ["logs", "--agent", "planner"])
        assert r.exit_code == 0
        assert "line1" in r.output
        assert "line3" in r.output

    def test_tail_limits_output(self, isolated_nexus: Path) -> None:
        log_path = isolated_nexus / "logs" / "developer.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        content = "\n".join(f"line{i}" for i in range(1, 11))
        log_path.write_text(content + "\n", encoding="utf-8")
        r = runner.invoke(app, ["logs", "--agent", "developer", "--tail", "3"])
        assert r.exit_code == 0
        assert "line10" in r.output
        # "line1\n" checks exact line — avoids false match from "line10"
        assert "line1\n" not in r.output

    def test_missing_agent_log_reports_gracefully(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["logs", "--agent", "nonexistent"])
        assert r.exit_code == 0
        assert "No log found" in r.output
