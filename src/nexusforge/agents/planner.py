"""PlannerAgent: receives DEFINED tasks and assigns them to the Developer."""

from __future__ import annotations

from datetime import UTC, datetime

from nexusforge.agents.base import AgentBase
from nexusforge.agents.memory import query_memory
from nexusforge.models.memory_event import MemoryEvent, MemoryKind
from nexusforge.models.messages import (
    AgentMessage,
    MemoryWriteRequest,
    TaskAssignment,
    TaskTransitionRequest,
)
from nexusforge.models.task import TaskState
from nexusforge.providers.base import Message


class PlannerAgent(AgentBase):
    """Plans tasks and assigns them to the Developer agent.

    Queries reflection.log for recent lessons before each plan, including
    them in the LLM prompt.  Emits a DECISION memory event after planning.

    On TaskAssignment:
    1. Query recent reflections.
    2. Call LLM with task + reflection context.
    3. Publish TaskTransitionRequest(IN_PROGRESS, assigned_to=developer).
    4. Publish MemoryWriteRequest(DECISION).
    """

    name = "planner"

    async def handle(self, message: AgentMessage) -> None:
        if not isinstance(message, TaskAssignment):
            return
        task_id = message.task_id
        self._logger.info("Planner received task %s", task_id)

        reflections = query_memory(
            self._nexus_dir,
            kinds=[MemoryKind.REFLECTION],
            limit=20,
        )
        reflection_ctx = ""
        if reflections:
            summaries = "; ".join(r.summary for r in reflections[:5])
            reflection_ctx = f" Past lessons: {summaries}."

        result = await self._provider.complete(
            [
                Message(
                    role="user",
                    content=(
                        f"Plan task {task_id} and assign to developer.{reflection_ctx}"
                    ),
                )
            ],
            max_tokens=200,
        )
        self._logger.info("Planner LLM for %s: %s", task_id, result.text)

        await self._outbox.put(
            TaskTransitionRequest(
                task_id=task_id,
                to_state=TaskState.IN_PROGRESS,
                assigned_to="developer",
                reason="Assigned by Planner",
            )
        )
        await self._outbox.put(
            MemoryWriteRequest(
                event=MemoryEvent(
                    timestamp=datetime.now(UTC),
                    agent=self.name,
                    kind=MemoryKind.DECISION,
                    summary=f"Planned task {task_id}: assigned to developer",
                    related_task_ids=[task_id],
                )
            )
        )
