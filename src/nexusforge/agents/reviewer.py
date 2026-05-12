"""ReviewerAgent: reads written code and reviews it for correctness."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from nexusforge.agents.base import AgentBase
from nexusforge.codeops import load_task_manifest, read_context_files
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

_REVIEW_PROMPT = """\
You are a senior code reviewer. Review the implementation of task {task_id}.

{files_section}\
Review checklist:
1. Implementation is correct and complete.
2. Tests cover the acceptance criteria and edge cases.
3. Code follows existing project conventions.
4. No security issues (SQL injection, path traversal, secret leakage, etc.).
5. No obvious performance problems.

Reply with EITHER:
  "approved" — implementation is acceptable as-is
  "changes_requested: <specific required changes>"

Give a verdict on the first line, then brief comments (3-5 lines max).\
"""


class ReviewerAgent(AgentBase):
    """Reviews the Developer's implementation by reading the actual written files.

    On TaskAssignment (task in REVIEW):
    1. Load the task file manifest to find which files the Developer wrote.
    2. Read those files and include their content in the review prompt.
    3. Call LLM with actual code content for substantive review.
    4. Write ``.nexus/reviews/<task-id>.md`` with verdict and comments.
    5. Approved → ``TaskTransitionRequest(DONE)``.
    6. Rejected → ``TaskTransitionRequest(IN_PROGRESS)`` + reflection.

    If the Developer wrote no files (e.g. simulation mode), the LLM reviews
    based on task context alone — still useful for catching design gaps.

    On provider failure: blocks the task with a descriptive reason.
    """

    name = "reviewer"

    async def handle(self, message: AgentMessage) -> None:
        if not isinstance(message, TaskAssignment):
            return
        task_id = message.task_id
        self._logger.info("Reviewer received task %s", task_id)

        # Read the files the Developer wrote.
        project_dir = self._project_dir
        manifest_files = load_task_manifest(self._nexus_dir, task_id)
        file_paths = [Path(f) for f in manifest_files]

        files_section = ""
        if file_paths:
            code_content = read_context_files(
                project_dir, file_paths, max_chars_per_file=4000
            )
            if code_content:
                files_section = f"CODE WRITTEN FOR THIS TASK:\n{code_content}\n\n"

        if not files_section:
            files_section = (
                "(No files were written — review based on task context only.)\n\n"
            )

        result = await self._complete_or_block(
            task_id,
            [
                Message(
                    role="user",
                    content=_REVIEW_PROMPT.format(
                        task_id=task_id, files_section=files_section
                    ),
                )
            ],
            max_tokens=500,
        )
        if result is None:
            return

        self._logger.info("Reviewer LLM for %s: %s", task_id, result.text)

        text_lower = result.text.lower()
        rejected = any(kw in text_lower for kw in _REJECTION_KEYWORDS)
        verdict = "changes_requested" if rejected else "approved"

        # Write the review document.
        review_dir = self._nexus_dir / "reviews"
        review_dir.mkdir(exist_ok=True)
        review_path = review_dir / f"{task_id}.md"

        reviewed_files = [str(p) for p in file_paths] if file_paths else ["(none)"]
        review_path.write_text(
            f"# Review: {task_id}\n\n"
            f"**Verdict:** {verdict}\n\n"
            f"**Files reviewed:**\n"
            + "\n".join(f"- `{f}`" for f in reviewed_files)
            + f"\n\n**Comments:**\n{result.text}\n",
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
                        issue=result.text[:300],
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
