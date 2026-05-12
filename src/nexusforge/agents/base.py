"""AgentBase ABC — asyncio run loop with inbox/outbox queues."""

from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from pathlib import Path

from nexusforge.errors import AgentError
from nexusforge.models.messages import AgentMessage, ShutdownSignal
from nexusforge.providers.base import LLMProvider


class AgentBase(ABC):
    """Base class for all NexusForge agents.

    Subclasses declare `name` as a class variable and implement `handle()`.
    The `run()` coroutine drives the inbox → handle() loop; it exits cleanly
    on ShutdownSignal. Exceptions inside `handle()` are caught and logged —
    they never crash the loop or the orchestrator.
    """

    name: str  # set by subclass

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

    def _require_safe_path(self, path: Path) -> Path:
        """Resolve *path* and verify it is within the nexus_dir tree.

        Agents must only write to files under their assigned nexus_dir to
        prevent path-traversal attacks that could reach files outside the
        project.

        Args:
            path: The path to validate.

        Returns:
            The resolved absolute path.

        Raises:
            AgentError: If the resolved path escapes nexus_dir.
        """
        resolved = path.resolve()
        root = self._nexus_dir.resolve()
        try:
            resolved.relative_to(root)
        except ValueError:
            raise AgentError(
                f"{self.name} attempted to access path outside nexus_dir: "
                f"{resolved} (allowed root: {root})"
            ) from None
        return resolved

    @abstractmethod
    async def handle(self, message: AgentMessage) -> None:
        """Process one inbound message. Publish results via self._outbox.

        Args:
            message: The inbound message to process.
        """

    async def run(self) -> None:
        """Drive the inbox loop; exits cleanly on ShutdownSignal."""
        self._logger.info("%s starting", self.name)
        while True:
            message = await self._inbox.get()
            if isinstance(message, ShutdownSignal):
                self._logger.info("%s shutting down", self.name)
                return
            try:
                await self.handle(message)
            except Exception:
                self._logger.exception("Unhandled error in %s.handle()", self.name)
