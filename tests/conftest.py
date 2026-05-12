"""Shared pytest fixtures for NexusForge tests."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from nexusforge.models.approval import Approval
from nexusforge.models.delivery import Delivery, DeliveryState
from nexusforge.models.feature import Feature, FeatureState
from nexusforge.models.memory_event import MemoryEvent, MemoryKind
from nexusforge.models.progress_event import ProgressEvent
from nexusforge.models.task import Task, TaskState
from nexusforge.providers.fake import FakeProvider


def _now() -> datetime:
    return datetime.now(UTC)


@pytest.fixture()
def sample_task() -> Task:
    """A minimal valid Task in DEFINED state."""
    return Task(
        id="NF-1",
        title="Sample task",
        state=TaskState.DEFINED,
        created_at=_now(),
        updated_at=_now(),
    )


@pytest.fixture()
def sample_feature() -> Feature:
    """A minimal valid Feature in PLANNED state."""
    return Feature(
        id="NF-F1",
        title="Sample feature",
        state=FeatureState.PLANNED,
        created_at=_now(),
        updated_at=_now(),
    )


@pytest.fixture()
def sample_delivery() -> Delivery:
    """A minimal valid Delivery in PLANNED state."""
    return Delivery(
        id="NF-D1",
        title="Sample delivery",
        state=DeliveryState.PLANNED,
        created_at=_now(),
        updated_at=_now(),
    )


@pytest.fixture()
def sample_approval() -> Approval:
    """A minimal valid Approval."""
    return Approval(
        entity_id="NF-F1",
        entity_type="feature",
        approver="reviewer",
        verdict="approved",
        timestamp=_now(),
    )


@pytest.fixture()
def sample_memory_event() -> MemoryEvent:
    """A minimal valid MemoryEvent."""
    return MemoryEvent(
        timestamp=_now(),
        agent="planner",
        kind=MemoryKind.DECISION,
        summary="Chose atomic file writes for persistence",
        tags=["persistence", "design"],
    )


@pytest.fixture()
def sample_progress_event() -> ProgressEvent:
    """A minimal valid ProgressEvent."""
    return ProgressEvent(
        timestamp=_now(),
        agent="orchestrator",
        entity_id="NF-1",
        entity_type="task",
        from_state="defined",
        to_state="in_progress",
    )


@pytest.fixture()
def fake_provider() -> FakeProvider:
    """FakeProvider with no preset responses (returns default)."""
    return FakeProvider()


@pytest.fixture()
def isolated_nexus(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Scaffold .nexus/ inside tmp_path and chdir into it.

    Returns the .nexus/ directory path. Uses monkeypatch.chdir so the
    working directory is automatically restored after each test.
    """
    from nexusforge.cli import _scaffold_nexus_dir

    monkeypatch.chdir(tmp_path)
    _scaffold_nexus_dir()
    return tmp_path / ".nexus"


@pytest.fixture()
def nexus_dir(tmp_path: Path) -> Path:
    """A scaffolded .nexus/ directory inside tmp_path (no chdir)."""
    import os

    from nexusforge.cli import _scaffold_nexus_dir

    original = Path.cwd()
    os.chdir(tmp_path)
    try:
        _scaffold_nexus_dir()
    finally:
        os.chdir(original)
    return tmp_path / ".nexus"
