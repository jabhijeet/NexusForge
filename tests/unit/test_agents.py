"""Tests for AgentBase run loop: shutdown, exception isolation, message dispatch."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from pathlib import Path

from nexusforge.agents.base import AgentBase
from nexusforge.errors import AgentError
from nexusforge.models.messages import AgentMessage, ShutdownSignal, TaskAssignment
from nexusforge.persistence.atomic import append_yaml_doc
from nexusforge.providers.fake import FakeProvider


class _RecordingAgent(AgentBase):
    """Records every non-shutdown message passed to handle()."""

    name = "recorder"
    handled: list[AgentMessage]

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self.handled = []

    async def handle(self, message: AgentMessage) -> None:
        self.handled.append(message)


class _CrashingAgent(AgentBase):
    """Raises on every message — verifies run() survives."""

    name = "crasher"

    async def handle(self, message: AgentMessage) -> None:
        raise RuntimeError("intentional crash in test")


def _make_queues() -> tuple[asyncio.Queue[AgentMessage], asyncio.Queue[AgentMessage]]:
    inbox: asyncio.Queue[AgentMessage] = asyncio.Queue()
    outbox: asyncio.Queue[AgentMessage] = asyncio.Queue()
    return inbox, outbox


def _make_nexus_dir(tmp_path: Path) -> Path:
    nexus_dir = tmp_path / ".nexus"
    (nexus_dir / "logs").mkdir(parents=True, exist_ok=True)
    return nexus_dir


class TestAgentBaseRunLoop:
    async def test_handles_messages_then_shuts_down(self, tmp_path: Path) -> None:
        inbox, outbox = _make_queues()
        nexus_dir = _make_nexus_dir(tmp_path)
        agent = _RecordingAgent(
            inbox=inbox, outbox=outbox, provider=FakeProvider(), nexus_dir=nexus_dir
        )
        await inbox.put(TaskAssignment(task_id="NF-1"))
        await inbox.put(TaskAssignment(task_id="NF-2"))
        await inbox.put(ShutdownSignal())

        await asyncio.wait_for(agent.run(), timeout=2.0)
        assert len(agent.handled) == 2
        assert all(isinstance(m, TaskAssignment) for m in agent.handled)

    async def test_shutdown_signal_exits_immediately(self, tmp_path: Path) -> None:
        inbox, outbox = _make_queues()
        nexus_dir = _make_nexus_dir(tmp_path)
        agent = _RecordingAgent(
            inbox=inbox, outbox=outbox, provider=FakeProvider(), nexus_dir=nexus_dir
        )
        await inbox.put(ShutdownSignal())

        await asyncio.wait_for(agent.run(), timeout=2.0)
        assert agent.handled == []

    async def test_exception_in_handle_does_not_crash_run(self, tmp_path: Path) -> None:
        inbox, outbox = _make_queues()
        nexus_dir = _make_nexus_dir(tmp_path)
        agent = _CrashingAgent(
            inbox=inbox, outbox=outbox, provider=FakeProvider(), nexus_dir=nexus_dir
        )
        await inbox.put(TaskAssignment(task_id="NF-1"))
        await inbox.put(ShutdownSignal())

        # Must complete without propagating RuntimeError
        await asyncio.wait_for(agent.run(), timeout=2.0)

    async def test_logger_uses_agent_name(self, tmp_path: Path) -> None:
        inbox, outbox = _make_queues()
        nexus_dir = _make_nexus_dir(tmp_path)
        agent = _RecordingAgent(
            inbox=inbox, outbox=outbox, provider=FakeProvider(), nexus_dir=nexus_dir
        )
        expected_logger = logging.getLogger("nexusforge.agent.recorder")
        assert agent._logger is expected_logger

    async def test_multiple_shutdown_calls_only_stops_once(
        self, tmp_path: Path
    ) -> None:
        inbox, outbox = _make_queues()
        nexus_dir = _make_nexus_dir(tmp_path)
        agent = _RecordingAgent(
            inbox=inbox, outbox=outbox, provider=FakeProvider(), nexus_dir=nexus_dir
        )
        await inbox.put(ShutdownSignal())
        await inbox.put(ShutdownSignal())  # second one stays in queue, not processed

        await asyncio.wait_for(agent.run(), timeout=2.0)
        assert agent.handled == []


class TestAgentBaseSafePath:
    def test_safe_path_within_project_root_accepted(self, tmp_path: Path) -> None:
        inbox, outbox = _make_queues()
        nexus_dir = _make_nexus_dir(tmp_path)
        agent = _RecordingAgent(
            inbox=inbox, outbox=outbox, provider=FakeProvider(), nexus_dir=nexus_dir
        )
        safe = nexus_dir / "tasks.yaml"
        resolved = agent._require_safe_path(safe)
        assert resolved == safe.resolve()

    def test_safe_path_outside_nexus_dir_raises(self, tmp_path: Path) -> None:
        import pytest

        inbox, outbox = _make_queues()
        nexus_dir = _make_nexus_dir(tmp_path)
        agent = _RecordingAgent(
            inbox=inbox, outbox=outbox, provider=FakeProvider(), nexus_dir=nexus_dir
        )
        # A sibling path escapes nexus_dir (it's under tmp_path but not nexus_dir).
        escape = tmp_path / "secret.txt"
        with pytest.raises(AgentError, match="outside nexus_dir"):
            agent._require_safe_path(escape)


class TestPlannerReflectionContext:
    async def test_planner_includes_reflections_in_llm_prompt(
        self, tmp_path: Path
    ) -> None:
        """PlannerAgent must include recent reflection summaries in the LLM prompt."""
        from nexusforge.agents.planner import PlannerAgent
        from nexusforge.models.memory_event import MemoryEvent, MemoryKind

        nexus_dir = tmp_path / ".nexus"
        (nexus_dir / "logs").mkdir(parents=True, exist_ok=True)

        # Pre-populate reflection.log with a known summary.
        event = MemoryEvent(
            timestamp=datetime.now(UTC),
            agent="developer",
            kind=MemoryKind.REFLECTION,
            summary="NF-1 failed because tests were not run",
            issue="Missing test coverage",
            corrective_action="Run pytest before marking done",
            related_task_ids=["NF-1"],
        )
        append_yaml_doc(nexus_dir / "reflection.log", event.model_dump(mode="json"))

        provider = FakeProvider()
        inbox: asyncio.Queue[AgentMessage] = asyncio.Queue()
        outbox: asyncio.Queue[AgentMessage] = asyncio.Queue()
        agent = PlannerAgent(
            inbox=inbox, outbox=outbox, provider=provider, nexus_dir=nexus_dir
        )

        await inbox.put(TaskAssignment(task_id="NF-2"))
        await inbox.put(ShutdownSignal())
        await asyncio.wait_for(agent.run(), timeout=5.0)

        # The provider records the last prompt it received.
        last_prompt = provider.last_prompt
        assert last_prompt is not None, "FakeProvider never received a completion call"
        assert "NF-1 failed because tests were not run" in last_prompt, (
            f"Reflection summary missing from Planner prompt: {last_prompt!r}"
        )
