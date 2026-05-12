"""AgentBase ABC — concurrent asyncio run loop with inbox/outbox queues."""

from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from pathlib import Path
from typing import ClassVar

from nexusforge.errors import AgentError
from nexusforge.models.messages import AgentMessage, ShutdownSignal
from nexusforge.providers.base import CompletionResult, LLMProvider, Message


class AgentBase(ABC):
    """Base class for all NexusForge agents.

    Subclasses declare ``name`` as a class variable and implement ``handle()``.

    Concurrency model
    -----------------
    ``run()`` dispatches each inbox message as a separate asyncio Task — up to
    ``_MAX_CONCURRENT`` tasks simultaneously. This allows, for example, the
    Planner to work on NF-1 and NF-2 at the same time. Set ``_MAX_CONCURRENT``
    to 1 in a subclass to restore sequential processing.

    On ``ShutdownSignal`` the inbox loop stops accepting new messages, then
    waits for all in-flight tasks to complete before returning.

    Error handling
    --------------
    Exceptions inside ``handle()`` are caught and logged — they never crash the
    loop or the orchestrator. Provider errors from ``_complete_or_block()`` are
    mapped to ``TaskTransitionRequest(BLOCKED)`` so the orchestrator can surface
    them to the user via ``nexus blockers``.
    """

    name: str  # set by subclass
    _MAX_CONCURRENT: ClassVar[int] = 3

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

    # ------------------------------------------------------------------
    # Safety helpers
    # ------------------------------------------------------------------

    @property
    def _project_dir(self) -> Path:
        """Project root directory (parent of .nexus/).

        All agent file I/O must resolve under this path.
        """
        return self._nexus_dir.parent

    def _require_safe_path(self, path: Path) -> Path:
        """Resolve *path* and verify it is within the project root.

        Agents may read/write anywhere under ``_project_dir`` (the parent of
        ``.nexus/``). This allows Developer to create project source files
        while blocking path-traversal to system paths.

        Args:
            path: The path to validate.

        Returns:
            The resolved absolute path.

        Raises:
            AgentError: If the resolved path escapes the project root.
        """
        resolved = path.resolve()
        root = self._project_dir.resolve()
        try:
            resolved.relative_to(root)
        except ValueError:
            raise AgentError(
                f"{self.name} attempted to access path outside project root: "
                f"{resolved} (allowed root: {root})"
            ) from None
        return resolved

    async def _complete_or_block(
        self,
        task_id: str,
        messages: list[Message],
        *,
        max_tokens: int,
        temperature: float = 0.0,
    ) -> CompletionResult | None:
        """Call ``provider.complete()``; block the task if the provider fails.

        Catches all ``ProviderError`` subclasses (rate limits, timeouts,
        auth failures, transient errors). On failure, publishes a
        ``TaskTransitionRequest(BLOCKED)`` to the outbox and returns ``None``.
        Callers should check for ``None`` and return early.

        Args:
            task_id: Task being processed; used in BLOCKED reason.
            messages: Prompt messages to pass to the provider.
            max_tokens: Token budget for the completion.
            temperature: Sampling temperature (default 0 for determinism).

        Returns:
            ``CompletionResult`` on success, ``None`` when a provider error
            was handled and the task has been blocked.
        """
        from nexusforge.errors import ProviderAuthError, ProviderError
        from nexusforge.models.messages import TaskTransitionRequest
        from nexusforge.models.task import TaskState

        try:
            return await self._provider.complete(
                messages, max_tokens=max_tokens, temperature=temperature
            )
        except ProviderError as exc:
            reason = (
                f"LLM auth failed — check API key: {exc}"
                if isinstance(exc, ProviderAuthError)
                else f"LLM unavailable after retries: {exc}"
            )

        self._logger.error("Task %s blocked — %s", task_id, reason)
        await self._outbox.put(
            TaskTransitionRequest(
                task_id=task_id,
                to_state=TaskState.BLOCKED,
                reason=reason,
            )
        )
        return None

    # ------------------------------------------------------------------
    # Abstract interface
    # ------------------------------------------------------------------

    @abstractmethod
    async def handle(self, message: AgentMessage) -> None:
        """Process one inbound message. Publish results via self._outbox.

        Args:
            message: The inbound message to process.
        """

    # ------------------------------------------------------------------
    # Run loop
    # ------------------------------------------------------------------

    async def _safe_handle(self, message: AgentMessage, sem: asyncio.Semaphore) -> None:
        """Acquire the concurrency semaphore then call handle(), logging errors.

        Args:
            message: Message to process.
            sem: Shared semaphore limiting concurrent handle() calls.
        """
        async with sem:
            try:
                await self.handle(message)
            except Exception:
                self._logger.exception("Unhandled error in %s.handle()", self.name)

    async def run(self) -> None:
        """Drive the inbox loop; exits cleanly on ShutdownSignal.

        Messages are dispatched as concurrent asyncio Tasks (up to
        ``_MAX_CONCURRENT`` at a time). ``ShutdownSignal`` stops the loop and
        waits for all in-flight tasks to complete before returning.
        """
        self._logger.info("%s starting", self.name)
        sem = asyncio.Semaphore(self._MAX_CONCURRENT)
        pending: set[asyncio.Task[None]] = set()

        def _on_done(t: asyncio.Future[None]) -> None:
            pending.discard(t)

        try:
            while True:
                message = await self._inbox.get()
                if isinstance(message, ShutdownSignal):
                    break
                task: asyncio.Task[None] = asyncio.create_task(
                    self._safe_handle(message, sem),
                    name=f"{self.name}-handle",
                )
                pending.add(task)
                task.add_done_callback(_on_done)
        finally:
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            self._logger.info("%s shutting down", self.name)
