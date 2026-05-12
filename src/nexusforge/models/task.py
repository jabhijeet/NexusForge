"""Task domain model."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class TaskState(StrEnum):
    """Lifecycle states for a Task."""

    DEFINED = "defined"
    IN_PROGRESS = "in_progress"
    REVIEW = "review"
    DONE = "done"
    BLOCKED = "blocked"


class Task(BaseModel):
    """A single unit of work tracked by the orchestrator."""

    id: str = Field(pattern=r"^NF-\d+$")
    title: str
    description: str = ""
    state: TaskState = TaskState.DEFINED
    assigned_to: str | None = None
    feature_id: str | None = None
    blocked_reason: str | None = None
    acceptance_criteria: list[str] = Field(default_factory=list)
    # IDs of tasks that must reach DONE before this task is dispatched.
    depends_on: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
