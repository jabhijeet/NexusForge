"""MemoryAgent: sole writer to memory.log and reflection.log."""

from __future__ import annotations

import contextlib
from pathlib import Path

import yaml

from nexusforge.agents.base import AgentBase
from nexusforge.models.memory_event import MemoryEvent, MemoryKind
from nexusforge.models.messages import AgentMessage, MemoryWriteRequest
from nexusforge.persistence.atomic import append_yaml_doc


def query_memory(
    nexus_dir: Path,
    *,
    tags: list[str] | None = None,
    substring: str | None = None,
    kinds: list[MemoryKind] | None = None,
    limit: int = 20,
) -> list[MemoryEvent]:
    """Read and filter memory events from memory.log and reflection.log.

    Implements tag intersection (all tags must match), case-insensitive
    substring match on summary, and kind filter.  Results are sorted by
    recency descending, capped at *limit*.

    Args:
        nexus_dir: Path to the .nexus/ directory.
        tags: All listed tags must be present on the event.
        substring: Case-insensitive substring to search in summary.
        kinds: Restrict to events of these kinds.
        limit: Maximum number of results to return.

    Returns:
        List of MemoryEvent instances, most recent first.
    """
    events: list[MemoryEvent] = []
    for fname in ("memory.log", "reflection.log"):
        path = nexus_dir / fname
        if not path.exists():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for doc in yaml.safe_load_all(text):
            if not doc:
                continue
            with contextlib.suppress(Exception):
                events.append(MemoryEvent.model_validate(doc))

    if kinds is not None:
        events = [e for e in events if e.kind in kinds]
    if tags:
        events = [e for e in events if all(t in e.tags for t in tags)]
    if substring is not None:
        sub = substring.lower()
        events = [e for e in events if sub in e.summary.lower()]

    events.sort(key=lambda e: e.timestamp, reverse=True)
    return events[:limit]


class MemoryAgent(AgentBase):
    """Sole writer to memory.log and reflection.log.

    Receives MemoryWriteRequest messages from other agents and appends
    the enclosed event to the appropriate log file (reflection.log for
    REFLECTION kind; memory.log for all others).
    """

    name = "memory"

    def _log_path(self, kind: MemoryKind) -> Path:
        if kind == MemoryKind.REFLECTION:
            return self._nexus_dir / "reflection.log"
        return self._nexus_dir / "memory.log"

    async def handle(self, message: AgentMessage) -> None:
        if not isinstance(message, MemoryWriteRequest):
            return
        event = message.event
        append_yaml_doc(self._log_path(event.kind), event.model_dump(mode="json"))
        self._logger.debug("Memory wrote %s event: %s", event.kind.value, event.summary)

    async def query(
        self,
        *,
        tags: list[str] | None = None,
        substring: str | None = None,
        kinds: list[MemoryKind] | None = None,
        limit: int = 20,
    ) -> list[MemoryEvent]:
        """Query stored memory events (delegates to module-level query_memory).

        Args:
            tags: All listed tags must be present.
            substring: Case-insensitive summary substring.
            kinds: Restrict to these event kinds.
            limit: Maximum results.

        Returns:
            Most-recent-first list of matching MemoryEvent instances.
        """
        return query_memory(
            self._nexus_dir,
            tags=tags,
            substring=substring,
            kinds=kinds,
            limit=limit,
        )
