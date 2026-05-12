"""Transient inter-agent messages for NexusForge (not persisted to disk)."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from nexusforge.errors import AgentMessageError
from nexusforge.models.memory_event import MemoryEvent
from nexusforge.models.task import TaskState


class TaskAssignment(BaseModel):
    """Orchestrator → Agent: process this task."""

    kind: Literal["task_assignment"] = "task_assignment"
    task_id: str


class TaskTransitionRequest(BaseModel):
    """Agent → Orchestrator: request a lifecycle state transition."""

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
    """Agent → Orchestrator: append a line to the agent's log file."""

    kind: Literal["log_write_request"] = "log_write_request"
    agent: str
    message: str


class QAResult(BaseModel):
    """QAAgent → Orchestrator: result of a test run for a task."""

    kind: Literal["qa_result"] = "qa_result"
    task_id: str
    passed: bool
    log_entry: str | None = None


class ShutdownSignal(BaseModel):
    """Orchestrator → Agent: stop processing and exit cleanly."""

    kind: Literal["shutdown_signal"] = "shutdown_signal"


AgentMessage = Annotated[
    TaskAssignment
    | TaskTransitionRequest
    | MemoryWriteRequest
    | LogWriteRequest
    | QAResult
    | ShutdownSignal,
    Field(discriminator="kind"),
]

_adapter: TypeAdapter[AgentMessage] = TypeAdapter(AgentMessage)


def parse_agent_message(data: dict[str, object]) -> AgentMessage:
    """Parse a raw dict into a typed AgentMessage.

    Args:
        data: Raw message dict containing a 'kind' discriminator key.

    Returns:
        Typed AgentMessage instance.

    Raises:
        AgentMessageError: If kind is unknown or the payload fails validation.
    """
    try:
        return _adapter.validate_python(data)
    except ValidationError as exc:
        raise AgentMessageError(
            f"Invalid agent message {data.get('kind')!r}: {exc}"
        ) from exc
    except Exception as exc:
        raise AgentMessageError(f"Cannot parse agent message: {exc}") from exc
