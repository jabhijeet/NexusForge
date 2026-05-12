"""MemoryEvent domain model."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class MemoryKind(StrEnum):
    """Classification of a memory entry."""

    DECISION = "decision"
    FACT = "fact"
    CLARIFICATION = "clarification"
    REFLECTION = "reflection"


class MemoryEvent(BaseModel):
    """A single entry recorded in memory.log or reflection.log."""

    timestamp: datetime
    agent: str
    kind: MemoryKind
    summary: str
    rationale: str | None = None
    issue: str | None = None
    corrective_action: str | None = None
    tags: list[str] = Field(default_factory=list)
    related_task_ids: list[str] = Field(default_factory=list)
