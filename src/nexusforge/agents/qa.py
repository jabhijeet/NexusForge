"""QAAgent: validates implementation+tests deliverable, runs real test suite."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from nexusforge.agents.base import AgentBase
from nexusforge.codeops import load_task_manifest, read_context_files, run_test_command
from nexusforge.models.memory_event import MemoryEvent, MemoryKind
from nexusforge.models.messages import (
    AgentMessage,
    MemoryWriteRequest,
    QAResult,
    TaskAssignment,
)
from nexusforge.providers.base import Message

_FAILURE_KEYWORDS = frozenset(["fail", "error", "broken", "not pass", "no pass"])

_VALIDATE_PROMPT = (
    "Validate task {task_id}. "
    "The developer wrote both implementation code and unit tests together. "
    "Check: (1) tests cover acceptance criteria and edge cases, "
    "(2) implementation and tests are internally consistent, "
    "(3) no obvious bugs or missing error handling.\n\n"
    "{files_section}"
    "Reply 'pass' if quality is acceptable, or 'fail: <reason>' if not."
)


class QAAgent(AgentBase):
    """Validates the Developer's combined implementation+tests deliverable.

    QA has two modes, selected by ``config.test_command``:

    **Real mode** (``test_command`` is set):
    1. Read the task file manifest to know which files were written.
    2. Run the actual test suite via ``asyncio.create_subprocess_exec``.
    3. Determine pass/fail from the process exit code.
    4. Read the written files and include them in any reflection.

    **Simulation mode** (``test_command`` is empty):
    1. Read the task file manifest and the written files.
    2. Call LLM with actual file content to validate quality.
    3. Determine pass/fail from LLM response keywords.

    In both modes, failures publish a REFLECTION memory event.
    On provider failure: blocks the task with a descriptive reason.
    """

    name = "qa"

    async def handle(self, message: AgentMessage) -> None:
        if not isinstance(message, TaskAssignment):
            return
        task_id = message.task_id
        self._logger.info("QA received task %s", task_id)

        # Load written files from manifest.
        project_dir = self._project_dir
        manifest_files = load_task_manifest(self._nexus_dir, task_id)
        file_paths = [Path(f) for f in manifest_files]

        # Read the config for test_command.
        test_command = self._load_test_command()

        if test_command:
            passed, detail = await self._run_real_tests(
                task_id, project_dir, test_command
            )
        else:
            sim_passed, sim_detail = await self._run_simulated_qa(
                task_id, file_paths, project_dir
            )
            if sim_detail is None:
                return  # provider error already handled
            passed, detail = sim_passed, sim_detail

        ts = datetime.now(UTC).isoformat()
        log_entry = (
            f"{'PASS' if passed else 'FAIL'} task_id={task_id} "
            f"ts={ts} detail={detail[:80]}"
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
                        issue=detail[:400],
                        corrective_action="Fix failing tests before re-submitting",
                        related_task_ids=[task_id],
                    )
                )
            )

    async def _run_real_tests(
        self,
        task_id: str,
        project_dir: Path,
        test_command: str,
    ) -> tuple[bool, str]:
        """Execute the real test suite and return (passed, output)."""
        self._logger.info(
            "QA running '%s' for %s in %s", test_command, task_id, project_dir
        )
        passed, output = await run_test_command(
            project_dir, test_command, timeout=300.0
        )
        self._logger.info(
            "QA test run for %s: %s (%d chars output)",
            task_id,
            "PASS" if passed else "FAIL",
            len(output),
        )
        return passed, output

    async def _run_simulated_qa(
        self,
        task_id: str,
        file_paths: list[Path],
        project_dir: Path,
    ) -> tuple[bool, str | None]:
        """LLM-based validation when no real test command is configured.

        Returns (passed, detail) or (False, None) if provider failed.
        """
        files_section = ""
        if file_paths:
            code_content = read_context_files(
                project_dir, file_paths, max_chars_per_file=3000
            )
            if code_content:
                files_section = f"WRITTEN FILES:\n{code_content}\n\n"

        result = await self._complete_or_block(
            task_id,
            [
                Message(
                    role="user",
                    content=_VALIDATE_PROMPT.format(
                        task_id=task_id, files_section=files_section
                    ),
                )
            ],
            max_tokens=300,
        )
        if result is None:
            return False, None

        self._logger.info("QA LLM for %s: %s", task_id, result.text)
        text_lower = result.text.lower()
        passed = not any(kw in text_lower for kw in _FAILURE_KEYWORDS)
        return passed, result.text

    def _load_test_command(self) -> str:
        """Read test_command from .nexus/config.yaml; return empty string on error."""
        try:
            from nexusforge.config import load_config

            cfg = load_config(self._nexus_dir / "config.yaml")
            return cfg.test_command
        except Exception:
            return ""
