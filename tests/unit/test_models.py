"""Tests for pydantic domain models — round-trip and validation."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from nexusforge.models.approval import Approval
from nexusforge.models.delivery import Delivery, DeliveryState
from nexusforge.models.feature import Feature, FeatureState
from nexusforge.models.memory_event import MemoryEvent, MemoryKind
from nexusforge.models.progress_event import ProgressEvent
from nexusforge.models.task import Task, TaskState
from nexusforge.persistence.atomic import atomic_write_yaml


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------------------
# Task
# ---------------------------------------------------------------------------


class TestTask:
    def test_valid(self) -> None:
        t = Task(id="NF-42", title="Do stuff", created_at=_now(), updated_at=_now())
        assert t.state == TaskState.DEFINED
        assert t.id == "NF-42"

    def test_invalid_id(self) -> None:
        with pytest.raises(ValidationError):
            Task(id="WRONG-1", title="x", created_at=_now(), updated_at=_now())

    def test_all_states_valid(self) -> None:
        for state in TaskState:
            t = Task(
                id="NF-1", title="x", state=state, created_at=_now(), updated_at=_now()
            )
            assert t.state == state

    def test_round_trip_yaml(self, tmp_path: Path) -> None:
        t = Task(id="NF-1", title="Hello", created_at=_now(), updated_at=_now())
        path = tmp_path / "task.yaml"
        atomic_write_yaml(path, t.model_dump(mode="json"))
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        t2 = Task.model_validate(raw)
        assert t2.id == t.id
        assert t2.title == t.title
        assert t2.state == t.state


# ---------------------------------------------------------------------------
# Feature
# ---------------------------------------------------------------------------


class TestFeature:
    def test_valid(self) -> None:
        f = Feature(id="NF-F1", title="Feature", created_at=_now(), updated_at=_now())
        assert f.state == FeatureState.PLANNED

    def test_invalid_id(self) -> None:
        with pytest.raises(ValidationError):
            Feature(id="NF-1", title="x", created_at=_now(), updated_at=_now())

    def test_round_trip_yaml(self, tmp_path: Path) -> None:
        f = Feature(
            id="NF-F1",
            title="Feat",
            task_ids=["NF-1", "NF-2"],
            created_at=_now(),
            updated_at=_now(),
        )
        path = tmp_path / "feature.yaml"
        atomic_write_yaml(path, f.model_dump(mode="json"))
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        f2 = Feature.model_validate(raw)
        assert f2.task_ids == ["NF-1", "NF-2"]


# ---------------------------------------------------------------------------
# Delivery
# ---------------------------------------------------------------------------


class TestDelivery:
    def test_valid(self) -> None:
        d = Delivery(id="NF-D1", title="v1", created_at=_now(), updated_at=_now())
        assert d.state == DeliveryState.PLANNED

    def test_invalid_id(self) -> None:
        with pytest.raises(ValidationError):
            Delivery(id="NF-1", title="x", created_at=_now(), updated_at=_now())

    def test_round_trip_yaml(self, tmp_path: Path) -> None:
        d = Delivery(
            id="NF-D1", title="Release 1", created_at=_now(), updated_at=_now()
        )
        path = tmp_path / "delivery.yaml"
        atomic_write_yaml(path, d.model_dump(mode="json"))
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        d2 = Delivery.model_validate(raw)
        assert d2.id == "NF-D1"


# ---------------------------------------------------------------------------
# Approval
# ---------------------------------------------------------------------------


class TestApproval:
    def test_valid(self) -> None:
        a = Approval(
            entity_id="NF-F1",
            entity_type="feature",
            approver="human",
            verdict="approved",
            timestamp=_now(),
        )
        assert a.verdict == "approved"

    def test_invalid_entity_type(self) -> None:
        with pytest.raises(ValidationError):
            Approval(
                entity_id="NF-F1",
                entity_type="sprint",  # type: ignore[arg-type]
                approver="human",
                verdict="approved",
                timestamp=_now(),
            )

    def test_round_trip_yaml(self, tmp_path: Path) -> None:
        a = Approval(
            entity_id="NF-D1",
            entity_type="delivery",
            approver="reviewer",
            verdict="rejected",
            reason="Tests failed",
            timestamp=_now(),
        )
        path = tmp_path / "approval.yaml"
        atomic_write_yaml(path, a.model_dump(mode="json"))
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        a2 = Approval.model_validate(raw)
        assert a2.reason == "Tests failed"


# ---------------------------------------------------------------------------
# MemoryEvent
# ---------------------------------------------------------------------------


class TestMemoryEvent:
    def test_valid_decision(self) -> None:
        me = MemoryEvent(
            timestamp=_now(),
            agent="planner",
            kind=MemoryKind.DECISION,
            summary="Chose asyncio",
            rationale="Better throughput",
        )
        assert me.kind == MemoryKind.DECISION

    def test_valid_reflection(self) -> None:
        me = MemoryEvent(
            timestamp=_now(),
            agent="developer",
            kind=MemoryKind.REFLECTION,
            summary="Task bounced back",
            issue="Tests were wrong",
            corrective_action="Fixed assertions",
        )
        assert me.kind == MemoryKind.REFLECTION

    def test_round_trip_yaml(self, tmp_path: Path) -> None:
        me = MemoryEvent(
            timestamp=_now(),
            agent="qa",
            kind=MemoryKind.FACT,
            summary="Coverage at 85%",
            tags=["coverage", "ci"],
            related_task_ids=["NF-1"],
        )
        path = tmp_path / "memory.yaml"
        atomic_write_yaml(path, me.model_dump(mode="json"))
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        me2 = MemoryEvent.model_validate(raw)
        assert me2.tags == ["coverage", "ci"]


# ---------------------------------------------------------------------------
# ProgressEvent
# ---------------------------------------------------------------------------


class TestProgressEvent:
    def test_valid(self) -> None:
        pe = ProgressEvent(
            timestamp=_now(),
            agent="orchestrator",
            entity_id="NF-1",
            entity_type="task",
            from_state="defined",
            to_state="in_progress",
        )
        assert pe.entity_type == "task"

    def test_invalid_entity_type(self) -> None:
        with pytest.raises(ValidationError):
            ProgressEvent(
                timestamp=_now(),
                agent="orchestrator",
                entity_id="NF-1",
                entity_type="sprint",  # type: ignore[arg-type]
                from_state="x",
                to_state="y",
            )

    def test_round_trip_yaml(self, tmp_path: Path) -> None:
        pe = ProgressEvent(
            timestamp=_now(),
            agent="orchestrator",
            entity_id="NF-F1",
            entity_type="feature",
            from_state="planned",
            to_state="dev_complete",
            reason="All tasks done",
        )
        path = tmp_path / "progress.yaml"
        atomic_write_yaml(path, pe.model_dump(mode="json"))
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        pe2 = ProgressEvent.model_validate(raw)
        assert pe2.reason == "All tasks done"
