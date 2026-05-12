"""ReviewerAgent: reviews tasks at REVIEW stage and gates the DONE transition."""

from __future__ import annotations

from datetime import UTC, datetime

from nexusforge.agents.base import AgentBase
from nexusforge.models.memory_event import MemoryEvent, MemoryKind
from nexusforge.models.messages import (
    AgentMessage,
    MemoryWriteRequest,
    TaskAssignment,
    TaskTransitionRequest,
)
from nexusforge.models.task import TaskState
from nexusforge.providers.base import Message

_REJECTION_KEYWORDS = frozenset(
    ["reject", "changes requested", "not approved", "denied", "fail"]
)


class ReviewerAgent(AgentBase):
    """Reviews a task and writes a review file in .nexus/reviews/.

    On TaskAssignment (task in REVIEW):
    1. Calls LLM for review verdict.
    2. Writes .nexus/reviews/<task-id>.md with verdict and comments.
    3. If approved: publishes TaskTransitionRequest(DONE).
    4. If rejected: publishes TaskTransitionRequest(IN_PROGRESS) + reflection.
    """

    name = "reviewer"

    async def handle(self, message: AgentMessage) -> None:
        if not isinstance(message, TaskAssignment):
            return
        task_id = message.task_id
        self._logger.info("Reviewer received task %s", task_id)

        result = await self._provider.complete(
            [
                Message(
                    role="user",
                    content=(
                        f"Review task {task_id}. "
                        "Check implementation meets requirements. "
                        "Reply with verdict: approved or changes_requested."
                    ),
                )
            ],
            max_tokens=500,
        )
        self._logger.info("Reviewer LLM for %s: %s", task_id, result.text)

        text_lower = result.text.lower()
        rejected = any(kw in text_lower for kw in _REJECTION_KEYWORDS)
        verdict = "changes_requested" if rejected else "approved"

        review_path = self._nexus_dir / "reviews" / f"{task_id}.md"
        review_path.parent.mkdir(parents=True, exist_ok=True)
        review_path.write_text(
            f"# Review: {task_id}\n\n"
            f"**Verdict:** {verdict}\n\n"
            f"**Comments:**\n{result.text}\n",
            encoding="utf-8",
        )

        if rejected:
            await self._outbox.put(
                TaskTransitionRequest(
                    task_id=task_id,
                    to_state=TaskState.IN_PROGRESS,
                    reason="Reviewer: changes requested",
                )
            )
            await self._outbox.put(
                MemoryWriteRequest(
                    event=MemoryEvent(
                        timestamp=datetime.now(UTC),
                        agent=self.name,
                        kind=MemoryKind.REFLECTION,
                        summary=f"Task {task_id} rejected by Reviewer",
                        issue=result.text[:200],
                        corrective_action="Address reviewer comments and re-submit",
                        related_task_ids=[task_id],
                    )
                )
            )
        else:
            await self._outbox.put(
                TaskTransitionRequest(
                    task_id=task_id,
                    to_state=TaskState.DONE,
                    reason="Reviewer approved",
                )
            )
