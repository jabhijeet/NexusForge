"""QAAgent: runs tests for a task in REVIEW and emits a QAResult."""

from __future__ import annotations

from datetime import UTC, datetime

from nexusforge.agents.base import AgentBase
from nexusforge.models.memory_event import MemoryEvent, MemoryKind
from nexusforge.models.messages import (
    AgentMessage,
    MemoryWriteRequest,
    QAResult,
    TaskAssignment,
)
from nexusforge.providers.base import Message

_FAILURE_KEYWORDS = frozenset(["fail", "error", "broken", "not pass", "no pass"])


class QAAgent(AgentBase):
    """Runs a LLM-simulated test suite for tasks in REVIEW.

    On TaskAssignment:
    1. Calls LLM to determine test pass/fail.
    2. Appends result to .nexus/logs/qa.log.
    3. Publishes QAResult(passed=True|False).
    4. On failure: also publishes a REFLECTION memory event.
    """

    name = "qa"

    async def handle(self, message: AgentMessage) -> None:
        if not isinstance(message, TaskAssignment):
            return
        task_id = message.task_id
        self._logger.info("QA received task %s", task_id)

        result = await self._provider.complete(
            [
                Message(
                    role="user",
                    content=(
                        f"Run tests for task {task_id}. "
                        "Are all acceptance criteria met and tests passing? "
                        "Reply yes or no."
                    ),
                )
            ],
            max_tokens=300,
        )
        self._logger.info("QA LLM for %s: %s", task_id, result.text)

        text_lower = result.text.lower()
        passed = not any(kw in text_lower for kw in _FAILURE_KEYWORDS)

        ts = datetime.now(UTC).isoformat()
        log_entry = (
            f"{'PASS' if passed else 'FAIL'} task_id={task_id} "
            f"ts={ts} detail={result.text[:80]}"
        )
        qa_log = self._nexus_dir / "logs" / "qa.log"
        qa_log.parent.mkdir(parents=True, exist_ok=True)
        with qa_log.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(f"{log_entry}\n")

        await self._outbox.put(
            QAResult(task_id=task_id, passed=passed, log_entry=log_entry)
        )

        if not passed:
            await self._outbox.put(
                MemoryWriteRequest(
                    event=MemoryEvent(
                        timestamp=datetime.now(UTC),
                        agent=self.name,
                        kind=MemoryKind.REFLECTION,
                        summary=f"Task {task_id} failed QA",
                        issue=result.text[:200],
                        corrective_action="Fix failing tests before re-submitting",
                        related_task_ids=[task_id],
                    )
                )
            )
