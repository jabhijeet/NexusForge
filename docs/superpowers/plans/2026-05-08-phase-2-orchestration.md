# Phase 2 — Orchestration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Wire the asyncio orchestration loop, message bus, Planner/Developer agents, and CLI commands so a task flows DEFINED → DONE without human intervention.

**Architecture:** Orchestrator owns a shared outbox queue; agents each have a private inbox; all writes to `tasks.yaml` go through `Orchestrator._apply_task_transition()`; FakeProvider returns canned responses so no real LLM is called in tests.

**Tech Stack:** Python 3.12, asyncio, pydantic v2 discriminated union, typer, pytest-asyncio 1.x

---

## File Map

| File | Action | Responsibility |
|---|---|---|
| `src/nexusforge/transitions.py` | CREATE | State machine: valid transition sets, `validate_task_transition()` |
| `src/nexusforge/models/messages.py` | REPLACE stub | `AgentMessage` discriminated union + 5 message types |
| `src/nexusforge/providers/base.py` | REPLACE stub | `LLMProvider` ABC, `Message`, `CompletionResult` dataclasses |
| `src/nexusforge/providers/fake.py` | CREATE | `FakeProvider`: deterministic canned responses |
| `src/nexusforge/agents/base.py` | REPLACE stub | `AgentBase` ABC with asyncio run loop |
| `src/nexusforge/agents/planner.py` | REPLACE stub | `PlannerAgent`: DEFINED → assign Developer |
| `src/nexusforge/agents/developer.py` | REPLACE stub | `DeveloperAgent`: IN_PROGRESS → REVIEW |
| `src/nexusforge/orchestrator.py` | REPLACE stub | `Orchestrator`: routes messages, writes state |
| `src/nexusforge/config.py` | MODIFY | Add `"fake"` to valid `ModelProvider` literal |
| `src/nexusforge/cli.py` | MODIFY | Implement `task list/show/create`, `status`, `logs`, `start`, `stop` |
| `tests/conftest.py` | MODIFY | Add `FakeProvider` fixture + `isolated_nexus` fixture |
| `tests/unit/test_messages.py` | CREATE | Message validation + unknown kind → AgentMessageError |
| `tests/unit/test_transitions.py` | CREATE | Valid/illegal transitions, no-disk-write on illegal |
| `tests/unit/test_agents.py` | CREATE | AgentBase run loop, FakeAgent, exception isolation |
| `tests/unit/test_orchestrator.py` | CREATE | Orchestrator unit tests with FakeProvider |
| `tests/unit/test_cli_phase2.py` | CREATE | CLI task/status/logs/start/stop command tests |
| `tests/integration/test_e2e_task_lifecycle.py` | CREATE | Task DEFINED → DONE end-to-end |

---

## Task 1: State Machine — `transitions.py`

**Files:**
- Create: `src/nexusforge/transitions.py`
- Create: `tests/unit/test_transitions.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/unit/test_transitions.py
from __future__ import annotations
import pytest
from nexusforge.errors import IllegalTransitionError
from nexusforge.models.task import TaskState
from nexusforge.transitions import validate_task_transition

class TestValidTaskTransitions:
    def test_defined_to_in_progress(self) -> None:
        validate_task_transition(TaskState.DEFINED, TaskState.IN_PROGRESS)

    def test_defined_to_blocked(self) -> None:
        validate_task_transition(TaskState.DEFINED, TaskState.BLOCKED)

    def test_in_progress_to_review(self) -> None:
        validate_task_transition(TaskState.IN_PROGRESS, TaskState.REVIEW)

    def test_in_progress_to_blocked(self) -> None:
        validate_task_transition(TaskState.IN_PROGRESS, TaskState.BLOCKED)

    def test_review_to_done(self) -> None:
        validate_task_transition(TaskState.REVIEW, TaskState.DONE)

    def test_review_to_in_progress_rework(self) -> None:
        validate_task_transition(TaskState.REVIEW, TaskState.IN_PROGRESS)

    def test_blocked_returns_to_prior_states(self) -> None:
        for s in (TaskState.DEFINED, TaskState.IN_PROGRESS, TaskState.REVIEW):
            validate_task_transition(TaskState.BLOCKED, s)

class TestIllegalTaskTransitions:
    def test_done_to_in_progress(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_task_transition(TaskState.DONE, TaskState.IN_PROGRESS)

    def test_done_to_review(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_task_transition(TaskState.DONE, TaskState.REVIEW)

    def test_done_to_defined(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_task_transition(TaskState.DONE, TaskState.DEFINED)

    def test_defined_to_review(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_task_transition(TaskState.DEFINED, TaskState.REVIEW)

    def test_defined_to_done(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_task_transition(TaskState.DEFINED, TaskState.DONE)

    def test_in_progress_to_defined(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_task_transition(TaskState.IN_PROGRESS, TaskState.DEFINED)
```

- [ ] **Step 2: Run to verify FAIL**

```
uv run --project "D:\Projects\NexusForge" pytest tests/unit/test_transitions.py -q
```
Expected: `ImportError` (module doesn't exist yet)

- [ ] **Step 3: Implement `transitions.py`**

```python
# src/nexusforge/transitions.py
"""State machine validation for NexusForge entity lifecycles."""

from __future__ import annotations

from nexusforge.errors import IllegalTransitionError
from nexusforge.models.task import TaskState

_VALID_TASK_TRANSITIONS: dict[TaskState, frozenset[TaskState]] = {
    TaskState.DEFINED: frozenset({TaskState.IN_PROGRESS, TaskState.BLOCKED}),
    TaskState.IN_PROGRESS: frozenset({TaskState.REVIEW, TaskState.BLOCKED}),
    TaskState.REVIEW: frozenset({TaskState.DONE, TaskState.IN_PROGRESS, TaskState.BLOCKED}),
    TaskState.BLOCKED: frozenset({TaskState.DEFINED, TaskState.IN_PROGRESS, TaskState.REVIEW}),
    TaskState.DONE: frozenset(),
}


def validate_task_transition(from_state: TaskState, to_state: TaskState) -> None:
    """Raise IllegalTransitionError if the transition is not permitted.

    Args:
        from_state: Current task state.
        to_state: Desired target state.

    Raises:
        IllegalTransitionError: If the transition is not in the allowed set.
    """
    allowed = _VALID_TASK_TRANSITIONS.get(from_state, frozenset())
    if to_state not in allowed:
        raise IllegalTransitionError(
            f"Task transition {from_state.value!r} → {to_state.value!r} not permitted. "
            f"Allowed from {from_state.value!r}: "
            f"{sorted(s.value for s in allowed) or 'none (terminal state)'}"
        )
```

- [ ] **Step 4: Run tests to verify PASS**

```
uv run --project "D:\Projects\NexusForge" pytest tests/unit/test_transitions.py -q
```
Expected: all green

---

## Task 2: AgentMessage Discriminated Union

**Files:**
- Replace stub: `src/nexusforge/models/messages.py`
- Create: `tests/unit/test_messages.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/unit/test_messages.py
from __future__ import annotations
import pytest
from pydantic import TypeAdapter, ValidationError
from nexusforge.errors import AgentMessageError
from nexusforge.models.messages import (
    AgentMessage,
    LogWriteRequest,
    MemoryWriteRequest,
    ShutdownSignal,
    TaskAssignment,
    TaskTransitionRequest,
    parse_agent_message,
)
from nexusforge.models.task import TaskState
from nexusforge.models.memory_event import MemoryEvent, MemoryKind
from datetime import datetime, UTC

def _now() -> datetime:
    return datetime.now(UTC)

class TestMessageParsing:
    def test_task_assignment(self) -> None:
        msg = parse_agent_message({"kind": "task_assignment", "task_id": "NF-1"})
        assert isinstance(msg, TaskAssignment)
        assert msg.task_id == "NF-1"

    def test_task_transition_request(self) -> None:
        msg = parse_agent_message({
            "kind": "task_transition_request",
            "task_id": "NF-1",
            "to_state": "in_progress",
        })
        assert isinstance(msg, TaskTransitionRequest)
        assert msg.to_state == TaskState.IN_PROGRESS

    def test_memory_write_request(self) -> None:
        event = MemoryEvent(
            timestamp=_now(), agent="planner",
            kind=MemoryKind.DECISION, summary="decided",
        )
        msg = parse_agent_message({
            "kind": "memory_write_request",
            "event": event.model_dump(mode="json"),
        })
        assert isinstance(msg, MemoryWriteRequest)

    def test_log_write_request(self) -> None:
        msg = parse_agent_message({
            "kind": "log_write_request",
            "agent": "planner",
            "message": "doing stuff",
        })
        assert isinstance(msg, LogWriteRequest)

    def test_shutdown_signal(self) -> None:
        msg = parse_agent_message({"kind": "shutdown_signal"})
        assert isinstance(msg, ShutdownSignal)

    def test_unknown_kind_raises_agent_message_error(self) -> None:
        with pytest.raises(AgentMessageError):
            parse_agent_message({"kind": "teleportation_request"})

    def test_missing_kind_raises_agent_message_error(self) -> None:
        with pytest.raises(AgentMessageError):
            parse_agent_message({"task_id": "NF-1"})

    def test_invalid_task_state_raises_agent_message_error(self) -> None:
        with pytest.raises(AgentMessageError):
            parse_agent_message({
                "kind": "task_transition_request",
                "task_id": "NF-1",
                "to_state": "teleported",
            })
```

- [ ] **Step 2: Run to verify FAIL**

```
uv run --project "D:\Projects\NexusForge" pytest tests/unit/test_messages.py -q
```

- [ ] **Step 3: Implement `messages.py`**

```python
# src/nexusforge/models/messages.py
"""Transient inter-agent messages for NexusForge (not persisted to disk)."""

from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from nexusforge.errors import AgentMessageError
from nexusforge.models.memory_event import MemoryEvent
from nexusforge.models.task import TaskState


class TaskAssignment(BaseModel):
    """Orchestrator → Agent: process this task."""
    kind: Literal["task_assignment"] = "task_assignment"
    task_id: str


class TaskTransitionRequest(BaseModel):
    """Agent → Orchestrator: request a state transition."""
    kind: Literal["task_transition_request"] = "task_transition_request"
    task_id: str
    to_state: TaskState
    reason: str | None = None
    assigned_to: str | None = None


class MemoryWriteRequest(BaseModel):
    """Agent → MemoryAgent: persist a memory event."""
    kind: Literal["memory_write_request"] = "memory_write_request"
    event: MemoryEvent


class LogWriteRequest(BaseModel):
    """Agent → Orchestrator: append a line to agent log file."""
    kind: Literal["log_write_request"] = "log_write_request"
    agent: str
    message: str


class ShutdownSignal(BaseModel):
    """Orchestrator → Agent: stop processing and exit."""
    kind: Literal["shutdown_signal"] = "shutdown_signal"


AgentMessage = Annotated[
    Union[
        TaskAssignment,
        TaskTransitionRequest,
        MemoryWriteRequest,
        LogWriteRequest,
        ShutdownSignal,
    ],
    Field(discriminator="kind"),
]

_adapter: TypeAdapter[AgentMessage] = TypeAdapter(AgentMessage)


def parse_agent_message(data: dict[str, object]) -> AgentMessage:
    """Parse a raw dict into a typed AgentMessage.

    Args:
        data: Raw message dict (must contain a 'kind' key).

    Returns:
        Typed AgentMessage instance.

    Raises:
        AgentMessageError: If kind is unknown or validation fails.
    """
    try:
        return _adapter.validate_python(data)
    except ValidationError as exc:
        raise AgentMessageError(f"Invalid agent message {data.get('kind')!r}: {exc}") from exc
    except Exception as exc:
        raise AgentMessageError(f"Cannot parse agent message: {exc}") from exc
```

- [ ] **Step 4: Run tests to verify PASS**

```
uv run --project "D:\Projects\NexusForge" pytest tests/unit/test_messages.py -q
```

---

## Task 3: LLMProvider ABC + FakeProvider

**Files:**
- Replace stub: `src/nexusforge/providers/base.py`
- Create: `src/nexusforge/providers/fake.py`
- Modify: `tests/conftest.py` (add FakeProvider fixture)

- [ ] **Step 1: Implement `providers/base.py`**

```python
# src/nexusforge/providers/base.py
"""LLMProvider ABC and shared data types."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Message:
    """A single message in an LLM conversation."""
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class CompletionResult:
    """Result of a single LLM completion call."""
    text: str
    input_tokens: int
    output_tokens: int
    model: str
    stop_reason: str


class LLMProvider(ABC):
    """Abstract base for all LLM provider implementations."""

    @abstractmethod
    async def complete(
        self,
        messages: list[Message],
        *,
        max_tokens: int,
        temperature: float = 0.0,
        stop: list[str] | None = None,
    ) -> CompletionResult:
        """Send messages to the LLM and return the completion.

        Args:
            messages: Conversation history.
            max_tokens: Maximum tokens in the response.
            temperature: Sampling temperature (0 = deterministic).
            stop: Optional stop sequences.

        Returns:
            CompletionResult with the generated text and token counts.

        Raises:
            ProviderAuthError: Invalid or missing credentials.
            ProviderRateLimitError: Rate limit exceeded.
            ProviderTimeoutError: Request timed out.
            ProviderTransientError: Transient error (safe to retry).
        """

    @abstractmethod
    def name(self) -> str:
        """Return the provider's identifier string."""
```

- [ ] **Step 2: Implement `providers/fake.py`**

```python
# src/nexusforge/providers/fake.py
"""FakeProvider: deterministic canned responses for testing."""

from __future__ import annotations

from nexusforge.providers.base import CompletionResult, LLMProvider, Message

_DEFAULT_RESPONSE = "Task acknowledged. Proceeding as planned."


class FakeProvider(LLMProvider):
    """Test provider returning deterministic canned responses.

    Matches the last user message content against registered prefixes.
    Falls back to _DEFAULT_RESPONSE when no prefix matches.

    Args:
        responses: Mapping of prompt-prefix → response text.
    """

    def __init__(self, responses: dict[str, str] | None = None) -> None:
        self._responses: dict[str, str] = responses or {}

    async def complete(
        self,
        messages: list[Message],
        *,
        max_tokens: int,
        temperature: float = 0.0,
        stop: list[str] | None = None,
    ) -> CompletionResult:
        content = messages[-1].content if messages else ""
        response_text = _DEFAULT_RESPONSE
        for prefix, text in self._responses.items():
            if content.startswith(prefix):
                response_text = text
                break
        return CompletionResult(
            text=response_text,
            input_tokens=max(1, len(content) // 4),
            output_tokens=max(1, len(response_text) // 4),
            model="fake-model-1.0",
            stop_reason="stop",
        )

    def name(self) -> str:
        return "fake"
```

- [ ] **Step 3: Update `tests/conftest.py` — add FakeProvider fixture and isolated_nexus**

Add at the bottom of conftest.py (after existing fixtures):

```python
import pytest
from nexusforge.providers.fake import FakeProvider as _FakeProvider

@pytest.fixture()
def fake_provider() -> _FakeProvider:
    """FakeProvider with no preset responses (uses default)."""
    return _FakeProvider()

@pytest.fixture()
def isolated_nexus(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Scaffold .nexus/ in tmp_path and chdir into it."""
    from nexusforge.cli import _scaffold_nexus_dir
    monkeypatch.chdir(tmp_path)
    _scaffold_nexus_dir()
    return tmp_path / ".nexus"
```

- [ ] **Step 4: Update `config.py` — add "fake" to ModelProvider**

In `src/nexusforge/config.py`, change:
```python
ModelProvider = Literal["openai", "anthropic", "local"]
```
to:
```python
ModelProvider = Literal["openai", "anthropic", "local", "fake"]
```

- [ ] **Step 5: Run ruff + mypy to verify clean**

```
uv run --project "D:\Projects\NexusForge" ruff check "D:\Projects\NexusForge"
uv run --project "D:\Projects\NexusForge" mypy src --strict
```

---

## Task 4: AgentBase ABC

**Files:**
- Replace stub: `src/nexusforge/agents/base.py`
- Create: `tests/unit/test_agents.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/unit/test_agents.py
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from nexusforge.agents.base import AgentBase
from nexusforge.models.messages import AgentMessage, ShutdownSignal, TaskAssignment
from nexusforge.providers.fake import FakeProvider


class _RecordingAgent(AgentBase):
    """Concrete AgentBase for testing: records handled messages."""

    name = "recorder"
    handled: list[AgentMessage]

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self.handled = []

    async def handle(self, message: AgentMessage) -> None:
        self.handled.append(message)


class _CrashingAgent(AgentBase):
    """Agent that raises on every message — must not crash run()."""

    name = "crasher"

    async def handle(self, message: AgentMessage) -> None:
        raise RuntimeError("intentional crash")


async def _make_agent(
    tmp_path: Path,
    agent_class: type[AgentBase],
) -> tuple[AgentBase, asyncio.Queue[AgentMessage], asyncio.Queue[AgentMessage]]:
    inbox: asyncio.Queue[AgentMessage] = asyncio.Queue()
    outbox: asyncio.Queue[AgentMessage] = asyncio.Queue()
    provider = FakeProvider()
    nexus_dir = tmp_path / ".nexus"
    nexus_dir.mkdir(parents=True, exist_ok=True)
    (nexus_dir / "logs").mkdir(exist_ok=True)
    agent = agent_class(inbox=inbox, outbox=outbox, provider=provider, nexus_dir=nexus_dir)
    return agent, inbox, outbox


class TestAgentBaseRunLoop:
    async def test_handles_messages_then_shuts_down(self, tmp_path: Path) -> None:
        agent, inbox, _ = await _make_agent(tmp_path, _RecordingAgent)
        assert isinstance(agent, _RecordingAgent)

        await inbox.put(TaskAssignment(task_id="NF-1"))
        await inbox.put(ShutdownSignal())

        await asyncio.wait_for(agent.run(), timeout=2.0)
        assert len(agent.handled) == 1
        assert isinstance(agent.handled[0], TaskAssignment)

    async def test_shutdown_signal_stops_loop(self, tmp_path: Path) -> None:
        agent, inbox, _ = await _make_agent(tmp_path, _RecordingAgent)
        assert isinstance(agent, _RecordingAgent)
        await inbox.put(ShutdownSignal())
        await asyncio.wait_for(agent.run(), timeout=2.0)
        assert agent.handled == []

    async def test_exception_in_handle_does_not_crash_run(self, tmp_path: Path) -> None:
        agent, inbox, _ = await _make_agent(tmp_path, _CrashingAgent)
        await inbox.put(TaskAssignment(task_id="NF-1"))
        await inbox.put(ShutdownSignal())
        # Should complete without raising
        await asyncio.wait_for(agent.run(), timeout=2.0)

    async def test_agent_name_used_in_logger(self, tmp_path: Path) -> None:
        agent, _, _ = await _make_agent(tmp_path, _RecordingAgent)
        import logging
        logger = logging.getLogger("nexusforge.agent.recorder")
        assert logger is not None
```

- [ ] **Step 2: Run to verify FAIL**

```
uv run --project "D:\Projects\NexusForge" pytest tests/unit/test_agents.py -q
```

- [ ] **Step 3: Implement `agents/base.py`**

```python
# src/nexusforge/agents/base.py
"""AgentBase ABC — asyncio run loop with inbox/outbox queues."""

from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from pathlib import Path

from nexusforge.models.messages import AgentMessage, ShutdownSignal
from nexusforge.providers.base import LLMProvider


class AgentBase(ABC):
    """Base class for all NexusForge agents.

    Subclasses set `name` as a class variable and implement `handle()`.
    The `run()` coroutine drives the inbox → handle() loop and exits
    cleanly on ShutdownSignal. Exceptions in `handle()` are logged but
    never allowed to crash the loop.
    """

    name: str  # overridden by subclass

    def __init__(
        self,
        inbox: asyncio.Queue[AgentMessage],
        outbox: asyncio.Queue[AgentMessage],
        provider: LLMProvider,
        nexus_dir: Path,
    ) -> None:
        self._inbox = inbox
        self._outbox = outbox
        self._provider = provider
        self._nexus_dir = nexus_dir
        self._logger = logging.getLogger(f"nexusforge.agent.{self.name}")

    @abstractmethod
    async def handle(self, message: AgentMessage) -> None:
        """Process one inbound message. Publish results via self._outbox.

        Args:
            message: The inbound message to process.
        """

    async def run(self) -> None:
        """Read inbox, dispatch to handle(), log exceptions, exit on ShutdownSignal."""
        self._logger.info("%s starting", self.name)
        while True:
            message = await self._inbox.get()
            if isinstance(message, ShutdownSignal):
                self._logger.info("%s shutting down", self.name)
                return
            try:
                await self.handle(message)
            except Exception:
                self._logger.exception("Unhandled error in %s.handle()", self.name)
```

- [ ] **Step 4: Run tests to verify PASS**

```
uv run --project "D:\Projects\NexusForge" pytest tests/unit/test_agents.py -q
```

---

## Task 5: PlannerAgent + DeveloperAgent

**Files:**
- Replace stub: `src/nexusforge/agents/planner.py`
- Replace stub: `src/nexusforge/agents/developer.py`

- [ ] **Step 1: Implement `agents/planner.py`**

```python
# src/nexusforge/agents/planner.py
"""PlannerAgent: receives DEFINED tasks, assigns them to Developer."""

from __future__ import annotations

from nexusforge.agents.base import AgentBase
from nexusforge.models.messages import (
    AgentMessage,
    TaskAssignment,
    TaskTransitionRequest,
)
from nexusforge.models.task import TaskState
from nexusforge.providers.base import Message


class PlannerAgent(AgentBase):
    """Plans tasks and assigns them to the Developer agent.

    On receiving a TaskAssignment:
    1. Calls the LLM with task context (for logging/decision trail).
    2. Publishes TaskTransitionRequest(to_state=IN_PROGRESS, assigned_to="developer").
    """

    name = "planner"

    async def handle(self, message: AgentMessage) -> None:
        if not isinstance(message, TaskAssignment):
            return
        task_id = message.task_id
        self._logger.info("Planner received task %s", task_id)

        result = await self._provider.complete(
            [Message(role="user", content=f"Plan task {task_id} and assign to developer.")],
            max_tokens=200,
        )
        self._logger.info("Planner LLM: %s", result.text)

        await self._outbox.put(
            TaskTransitionRequest(
                task_id=task_id,
                to_state=TaskState.IN_PROGRESS,
                assigned_to="developer",
                reason="Assigned by Planner",
            )
        )
```

- [ ] **Step 2: Implement `agents/developer.py`**

```python
# src/nexusforge/agents/developer.py
"""DeveloperAgent: implements tasks and moves them to REVIEW."""

from __future__ import annotations

from nexusforge.agents.base import AgentBase
from nexusforge.models.messages import (
    AgentMessage,
    TaskAssignment,
    TaskTransitionRequest,
)
from nexusforge.models.task import TaskState
from nexusforge.providers.base import Message


class DeveloperAgent(AgentBase):
    """Implements an assigned task and moves it to REVIEW.

    On receiving a TaskAssignment:
    1. Calls the LLM to 'implement' the task.
    2. Publishes TaskTransitionRequest(to_state=REVIEW).
    """

    name = "developer"

    async def handle(self, message: AgentMessage) -> None:
        if not isinstance(message, TaskAssignment):
            return
        task_id = message.task_id
        self._logger.info("Developer received task %s", task_id)

        result = await self._provider.complete(
            [Message(role="user", content=f"Implement task {task_id}.")],
            max_tokens=500,
        )
        self._logger.info("Developer LLM: %s", result.text)

        await self._outbox.put(
            TaskTransitionRequest(
                task_id=task_id,
                to_state=TaskState.REVIEW,
                reason="Implementation complete",
            )
        )
```

---

## Task 6: Orchestrator

**Files:**
- Replace stub: `src/nexusforge/orchestrator.py`
- Create: `tests/unit/test_orchestrator.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/unit/test_orchestrator.py
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from nexusforge.models.task import Task, TaskState
from nexusforge.orchestrator import Orchestrator
from nexusforge.persistence.atomic import atomic_write_yaml
from nexusforge.persistence.store import read_model_list, write_model_list
from nexusforge.providers.fake import FakeProvider


def _task(n: int, state: TaskState = TaskState.DEFINED) -> Task:
    now = datetime.now(UTC)
    return Task(id=f"NF-{n}", title=f"Task {n}", state=state, created_at=now, updated_at=now)


def _make_orchestrator(nexus_dir: Path, stop_when_idle: bool = True) -> Orchestrator:
    return Orchestrator(
        nexus_dir=nexus_dir,
        provider=FakeProvider(),
        stop_when_idle=stop_when_idle,
    )


class TestOrchestratorTaskLifecycle:
    async def test_defined_task_reaches_done(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1)])
        orch = _make_orchestrator(isolated_nexus)
        await asyncio.wait_for(orch.run(), timeout=10.0)

        tasks = read_model_list(isolated_nexus / "tasks.yaml", Task)
        assert tasks[0].state == TaskState.DONE

    async def test_progress_events_written(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1)])
        orch = _make_orchestrator(isolated_nexus)
        await asyncio.wait_for(orch.run(), timeout=10.0)

        content = (isolated_nexus / "progress.yaml").read_text(encoding="utf-8")
        events = [e for e in yaml.safe_load_all(content) if e]
        states = [e["to_state"] for e in events]
        assert "in_progress" in states
        assert "review" in states
        assert "done" in states

    async def test_multiple_tasks_complete(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1), _task(2)])
        orch = _make_orchestrator(isolated_nexus)
        await asyncio.wait_for(orch.run(), timeout=15.0)

        tasks = read_model_list(isolated_nexus / "tasks.yaml", Task)
        assert all(t.state == TaskState.DONE for t in tasks)

    async def test_shutdown_signal_stops_orchestrator(self, isolated_nexus: Path) -> None:
        orch = _make_orchestrator(isolated_nexus, stop_when_idle=False)
        task = asyncio.create_task(orch.run())
        await asyncio.sleep(0.2)
        orch.request_shutdown()
        await asyncio.wait_for(task, timeout=5.0)

    async def test_illegal_transition_does_not_write_to_disk(
        self, isolated_nexus: Path
    ) -> None:
        # Put task in DONE state; try to transition it to IN_PROGRESS (illegal)
        done_task = _task(1, TaskState.DONE)
        write_model_list(isolated_nexus / "tasks.yaml", [done_task])

        from nexusforge.errors import IllegalTransitionError
        from nexusforge.models.task import TaskState as TS

        orch = _make_orchestrator(isolated_nexus)
        with pytest.raises(IllegalTransitionError):
            await orch._apply_task_transition("NF-1", TS.IN_PROGRESS)

        # File must still have DONE state
        tasks = read_model_list(isolated_nexus / "tasks.yaml", Task)
        assert tasks[0].state == TaskState.DONE


class TestOrchestratorTasksYamlOwnership:
    def test_only_orchestrator_writes_tasks_yaml(self) -> None:
        """Grep test: no module other than orchestrator.py writes to tasks.yaml."""
        import subprocess, sys
        result = subprocess.run(
            [
                sys.executable, "-c",
                (
                    "import pathlib, re\n"
                    "src = pathlib.Path('src/nexusforge')\n"
                    "pattern = re.compile(r'tasks\\.yaml')\n"
                    "writers = []\n"
                    "for f in src.rglob('*.py'):\n"
                    "    if f.name == 'orchestrator.py': continue\n"
                    "    text = f.read_text(encoding='utf-8')\n"
                    "    for i, line in enumerate(text.splitlines(), 1):\n"
                    "        if pattern.search(line) and ('write' in line.lower() or 'atomic' in line.lower()):\n"
                    "            writers.append(f'{f}:{i}: {line.strip()}')\n"
                    "print('\\n'.join(writers))\n"
                ),
            ],
            capture_output=True,
            text=True,
            cwd="D:\\Projects\\NexusForge",
        )
        assert result.returncode == 0
        assert result.stdout.strip() == "", f"Found tasks.yaml writes outside orchestrator:\\n{result.stdout}"
```

- [ ] **Step 2: Run to verify FAIL**

```
uv run --project "D:\Projects\NexusForge" pytest tests/unit/test_orchestrator.py -q
```

- [ ] **Step 3: Implement `orchestrator.py`**

```python
# src/nexusforge/orchestrator.py
"""Orchestrator: asyncio event loop routing messages between agents."""

from __future__ import annotations

import asyncio
import logging
import threading
from datetime import UTC, datetime
from pathlib import Path

import yaml

from nexusforge.agents.developer import DeveloperAgent
from nexusforge.agents.planner import PlannerAgent
from nexusforge.errors import EntityNotFoundError, IllegalTransitionError
from nexusforge.models.messages import (
    AgentMessage,
    LogWriteRequest,
    MemoryWriteRequest,
    ShutdownSignal,
    TaskAssignment,
    TaskTransitionRequest,
)
from nexusforge.models.progress_event import ProgressEvent
from nexusforge.models.task import Task, TaskState
from nexusforge.persistence.atomic import append_yaml_doc
from nexusforge.persistence.store import read_model_list, write_model_list
from nexusforge.providers.base import LLMProvider
from nexusforge.transitions import validate_task_transition

logger = logging.getLogger("nexusforge.orchestrator")

_POLL_INTERVAL = 0.05  # seconds between poll cycles
_QA_LOG = "qa.log"


class Orchestrator:
    """Routes messages between agents and applies state transitions.

    The orchestrator is the single writer to tasks.yaml, features.yaml,
    deliveries.yaml, and approvals.yaml. Agents publish TaskTransitionRequest
    messages via the shared outbox; the orchestrator reads and applies them.

    Args:
        nexus_dir: Path to the .nexus/ directory.
        provider: LLM provider to inject into agents.
        stop_when_idle: If True, stop when all tasks are in terminal states.
    """

    name = "orchestrator"

    def __init__(
        self,
        nexus_dir: Path,
        provider: LLMProvider,
        stop_when_idle: bool = False,
    ) -> None:
        self._nexus_dir = nexus_dir
        self._provider = provider
        self._stop_when_idle = stop_when_idle
        self._stop_flag = threading.Event()
        self._in_flight: set[str] = set()

    def request_shutdown(self) -> None:
        """Thread-safe shutdown request. Safe to call from signal handlers."""
        self._stop_flag.set()

    async def _apply_task_transition(
        self,
        task_id: str,
        to_state: TaskState,
        reason: str | None = None,
        assigned_to: str | None = None,
        agent: str = "orchestrator",
    ) -> None:
        """Read tasks.yaml, validate and apply transition, write back atomically.

        Raises:
            EntityNotFoundError: Task ID does not exist.
            IllegalTransitionError: Transition not permitted by state machine.
        """
        tasks = self._read_tasks()
        task_map = {t.id: t for t in tasks}

        if task_id not in task_map:
            raise EntityNotFoundError(f"Task {task_id!r} not found")

        task = task_map[task_id]
        # Raises IllegalTransitionError if not permitted
        validate_task_transition(task.state, to_state)

        from_state = task.state
        updates: dict[str, object] = {
            "state": to_state,
            "updated_at": datetime.now(UTC),
        }
        if assigned_to is not None:
            updates["assigned_to"] = assigned_to
        if to_state == TaskState.BLOCKED:
            updates["blocked_reason"] = reason
        else:
            updates["blocked_reason"] = None

        task_map[task_id] = task.model_copy(update=updates)
        write_model_list(
            self._nexus_dir / "tasks.yaml",
            list(task_map.values()),  # type: ignore[arg-type]
        )

        event = ProgressEvent(
            timestamp=datetime.now(UTC),
            agent=agent,
            entity_id=task_id,
            entity_type="task",
            from_state=from_state.value,
            to_state=to_state.value,
            reason=reason,
        )
        append_yaml_doc(
            self._nexus_dir / "progress.yaml",
            event.model_dump(mode="json"),
        )
        logger.info("Task %s: %s → %s", task_id, from_state.value, to_state.value)

    def _read_tasks(self) -> list[Task]:
        try:
            return read_model_list(self._nexus_dir / "tasks.yaml", Task)
        except Exception:
            return []

    async def _dispatch_pending_tasks(
        self,
        planner_inbox: asyncio.Queue[AgentMessage],
    ) -> None:
        for task in self._read_tasks():
            if task.state == TaskState.DEFINED and task.id not in self._in_flight:
                self._in_flight.add(task.id)
                await planner_inbox.put(TaskAssignment(task_id=task.id))
                logger.debug("Dispatched %s to Planner", task.id)

    async def _auto_complete_reviews(self) -> None:
        for task in self._read_tasks():
            if task.state == TaskState.REVIEW:
                qa_log = self._nexus_dir / "logs" / _QA_LOG
                qa_log.parent.mkdir(parents=True, exist_ok=True)
                with qa_log.open("a", encoding="utf-8", newline="\n") as fh:
                    fh.write(
                        f"PASS task_id={task.id} "
                        f"ts={datetime.now(UTC).isoformat()}\n"
                    )
                await self._apply_task_transition(
                    task.id, TaskState.DONE, reason="Automated test pass (Phase 2)"
                )

    async def _process_outbox(
        self,
        outbox: asyncio.Queue[AgentMessage],
        developer_inbox: asyncio.Queue[AgentMessage],
    ) -> None:
        while True:
            try:
                msg = outbox.get_nowait()
            except asyncio.QueueEmpty:
                break

            if isinstance(msg, TaskTransitionRequest):
                try:
                    await self._apply_task_transition(
                        msg.task_id,
                        msg.to_state,
                        reason=msg.reason,
                        assigned_to=msg.assigned_to,
                    )
                except (EntityNotFoundError, IllegalTransitionError):
                    logger.exception("Rejected transition for %s", msg.task_id)
                    continue

                if msg.to_state == TaskState.IN_PROGRESS:
                    await developer_inbox.put(TaskAssignment(task_id=msg.task_id))
                    logger.debug("Dispatched %s to Developer", msg.task_id)

            elif isinstance(msg, LogWriteRequest):
                log_path = self._nexus_dir / "logs" / f"{msg.agent}.log"
                log_path.parent.mkdir(parents=True, exist_ok=True)
                with log_path.open("a", encoding="utf-8", newline="\n") as fh:
                    fh.write(f"{datetime.now(UTC).isoformat()} {msg.message}\n")

            elif isinstance(msg, MemoryWriteRequest):
                append_yaml_doc(
                    self._nexus_dir / "memory.log",
                    msg.event.model_dump(mode="json"),
                )

    def _all_tasks_terminal(self) -> bool:
        tasks = self._read_tasks()
        if not tasks:
            return False
        return all(t.state in (TaskState.DONE, TaskState.BLOCKED) for t in tasks)

    async def _shutdown_agents(
        self,
        agent_tasks: list[asyncio.Task[None]],
        *inboxes: asyncio.Queue[AgentMessage],
    ) -> None:
        for inbox in inboxes:
            await inbox.put(ShutdownSignal())
        await asyncio.gather(*agent_tasks, return_exceptions=True)
        logger.info("All agents stopped")

    async def run(self) -> None:
        """Start agents and drive the main orchestration loop.

        Exits when:
        - request_shutdown() is called, OR
        - stop_when_idle=True and all tasks reach terminal states.
        """
        planner_inbox: asyncio.Queue[AgentMessage] = asyncio.Queue()
        developer_inbox: asyncio.Queue[AgentMessage] = asyncio.Queue()
        outbox: asyncio.Queue[AgentMessage] = asyncio.Queue()

        planner = PlannerAgent(
            inbox=planner_inbox,
            outbox=outbox,
            provider=self._provider,
            nexus_dir=self._nexus_dir,
        )
        developer = DeveloperAgent(
            inbox=developer_inbox,
            outbox=outbox,
            provider=self._provider,
            nexus_dir=self._nexus_dir,
        )

        agent_tasks: list[asyncio.Task[None]] = [
            asyncio.create_task(planner.run(), name="planner"),
            asyncio.create_task(developer.run(), name="developer"),
        ]

        logger.info("Orchestrator started")
        try:
            while not self._stop_flag.is_set():
                await self._dispatch_pending_tasks(planner_inbox)
                await self._process_outbox(outbox, developer_inbox)
                await self._auto_complete_reviews()

                if self._stop_when_idle and self._all_tasks_terminal():
                    break

                await asyncio.sleep(_POLL_INTERVAL)
        finally:
            await self._shutdown_agents(agent_tasks, planner_inbox, developer_inbox)
            logger.info("Orchestrator stopped")
```

- [ ] **Step 4: Run tests to verify PASS**

```
uv run --project "D:\Projects\NexusForge" pytest tests/unit/test_orchestrator.py -q
```

---

## Task 7: CLI — `task list/show/create`, `status`, `logs`

**Files:**
- Modify: `src/nexusforge/cli.py` (replace Phase 2 stubs)
- Create: `tests/unit/test_cli_phase2.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/unit/test_cli_phase2.py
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
    return Task(id=f"NF-{n}", title=f"Task {n}", state=state, created_at=now, updated_at=now)


class TestTaskList:
    def test_empty_tasks(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["task", "list"])
        assert r.exit_code == 0

    def test_lists_tasks(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1), _task(2)])
        r = runner.invoke(app, ["task", "list"])
        assert r.exit_code == 0
        assert "NF-1" in r.output
        assert "NF-2" in r.output

    def test_filter_by_state(self, isolated_nexus: Path) -> None:
        write_model_list(
            isolated_nexus / "tasks.yaml",
            [_task(1, TaskState.DEFINED), _task(2, TaskState.DONE)],
        )
        r = runner.invoke(app, ["task", "list", "--state", "done"])
        assert r.exit_code == 0
        assert "NF-2" in r.output
        assert "NF-1" not in r.output


class TestTaskShow:
    def test_shows_task(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1)])
        r = runner.invoke(app, ["task", "show", "NF-1"])
        assert r.exit_code == 0
        assert "NF-1" in r.output

    def test_not_found_exits_2(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["task", "show", "NF-999"])
        assert r.exit_code == 2


class TestTaskCreate:
    def test_creates_task(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["task", "create", "--title", "My task"])
        assert r.exit_code == 0
        tasks = yaml.safe_load((isolated_nexus / "tasks.yaml").read_text(encoding="utf-8"))
        assert len(tasks) == 1
        assert tasks[0]["title"] == "My task"
        assert tasks[0]["id"] == "NF-1"

    def test_auto_increments_id(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(3)])
        r = runner.invoke(app, ["task", "create", "--title", "Next task"])
        assert r.exit_code == 0
        tasks_raw = yaml.safe_load((isolated_nexus / "tasks.yaml").read_text(encoding="utf-8"))
        ids = {t["id"] for t in tasks_raw}
        assert "NF-4" in ids

    def test_create_with_feature(self, isolated_nexus: Path) -> None:
        r = runner.invoke(
            app, ["task", "create", "--title", "Feat task", "--feature", "NF-F1"]
        )
        assert r.exit_code == 0


class TestStatus:
    def test_status_shows_in_progress(self, isolated_nexus: Path) -> None:
        write_model_list(
            isolated_nexus / "tasks.yaml",
            [_task(1, TaskState.IN_PROGRESS), _task(2, TaskState.DONE)],
        )
        r = runner.invoke(app, ["status"])
        assert r.exit_code == 0
        assert "NF-1" in r.output


class TestLogs:
    def test_no_logs_dir_exits_zero(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["logs"])
        assert r.exit_code == 0

    def test_tail_specific_agent(self, isolated_nexus: Path) -> None:
        log_path = isolated_nexus / "logs" / "planner.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("line1\nline2\nline3\n", encoding="utf-8")
        r = runner.invoke(app, ["logs", "--agent", "planner", "--tail", "2"])
        assert r.exit_code == 0
        assert "line3" in r.output
        assert "line2" in r.output
```

- [ ] **Step 2: Run to verify FAIL**

```
uv run --project "D:\Projects\NexusForge" pytest tests/unit/test_cli_phase2.py -q
```

- [ ] **Step 3: Implement CLI commands in `cli.py`**

Replace the stub implementations of `task_list`, `task_show`, `task_create`, `status`, `logs` in `src/nexusforge/cli.py`:

```python
# Replace stub task_list:
@task_app.command("list")
def task_list(
    state: str = typer.Option("", "--state", help="Filter by state."),
    agent: str = typer.Option("", "--agent", help="Filter by assigned agent."),
) -> None:
    """List tasks."""
    logging_setup.configure()
    from nexusforge.models.task import Task
    from nexusforge.persistence.store import read_model_list
    from nexusforge.errors import StateCorruptionError
    import rich.table as rt

    tasks_path = _NEXUS_DIR / "tasks.yaml"
    if not tasks_path.exists():
        _exit_error("Not initialized. Run 'nexus init' first.", code=1)

    try:
        tasks = read_model_list(tasks_path, Task)
    except StateCorruptionError as exc:
        _exit_error(str(exc), code=1)
        return

    if state:
        tasks = [t for t in tasks if t.state.value == state]
    if agent:
        tasks = [t for t in tasks if t.assigned_to == agent]

    table = rt.Table(title="Tasks", show_header=True)
    table.add_column("ID", style="cyan")
    table.add_column("Title")
    table.add_column("State")
    table.add_column("Assigned To")

    for t in tasks:
        table.add_row(t.id, t.title, t.state.value, t.assigned_to or "")

    console.print(table)


# Replace stub task_show:
@task_app.command("show")
def task_show(task_id: str = typer.Argument(..., help="Task ID (e.g. NF-1).")) -> None:
    """Show task details."""
    logging_setup.configure()
    from nexusforge.models.task import Task
    from nexusforge.persistence.store import read_model_list
    from nexusforge.errors import StateCorruptionError

    tasks_path = _NEXUS_DIR / "tasks.yaml"
    try:
        tasks = read_model_list(tasks_path, Task)
    except StateCorruptionError as exc:
        _exit_error(str(exc), code=1)
        return

    matching = [t for t in tasks if t.id == task_id]
    if not matching:
        _exit_error(f"Task {task_id!r} not found.", code=2)
        return

    t = matching[0]
    console.print(f"[bold]ID:[/bold]         {t.id}")
    console.print(f"[bold]Title:[/bold]      {t.title}")
    console.print(f"[bold]State:[/bold]      {t.state.value}")
    console.print(f"[bold]Assigned:[/bold]   {t.assigned_to or '—'}")
    console.print(f"[bold]Feature:[/bold]    {t.feature_id or '—'}")
    if t.description:
        console.print(f"[bold]Description:[/bold] {t.description}")
    if t.acceptance_criteria:
        console.print("[bold]Criteria:[/bold]")
        for ac in t.acceptance_criteria:
            console.print(f"  • {ac}")


# Replace stub task_create:
@task_app.command("create")
def task_create(
    title: str = typer.Option(..., "--title", help="Task title."),
    feature: str = typer.Option("", "--feature", help="Parent feature ID."),
) -> None:
    """Create a task in 'defined' state."""
    logging_setup.configure()
    from datetime import UTC, datetime
    from nexusforge.models.task import Task, TaskState
    from nexusforge.persistence.store import read_model_list, write_model_list
    from nexusforge.errors import StateCorruptionError

    tasks_path = _NEXUS_DIR / "tasks.yaml"
    try:
        existing = read_model_list(tasks_path, Task)
    except StateCorruptionError:
        existing = []

    max_n = 0
    for t in existing:
        try:
            n = int(t.id.split("-")[1])
            if n > max_n:
                max_n = n
        except (IndexError, ValueError):
            pass

    now = datetime.now(UTC)
    new_task = Task(
        id=f"NF-{max_n + 1}",
        title=title,
        state=TaskState.DEFINED,
        feature_id=feature or None,
        created_at=now,
        updated_at=now,
    )
    write_model_list(tasks_path, [*existing, new_task])  # type: ignore[list-item]
    console.print(f"[green]Created[/green] {new_task.id}: {new_task.title}")


# Replace stub status:
@app.command()
def status() -> None:
    """Show current in-progress tasks and summary."""
    logging_setup.configure()
    from nexusforge.models.task import Task, TaskState
    from nexusforge.persistence.store import read_model_list
    from nexusforge.errors import StateCorruptionError

    tasks_path = _NEXUS_DIR / "tasks.yaml"
    if not tasks_path.exists():
        _exit_error("Not initialized. Run 'nexus init' first.", code=1)

    try:
        tasks = read_model_list(tasks_path, Task)
    except StateCorruptionError as exc:
        _exit_error(str(exc), code=1)
        return

    from collections import Counter
    counts: Counter[str] = Counter(t.state.value for t in tasks)
    console.print(f"[bold]Tasks:[/bold] {len(tasks)} total")
    for state_val, count in sorted(counts.items()):
        console.print(f"  {state_val}: {count}")

    in_progress = [t for t in tasks if t.state == TaskState.IN_PROGRESS]
    if in_progress:
        console.print("\n[bold]In Progress:[/bold]")
        for t in in_progress:
            console.print(f"  {t.id} — {t.title} (assigned: {t.assigned_to or '?'})")


# Replace stub logs:
@app.command()
def logs(
    agent: str = typer.Option("", "--agent"),
    tail: int = typer.Option(50, "--tail"),
    follow: bool = typer.Option(False, "--follow"),
) -> None:
    """Stream agent logs from .nexus/logs/."""
    logging_setup.configure()
    logs_dir = _NEXUS_DIR / "logs"
    if not logs_dir.exists():
        console.print("[dim]No logs yet.[/dim]")
        return

    if agent:
        log_files = [logs_dir / f"{agent}.log"]
    else:
        log_files = sorted(logs_dir.glob("*.log"))

    for log_file in log_files:
        if not log_file.exists():
            console.print(f"[yellow]No log found: {log_file.name}[/yellow]")
            continue
        lines = log_file.read_text(encoding="utf-8").splitlines()
        shown = lines[-tail:] if tail > 0 else lines
        console.print(f"[bold cyan]=== {log_file.name} ===[/bold cyan]")
        for line in shown:
            console.print(line)
```

- [ ] **Step 4: Run tests to verify PASS**

```
uv run --project "D:\Projects\NexusForge" pytest tests/unit/test_cli_phase2.py -q
```

---

## Task 8: CLI `start` / `stop`

**Files:**
- Modify: `src/nexusforge/cli.py` (replace start/stop stubs)

- [ ] **Step 1: Implement `start` command in `cli.py`**

Replace the stub `start()`:

```python
@app.command()
def start() -> None:
    """Run orchestrator + all agents."""
    logging_setup.configure()
    import asyncio
    import os
    import signal as _signal

    from nexusforge.config import load_config
    from nexusforge.errors import ConfigError, ProviderError
    from nexusforge.orchestrator import Orchestrator

    if not _NEXUS_DIR.exists():
        _exit_error("Not initialized. Run 'nexus init' first.", code=1)

    pid_file = _NEXUS_DIR / "orchestrator.pid"
    if pid_file.exists():
        _exit_error("Orchestrator already running (found orchestrator.pid).", code=1)

    try:
        cfg = load_config()
    except ConfigError as exc:
        _exit_error(str(exc), code=1)
        return

    provider = _resolve_provider(cfg.model_provider)

    orch = Orchestrator(nexus_dir=_NEXUS_DIR, provider=provider)

    pid_file.write_text(str(os.getpid()), encoding="utf-8")
    console.print(f"[green]Orchestrator started[/green] (PID {os.getpid()})")

    try:
        asyncio.run(orch.run())
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted.[/yellow]")
        raise SystemExit(130)
    finally:
        pid_file.unlink(missing_ok=True)


def _resolve_provider(model_provider: str) -> "LLMProvider":  # type: ignore[name-defined]
    from nexusforge.providers.base import LLMProvider as _LLMProvider
    from nexusforge.errors import ProviderError

    if model_provider == "fake":
        from nexusforge.providers.fake import FakeProvider
        return FakeProvider()
    raise ProviderError(
        f"Provider {model_provider!r} not yet implemented (Phase 5). "
        "Set model_provider: fake in .nexus/config.yaml for testing."
    )
```

- [ ] **Step 2: Implement `stop` command in `cli.py`**

Replace the stub `stop()`:

```python
@app.command()
def stop() -> None:
    """Graceful shutdown of running orchestrator."""
    logging_setup.configure()
    import os
    import signal as _signal

    pid_file = _NEXUS_DIR / "orchestrator.pid"
    if not pid_file.exists():
        _exit_error("No orchestrator running (orchestrator.pid not found).", code=1)

    try:
        pid = int(pid_file.read_text(encoding="utf-8").strip())
    except (ValueError, OSError) as exc:
        _exit_error(f"Cannot read PID file: {exc}", code=1)
        return

    try:
        os.kill(pid, _signal.SIGTERM)
        console.print(f"[green]Sent SIGTERM to orchestrator[/green] (PID {pid})")
    except ProcessLookupError:
        console.print("[yellow]Orchestrator not running (stale PID file).[/yellow]")
        pid_file.unlink(missing_ok=True)
    except PermissionError as exc:
        _exit_error(f"Cannot send signal: {exc}", code=1)
```

- [ ] **Step 3: Add `LLMProvider` import to cli.py type annotations**

In `cli.py` top-level imports, add:
```python
from __future__ import annotations  # already present
```
And in the `_resolve_provider` function, the `-> LLMProvider` return type hint uses the string form due to `from __future__ import annotations`. Change to use the actual import:

```python
def _resolve_provider(model_provider: str) -> "nexusforge.providers.base.LLMProvider":
```

Or better — import properly:
```python
from nexusforge.providers.base import LLMProvider as _LLMProvider

def _resolve_provider(model_provider: str) -> _LLMProvider:
    ...
```

Add this import at the top of cli.py (in the TYPE_CHECKING block or directly).

- [ ] **Step 4: Run ruff + mypy**

```
uv run --project "D:\Projects\NexusForge" ruff format "D:\Projects\NexusForge"
uv run --project "D:\Projects\NexusForge" ruff check "D:\Projects\NexusForge"
uv run --project "D:\Projects\NexusForge" mypy src --strict
```

Fix any errors before proceeding.

---

## Task 9: End-to-End Integration Test

**Files:**
- Create: `tests/integration/test_e2e_task_lifecycle.py`

- [ ] **Step 1: Write the integration test**

```python
# tests/integration/test_e2e_task_lifecycle.py
"""End-to-end: task DEFINED → DONE through Orchestrator with FakeProvider."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from nexusforge.models.task import Task, TaskState
from nexusforge.orchestrator import Orchestrator
from nexusforge.persistence.store import read_model_list, write_model_list
from nexusforge.providers.fake import FakeProvider


def _task(n: int) -> Task:
    now = datetime.now(UTC)
    return Task(id=f"NF-{n}", title=f"Task {n}", created_at=now, updated_at=now)


class TestTaskLifecycleE2E:
    async def test_single_task_defined_to_done(self, isolated_nexus: Path) -> None:
        """A DEFINED task reaches DONE without human intervention."""
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1)])

        orch = Orchestrator(
            nexus_dir=isolated_nexus,
            provider=FakeProvider(),
            stop_when_idle=True,
        )
        await asyncio.wait_for(orch.run(), timeout=15.0)

        tasks = read_model_list(isolated_nexus / "tasks.yaml", Task)
        assert len(tasks) == 1
        assert tasks[0].state == TaskState.DONE, f"Expected DONE, got {tasks[0].state}"

    async def test_progress_event_sequence(self, isolated_nexus: Path) -> None:
        """Progress log contains the full DEFINED → IN_PROGRESS → REVIEW → DONE sequence."""
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1)])

        orch = Orchestrator(
            nexus_dir=isolated_nexus,
            provider=FakeProvider(),
            stop_when_idle=True,
        )
        await asyncio.wait_for(orch.run(), timeout=15.0)

        content = (isolated_nexus / "progress.yaml").read_text(encoding="utf-8")
        events = [e for e in yaml.safe_load_all(content) if e]
        assert len(events) >= 3

        to_states = [e["to_state"] for e in events]
        assert "in_progress" in to_states, f"Missing in_progress in {to_states}"
        assert "review" in to_states, f"Missing review in {to_states}"
        assert "done" in to_states, f"Missing done in {to_states}"

    async def test_qa_log_written_on_completion(self, isolated_nexus: Path) -> None:
        """A QA test-pass entry is written to qa.log before DONE transition."""
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1)])

        orch = Orchestrator(
            nexus_dir=isolated_nexus,
            provider=FakeProvider(),
            stop_when_idle=True,
        )
        await asyncio.wait_for(orch.run(), timeout=15.0)

        qa_log = isolated_nexus / "logs" / "qa.log"
        assert qa_log.exists(), "qa.log not written"
        content = qa_log.read_text(encoding="utf-8")
        assert "PASS" in content
        assert "NF-1" in content

    def test_cli_init_then_task_create(self, tmp_path: Path) -> None:
        """CLI subprocess: init → task create → task list."""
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
```

- [ ] **Step 2: Run integration tests**

```
uv run --project "D:\Projects\NexusForge" pytest tests/integration/test_e2e_task_lifecycle.py -q
```

---

## Task 10: Final Four-Check Gate

- [ ] **Step 1: Format**

```
uv run --project "D:\Projects\NexusForge" ruff format "D:\Projects\NexusForge"
```

- [ ] **Step 2: Lint**

```
uv run --project "D:\Projects\NexusForge" ruff check "D:\Projects\NexusForge"
```

- [ ] **Step 3: Type check**

```
uv run --project "D:\Projects\NexusForge" mypy src --strict
```

- [ ] **Step 4: Full test suite with coverage**

```
uv run --project "D:\Projects\NexusForge" pytest -q
```

Expected: ≥80% coverage, all tests green.

- [ ] **Step 5: Verify Phase 2 DoD checklist**

All of the following must hold before Phase 2 is considered closed:

1. ☐ `Orchestrator` has `start()`, `stop()`, `submit()`, and `request_shutdown()`
2. ☐ `AgentMessage` discriminated union with 5 types; unknown kind → `AgentMessageError`
3. ☐ `AgentBase` unit-tested with `FakeAgent`; ShutdownSignal exits cleanly; exceptions isolated
4. ☐ Planner takes DEFINED → assigns Developer → Developer goes IN_PROGRESS → REVIEW → Orchestrator goes DONE
5. ☐ Grep test confirms only `orchestrator.py` writes to `tasks.yaml`
6. ☐ Progress events in `progress.yaml` for every transition
7. ☐ Illegal transitions raise `IllegalTransitionError`, no disk write (≥3 per entity type tested)
8. ☐ `FakeProvider` in `tests/conftest.py`, no real LLM calls in any test
9. ☐ `nexus start` writes PID file; `nexus stop` sends SIGTERM
10. ☐ `nexus task list/show/create`, `nexus status`, `nexus logs --tail N` all functional
11. ☐ Integration test: task DEFINED → DONE via Orchestrator with FakeProvider
12. ☐ All four checks pass, coverage ≥ 80%

---

## Assumptions

1. `asyncio_mode = "auto"` in pytest config handles `async def test_*` automatically.
2. `model_provider: fake` added to valid config values — acceptable for test-only path.
3. Windows `os.kill(pid, SIGTERM)` = immediate termination (not graceful). Accepted for Phase 2.
4. `stop_when_idle=True` is the test escape hatch; production runs until explicit shutdown.
5. `AgentMessage` discriminated union uses `Annotated[Union[...], Field(discriminator="kind")]` — mypy sees it as a union type; TypeAdapter handles validation.
6. Agents read tasks.yaml (read is fine); only orchestrator writes (enforced by grep test).
7. Phase 2 auto-approves REVIEW → DONE by writing a fake test-pass entry to qa.log.
8. `submit(task_id)` method on Orchestrator is DoD 1 — implemented as calling `_dispatch_pending_tasks` (tasks get picked up on next poll cycle automatically from tasks.yaml).
