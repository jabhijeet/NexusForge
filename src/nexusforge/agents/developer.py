"""DeveloperAgent: reads existing code, implements tasks, writes files to disk."""

from __future__ import annotations

from pathlib import Path

from nexusforge.agents.base import AgentBase
from nexusforge.codeops import (
    extract_keywords,
    format_file_tree,
    parse_llm_code_response,
    read_context_files,
    read_key_files,
    save_task_manifest,
    scan_project_tree,
    select_context_files,
    write_code_files,
)
from nexusforge.errors import AgentError, StateCorruptionError
from nexusforge.models.messages import (
    AgentMessage,
    TaskAssignment,
    TaskTransitionRequest,
)
from nexusforge.models.task import Task, TaskState
from nexusforge.persistence.store import read_model_list
from nexusforge.providers.base import Message

# Developer prompt template — instructs the LLM on the expected output format.
# Implementation and tests are a single deliverable (never split across tasks).
_DEVELOP_PROMPT = """\
You are a software developer. Implement task {task_id}: {title}

{description_block}{criteria_block}
PROJECT FILE TREE:
{file_tree}

{key_files_block}{relevant_code_block}\
INSTRUCTIONS:
1. Implement this task fully. Write both implementation code AND unit tests together.
2. Every acceptance criterion must have a corresponding test.
3. If modifying an existing file, reproduce the ENTIRE updated file content.
4. Follow the coding patterns and conventions visible in existing code.
5. Use paths relative to the project root.

Output EVERY file using EXACTLY this format (no exceptions):

## FILE: relative/path/to/file.py
```python
# complete file content here
```

Do not output any text before the first ## FILE: line or after the last ``` block.\
"""


class DeveloperAgent(AgentBase):
    """Implements tasks by writing real code files to the project directory.

    On TaskAssignment:
    1. Load task details (title, description, acceptance criteria).
    2. Scan the project tree and read relevant existing files.
    3. Call LLM with full project context to generate implementation + tests.
    4. Parse the structured ``## FILE: ...`` response.
    5. Write files to disk (with project-root path validation).
    6. Save a task file manifest so Reviewer/QA know what changed.
    7. Transition task to REVIEW.

    On provider failure: blocks the task with a descriptive reason.

    Implementation and tests are ONE deliverable — never split into separate tasks.
    """

    name = "developer"

    async def handle(self, message: AgentMessage) -> None:
        if not isinstance(message, TaskAssignment):
            return
        task_id = message.task_id
        self._logger.info("Developer received task %s", task_id)

        task = self._load_task(task_id)
        title = task.title if task else task_id
        description = task.description if task else ""
        criteria = task.acceptance_criteria if task else []
        keywords = extract_keywords(f"{title} {description}")

        project_dir = self._project_dir
        file_paths = scan_project_tree(project_dir, max_files=200)
        tree_text = format_file_tree(file_paths[:60])
        key_files_text = read_key_files(project_dir)

        context_paths = select_context_files(
            project_dir, file_paths, keywords, max_files=8
        )
        relevant_code = read_context_files(project_dir, context_paths)

        description_block = f"Description: {description}\n\n" if description else ""
        criteria_block = (
            "Acceptance criteria:\n" + "\n".join(f"  - {c}" for c in criteria) + "\n\n"
            if criteria
            else ""
        )
        key_files_block = (
            f"KEY PROJECT FILES:\n{key_files_text}\n\n" if key_files_text else ""
        )
        relevant_code_block = (
            f"RELEVANT EXISTING CODE:\n{relevant_code}\n\n" if relevant_code else ""
        )

        prompt = _DEVELOP_PROMPT.format(
            task_id=task_id,
            title=title,
            description_block=description_block,
            criteria_block=criteria_block,
            file_tree=tree_text,
            key_files_block=key_files_block,
            relevant_code_block=relevant_code_block,
        )

        result = await self._complete_or_block(
            task_id,
            [Message(role="user", content=prompt)],
            max_tokens=4000,
        )
        if result is None:
            return

        self._logger.info("Developer LLM for %s: %s", task_id, result.text[:120])

        # Parse and write code files from the LLM response.
        code_files = parse_llm_code_response(result.text)
        written: list[Path] = []
        if code_files:
            try:
                written = write_code_files(project_dir, code_files)
                self._logger.info(
                    "Developer wrote %d file(s) for %s: %s",
                    len(written),
                    task_id,
                    [str(w.relative_to(project_dir)) for w in written],
                )
            except (AgentError, OSError) as exc:
                self._logger.error("File write failed for %s: %s", task_id, exc)
                # Still proceed to review — QA will catch broken code
        else:
            self._logger.warning(
                "Developer LLM returned no structured ## FILE: blocks for %s. "
                "Transitioning to review with no code written.",
                task_id,
            )

        # Record manifest so Reviewer and QA know what to look at.
        save_task_manifest(self._nexus_dir, task_id, written, project_dir)

        await self._outbox.put(
            TaskTransitionRequest(
                task_id=task_id,
                to_state=TaskState.REVIEW,
                reason=f"Implementation complete — {len(written)} file(s) written",
            )
        )

    def _load_task(self, task_id: str) -> Task | None:
        """Read the Task record from tasks.yaml; return None on error."""
        try:
            tasks = read_model_list(self._nexus_dir / "tasks.yaml", Task)
            return next((t for t in tasks if t.id == task_id), None)
        except StateCorruptionError:
            return None
