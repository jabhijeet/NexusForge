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

    On TaskAssignment:
    1. Calls the LLM to 'implement' the task (creates a work trail).
    2. Publishes TaskTransitionRequest(to_state=REVIEW).

    Note: Reflection events on rework (REVIEW→IN_PROGRESS) are emitted by the
    orchestrator when it detects a rework transition, not by this agent.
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
        self._logger.info("Developer LLM for %s: %s", task_id, result.text)

        await self._outbox.put(
            TaskTransitionRequest(
                task_id=task_id,
                to_state=TaskState.REVIEW,
                reason="Implementation complete",
            )
        )
