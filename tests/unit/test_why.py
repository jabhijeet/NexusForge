"""Tests for nexus why command."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from typer.testing import CliRunner

from nexusforge.cli import app
from nexusforge.models.feature import Feature, FeatureState
from nexusforge.models.memory_event import MemoryEvent, MemoryKind
from nexusforge.models.task import Task, TaskState
from nexusforge.persistence.atomic import append_yaml_doc
from nexusforge.persistence.store import write_model_list

runner = CliRunner()


def _now() -> datetime:
    return datetime.now(UTC)


def _task(
    n: int, state: TaskState = TaskState.IN_PROGRESS, feature_id: str | None = None
) -> Task:
    return Task(
        id=f"NF-{n}",
        title=f"Task {n}",
        state=state,
        feature_id=feature_id,
        created_at=_now(),
        updated_at=_now(),
    )


def _blocked_task(n: int, reason: str) -> Task:
    return Task(
        id=f"NF-{n}",
        title=f"Blocked task {n}",
        state=TaskState.BLOCKED,
        blocked_reason=reason,
        created_at=_now(),
        updated_at=_now(),
    )


class TestWhy:
    def test_not_found_exits_2(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["why", "NF-999"])
        assert r.exit_code == 2

    def test_done_task_reports_complete(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1, TaskState.DONE)])
        r = runner.invoke(app, ["why", "NF-1"])
        assert r.exit_code == 0
        assert "Complete" in r.output or "complete" in r.output.lower()

    def test_blocked_shows_reason(self, isolated_nexus: Path) -> None:
        write_model_list(
            isolated_nexus / "tasks.yaml", [_blocked_task(1, "waiting for API access")]
        )
        r = runner.invoke(app, ["why", "NF-1"])
        assert r.exit_code == 0
        assert "waiting for API access" in r.output

    def test_shows_task_state(self, isolated_nexus: Path) -> None:
        write_model_list(
            isolated_nexus / "tasks.yaml", [_task(1, TaskState.IN_PROGRESS)]
        )
        r = runner.invoke(app, ["why", "NF-1"])
        assert r.exit_code == 0
        assert "in_progress" in r.output

    def test_shows_feature_chain(self, isolated_nexus: Path) -> None:
        write_model_list(
            isolated_nexus / "tasks.yaml",
            [_task(1, TaskState.IN_PROGRESS, feature_id="NF-F1")],
        )
        feature = Feature(
            id="NF-F1",
            title="My Feature",
            state=FeatureState.DEV_COMPLETE,
            task_ids=["NF-1"],
            created_at=_now(),
            updated_at=_now(),
        )
        write_model_list(isolated_nexus / "features.yaml", [feature])
        r = runner.invoke(app, ["why", "NF-1"])
        assert r.exit_code == 0
        assert "NF-F1" in r.output

    def test_shows_pending_siblings(self, isolated_nexus: Path) -> None:
        write_model_list(
            isolated_nexus / "tasks.yaml",
            [
                _task(1, TaskState.IN_PROGRESS, feature_id="NF-F1"),
                _task(2, TaskState.DEFINED, feature_id="NF-F1"),
            ],
        )
        feature = Feature(
            id="NF-F1",
            title="Feature",
            task_ids=["NF-1", "NF-2"],
            created_at=_now(),
            updated_at=_now(),
        )
        write_model_list(isolated_nexus / "features.yaml", [feature])
        r = runner.invoke(app, ["why", "NF-1"])
        assert r.exit_code == 0
        assert "NF-2" in r.output

    def test_shows_related_reflections(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1)])
        event = MemoryEvent(
            timestamp=_now(),
            agent="orchestrator",
            kind=MemoryKind.REFLECTION,
            summary="NF-1 bounced from review",
            issue="Tests failed",
            corrective_action="Fix tests",
            related_task_ids=["NF-1"],
        )
        append_yaml_doc(
            isolated_nexus / "reflection.log",
            event.model_dump(mode="json"),
        )
        r = runner.invoke(app, ["why", "NF-1"])
        assert r.exit_code == 0
        assert "NF-1 bounced from review" in r.output
        assert "Fix tests" in r.output
