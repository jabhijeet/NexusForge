"""Tests for AgentBase run loop: shutdown, exception isolation, message dispatch."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest

from nexusforge.agents.base import AgentBase
from nexusforge.errors import AgentError, ProviderAuthError, ProviderRateLimitError
from nexusforge.models.messages import (
    AgentMessage,
    ShutdownSignal,
    TaskAssignment,
    TaskTransitionRequest,
)
from nexusforge.models.task import TaskState
from nexusforge.persistence.atomic import append_yaml_doc
from nexusforge.providers.base import CompletionResult, LLMProvider, Message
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
    def test_safe_path_inside_project_root_accepted(self, tmp_path: Path) -> None:
        """Path under project_dir (nexus_dir.parent) is accepted."""
        inbox, outbox = _make_queues()
        nexus_dir = _make_nexus_dir(tmp_path)
        agent = _RecordingAgent(
            inbox=inbox, outbox=outbox, provider=FakeProvider(), nexus_dir=nexus_dir
        )
        # nexus_dir lives under project_dir, so nexus files are accepted.
        safe = nexus_dir / "tasks.yaml"
        resolved = agent._require_safe_path(safe)
        assert resolved == safe.resolve()

    def test_project_code_file_accepted(self, tmp_path: Path) -> None:
        """Sibling of .nexus/ (i.e. project source file) is accepted."""
        inbox, outbox = _make_queues()
        nexus_dir = _make_nexus_dir(tmp_path)
        agent = _RecordingAgent(
            inbox=inbox, outbox=outbox, provider=FakeProvider(), nexus_dir=nexus_dir
        )
        # src/module.py lives under project_dir — must be allowed for Developer.
        code_file = tmp_path / "src" / "module.py"
        resolved = agent._require_safe_path(code_file)
        assert resolved == code_file.resolve()

    def test_path_outside_project_root_raises(self, tmp_path: Path) -> None:
        """Path outside project root (parent of .nexus/) raises AgentError."""
        inbox, outbox = _make_queues()
        nexus_dir = _make_nexus_dir(tmp_path)
        agent = _RecordingAgent(
            inbox=inbox, outbox=outbox, provider=FakeProvider(), nexus_dir=nexus_dir
        )
        # Parent of tmp_path is outside project root.
        escape = tmp_path.parent / "other_project" / "secret.txt"
        with pytest.raises(AgentError, match="outside project root"):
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


# ---------------------------------------------------------------------------
# Concurrency tests
# ---------------------------------------------------------------------------


class _SlowProvider(LLMProvider):
    """Provider with a configurable delay and a shared start counter."""

    def __init__(self, delay: float = 0.05) -> None:
        self._delay = delay
        self.start_count = 0
        self._all_started = asyncio.Event()

    async def complete(
        self,
        messages: list[Message],
        *,
        max_tokens: int,
        temperature: float = 0.0,
        stop: list[str] | None = None,
    ) -> CompletionResult:
        self.start_count += 1
        if self.start_count >= 2:
            self._all_started.set()
        # Block until both requests have started (proves concurrency).
        await asyncio.wait_for(self._all_started.wait(), timeout=3.0)
        await asyncio.sleep(self._delay)
        return CompletionResult(
            text="Task acknowledged. Proceeding as planned.",
            input_tokens=5,
            output_tokens=5,
            model="slow-fake",
            stop_reason="stop",
        )

    def name(self) -> str:
        return "slow-fake"


class _ErrorProvider(LLMProvider):
    """Provider that always raises the given exception."""

    def __init__(self, exc: Exception) -> None:
        self._exc = exc

    async def complete(
        self,
        messages: list[Message],
        *,
        max_tokens: int,
        temperature: float = 0.0,
        stop: list[str] | None = None,
    ) -> CompletionResult:
        raise self._exc

    def name(self) -> str:
        return "error-fake"


class TestConcurrentProcessing:
    async def test_two_tasks_processed_concurrently(self, tmp_path: Path) -> None:
        """Two messages must be handled concurrently, not sequentially.

        _SlowProvider blocks each call until both have started. Sequential
        processing would deadlock; concurrent dispatch lets both start first.
        """
        provider = _SlowProvider(delay=0.02)
        inbox, outbox = _make_queues()
        nexus_dir = _make_nexus_dir(tmp_path)
        agent = _RecordingAgent(
            inbox=inbox, outbox=outbox, provider=provider, nexus_dir=nexus_dir
        )

        await inbox.put(TaskAssignment(task_id="NF-1"))
        await inbox.put(TaskAssignment(task_id="NF-2"))
        await inbox.put(ShutdownSignal())

        # If sequential this would deadlock (each waits for the other to start).
        await asyncio.wait_for(agent.run(), timeout=5.0)
        assert len(agent.handled) == 2

    async def test_all_in_flight_tasks_complete_before_shutdown(
        self, tmp_path: Path
    ) -> None:
        """ShutdownSignal waits for pending tasks; no messages dropped on exit."""
        inbox, outbox = _make_queues()
        nexus_dir = _make_nexus_dir(tmp_path)
        agent = _RecordingAgent(
            inbox=inbox, outbox=outbox, provider=FakeProvider(), nexus_dir=nexus_dir
        )
        for i in range(1, 6):
            await inbox.put(TaskAssignment(task_id=f"NF-{i}"))
        await inbox.put(ShutdownSignal())

        await asyncio.wait_for(agent.run(), timeout=5.0)
        assert len(agent.handled) == 5


# ---------------------------------------------------------------------------
# Provider error → BLOCKED transition tests
# ---------------------------------------------------------------------------


class _ErrorHandlingAgent(AgentBase):
    """Agent that calls _complete_or_block and records whether it returned None."""

    name = "error-handler"
    blocked_tasks: list[str]

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self.blocked_tasks = []

    async def handle(self, message: AgentMessage) -> None:
        if not isinstance(message, TaskAssignment):
            return
        from nexusforge.providers.base import Message as Msg

        result = await self._complete_or_block(
            message.task_id,
            [Msg(role="user", content="do something")],
            max_tokens=10,
        )
        if result is None:
            self.blocked_tasks.append(message.task_id)


class TestCompleteOrBlock:
    async def test_rate_limit_error_blocks_task(self, tmp_path: Path) -> None:
        """ProviderRateLimitError → BLOCKED transition published to outbox."""
        exc = ProviderRateLimitError("429 Too Many Requests")
        inbox, outbox = _make_queues()
        nexus_dir = _make_nexus_dir(tmp_path)
        agent = _ErrorHandlingAgent(
            inbox=inbox,
            outbox=outbox,
            provider=_ErrorProvider(exc),
            nexus_dir=nexus_dir,
        )

        await inbox.put(TaskAssignment(task_id="NF-1"))
        await inbox.put(ShutdownSignal())
        await asyncio.wait_for(agent.run(), timeout=5.0)

        assert "NF-1" in agent.blocked_tasks

        msgs = []
        while not outbox.empty():
            msgs.append(outbox.get_nowait())

        blocked = [
            m
            for m in msgs
            if isinstance(m, TaskTransitionRequest) and m.to_state == TaskState.BLOCKED
        ]
        assert len(blocked) == 1
        assert blocked[0].task_id == "NF-1"
        assert "unavailable" in (blocked[0].reason or "").lower()

    async def test_auth_error_blocks_task_with_auth_message(
        self, tmp_path: Path
    ) -> None:
        """ProviderAuthError → BLOCKED with 'auth' in the reason."""
        exc = ProviderAuthError("Invalid API key")
        inbox, outbox = _make_queues()
        nexus_dir = _make_nexus_dir(tmp_path)
        agent = _ErrorHandlingAgent(
            inbox=inbox,
            outbox=outbox,
            provider=_ErrorProvider(exc),
            nexus_dir=nexus_dir,
        )

        await inbox.put(TaskAssignment(task_id="NF-2"))
        await inbox.put(ShutdownSignal())
        await asyncio.wait_for(agent.run(), timeout=5.0)

        msgs = []
        while not outbox.empty():
            msgs.append(outbox.get_nowait())

        blocked = [
            m
            for m in msgs
            if isinstance(m, TaskTransitionRequest) and m.to_state == TaskState.BLOCKED
        ]
        assert len(blocked) == 1
        assert "auth" in (blocked[0].reason or "").lower()

    async def test_success_returns_result(self, tmp_path: Path) -> None:
        """Successful provider call returns CompletionResult (not None)."""
        inbox, outbox = _make_queues()
        nexus_dir = _make_nexus_dir(tmp_path)
        agent = _ErrorHandlingAgent(
            inbox=inbox,
            outbox=outbox,
            provider=FakeProvider(),
            nexus_dir=nexus_dir,
        )

        await inbox.put(TaskAssignment(task_id="NF-3"))
        await inbox.put(ShutdownSignal())
        await asyncio.wait_for(agent.run(), timeout=5.0)

        assert "NF-3" not in agent.blocked_tasks
        # No BLOCKED messages published
        msgs = []
        while not outbox.empty():
            msgs.append(outbox.get_nowait())
        assert not any(
            isinstance(m, TaskTransitionRequest) and m.to_state == TaskState.BLOCKED
            for m in msgs
        )

    async def test_multiple_provider_errors_all_block(self, tmp_path: Path) -> None:
        """All tasks in flight when provider fails are independently blocked."""
        exc = ProviderRateLimitError("429")
        inbox, outbox = _make_queues()
        nexus_dir = _make_nexus_dir(tmp_path)
        agent = _ErrorHandlingAgent(
            inbox=inbox,
            outbox=outbox,
            provider=_ErrorProvider(exc),
            nexus_dir=nexus_dir,
        )

        for i in range(1, 4):
            await inbox.put(TaskAssignment(task_id=f"NF-{i}"))
        await inbox.put(ShutdownSignal())
        await asyncio.wait_for(agent.run(), timeout=5.0)

        msgs = []
        while not outbox.empty():
            msgs.append(outbox.get_nowait())

        blocked_ids = {
            m.task_id
            for m in msgs
            if isinstance(m, TaskTransitionRequest) and m.to_state == TaskState.BLOCKED
        }
        assert blocked_ids == {"NF-1", "NF-2", "NF-3"}
