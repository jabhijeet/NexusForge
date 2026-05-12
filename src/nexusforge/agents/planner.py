"""PlannerAgent: reads project context, then assigns tasks to the Developer."""

from __future__ import annotations

from datetime import UTC, datetime

from nexusforge.agents.base import AgentBase
from nexusforge.agents.memory import query_memory
from nexusforge.codeops import (
    extract_keywords,
    format_file_tree,
    read_context_files,
    read_key_files,
    scan_project_tree,
    select_context_files,
)
from nexusforge.errors import StateCorruptionError
from nexusforge.models.memory_event import MemoryEvent, MemoryKind
from nexusforge.models.messages import (
    AgentMessage,
    MemoryWriteRequest,
    TaskAssignment,
    TaskTransitionRequest,
)
from nexusforge.models.task import Task, TaskState
from nexusforge.persistence.store import read_model_list
from nexusforge.providers.base import Message


class PlannerAgent(AgentBase):
    """Plans tasks and assigns them to the Developer agent.

    Before planning, the Planner:
    1. Scans the project file tree to understand the existing codebase.
    2. Reads key project files (README, manifests) for architectural context.
    3. Reads existing files relevant to the task by keyword matching.
    4. Queries reflection.log for past lessons.

    This gives the LLM real project context so it can plan concretely —
    naming real files, following existing patterns, avoiding duplication.

    On TaskAssignment:
    1. Build project + task context.
    2. Call LLM with full context.
    3. Publish TaskTransitionRequest(IN_PROGRESS, assigned_to=developer).
    4. Publish MemoryWriteRequest(DECISION).

    On provider failure: blocks the task with a descriptive reason.
    """

    name = "planner"

    async def handle(self, message: AgentMessage) -> None:
        if not isinstance(message, TaskAssignment):
            return
        task_id = message.task_id
        self._logger.info("Planner received task %s", task_id)

        # Load task details for context-aware planning.
        task = self._load_task(task_id)
        title = task.title if task else task_id
        description = task.description if task else ""
        keywords = extract_keywords(f"{title} {description}")

        # Scan existing project codebase.
        project_dir = self._project_dir
        file_paths = scan_project_tree(project_dir, max_files=200)
        tree_text = format_file_tree(file_paths[:60])
        key_files_text = read_key_files(project_dir)

        # Select and read files most relevant to this task.
        context_paths = select_context_files(
            project_dir, file_paths, keywords, max_files=5
        )
        relevant_code = read_context_files(project_dir, context_paths)

        # Query past reflections for lessons learned.
        reflections = query_memory(
            self._nexus_dir,
            kinds=[MemoryKind.REFLECTION],
            limit=20,
        )
        reflection_ctx = ""
        if reflections:
            summaries = "; ".join(r.summary for r in reflections[:5])
            reflection_ctx = f"\nPAST LESSONS:\n{summaries}\n"

        prompt_parts = [
            f"You are a software project planner. Plan task {task_id}: {title!r}.",
            "",
        ]
        if description:
            prompt_parts += [f"Description: {description}", ""]
        if reflection_ctx:
            prompt_parts.append(reflection_ctx)
        if tree_text:
            prompt_parts += ["PROJECT FILE TREE:", tree_text, ""]
        if key_files_text:
            prompt_parts += ["KEY PROJECT FILES:", key_files_text, ""]
        if relevant_code:
            prompt_parts += ["RELEVANT EXISTING CODE:", relevant_code, ""]
        prompt_parts += [
            "Write a concise implementation plan for the Developer (100-200 words).",
            "Name specific files to create or modify. Follow existing code patterns.",
            "State what tests to write. Be concrete — not generic.",
        ]

        result = await self._complete_or_block(
            task_id,
            [Message(role="user", content="\n".join(prompt_parts))],
            max_tokens=400,
        )
        if result is None:
            return

        self._logger.info("Planner LLM for %s: %s", task_id, result.text[:120])

        await self._outbox.put(
            TaskTransitionRequest(
                task_id=task_id,
                to_state=TaskState.IN_PROGRESS,
                assigned_to="developer",
                reason=f"Plan: {result.text[:200]}",
            )
        )
        await self._outbox.put(
            MemoryWriteRequest(
                event=MemoryEvent(
                    timestamp=datetime.now(UTC),
                    agent=self.name,
                    kind=MemoryKind.DECISION,
                    summary=f"Planned {task_id}: {title}",
                    rationale=result.text[:300],
                    related_task_ids=[task_id],
                )
            )
        )

    def _load_task(self, task_id: str) -> Task | None:
        """Read the Task record from tasks.yaml; return None on error."""
        try:
            tasks = read_model_list(self._nexus_dir / "tasks.yaml", Task)
            return next((t for t in tasks if t.id == task_id), None)
        except StateCorruptionError:
            return None
