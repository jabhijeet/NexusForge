"""Tests for AgentMessage discriminated union and parse_agent_message."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from nexusforge.errors import AgentMessageError
from nexusforge.models.memory_event import MemoryEvent, MemoryKind
from nexusforge.models.messages import (
    LogWriteRequest,
    MemoryWriteRequest,
    ShutdownSignal,
    TaskAssignment,
    TaskTransitionRequest,
    parse_agent_message,
)
from nexusforge.models.task import TaskState


def _now() -> datetime:
    return datetime.now(UTC)


class TestMessageParsing:
    def test_task_assignment(self) -> None:
        msg = parse_agent_message({"kind": "task_assignment", "task_id": "NF-1"})
        assert isinstance(msg, TaskAssignment)
        assert msg.task_id == "NF-1"

    def test_task_transition_request_defaults(self) -> None:
        msg = parse_agent_message(
            {
                "kind": "task_transition_request",
                "task_id": "NF-1",
                "to_state": "in_progress",
            }
        )
        assert isinstance(msg, TaskTransitionRequest)
        assert msg.to_state == TaskState.IN_PROGRESS
        assert msg.reason is None
        assert msg.assigned_to is None

    def test_task_transition_request_full(self) -> None:
        msg = parse_agent_message(
            {
                "kind": "task_transition_request",
                "task_id": "NF-2",
                "to_state": "review",
                "reason": "Done",
                "assigned_to": "developer",
            }
        )
        assert isinstance(msg, TaskTransitionRequest)
        assert msg.assigned_to == "developer"

    def test_memory_write_request(self) -> None:
        event = MemoryEvent(
            timestamp=_now(),
            agent="planner",
            kind=MemoryKind.DECISION,
            summary="chose asyncio",
        )
        msg = parse_agent_message(
            {
                "kind": "memory_write_request",
                "event": event.model_dump(mode="json"),
            }
        )
        assert isinstance(msg, MemoryWriteRequest)
        assert msg.event.summary == "chose asyncio"

    def test_log_write_request(self) -> None:
        msg = parse_agent_message(
            {"kind": "log_write_request", "agent": "planner", "message": "task started"}
        )
        assert isinstance(msg, LogWriteRequest)
        assert msg.agent == "planner"

    def test_shutdown_signal(self) -> None:
        msg = parse_agent_message({"kind": "shutdown_signal"})
        assert isinstance(msg, ShutdownSignal)

    def test_unknown_kind_raises(self) -> None:
        with pytest.raises(AgentMessageError):
            parse_agent_message({"kind": "teleportation_request"})

    def test_missing_kind_raises(self) -> None:
        with pytest.raises(AgentMessageError):
            parse_agent_message({"task_id": "NF-1"})

    def test_invalid_state_raises(self) -> None:
        with pytest.raises(AgentMessageError):
            parse_agent_message(
                {
                    "kind": "task_transition_request",
                    "task_id": "NF-1",
                    "to_state": "teleported",
                }
            )

    def test_missing_required_field_raises(self) -> None:
        with pytest.raises(AgentMessageError):
            parse_agent_message({"kind": "task_assignment"})  # missing task_id


class TestMessageModels:
    def test_task_assignment_default_kind(self) -> None:
        msg = TaskAssignment(task_id="NF-99")
        assert msg.kind == "task_assignment"

    def test_shutdown_signal_default_kind(self) -> None:
        msg = ShutdownSignal()
        assert msg.kind == "shutdown_signal"

    def test_task_transition_request_kind(self) -> None:
        msg = TaskTransitionRequest(task_id="NF-1", to_state=TaskState.DONE)
        assert msg.kind == "task_transition_request"
