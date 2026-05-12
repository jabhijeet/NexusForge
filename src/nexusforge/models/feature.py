"""Feature domain model."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class FeatureState(StrEnum):
    """Lifecycle states for a Feature."""

    PLANNED = "planned"
    DEV_COMPLETE = "dev_complete"
    READY_FOR_TEST = "ready_for_test"
    COMPLETED = "completed"


class Feature(BaseModel):
    """A logical grouping of tasks that together deliver user value."""

    id: str = Field(pattern=r"^NF-F\d+$")
    title: str
    description: str = ""
    state: FeatureState = FeatureState.PLANNED
    task_ids: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    delivery_id: str | None = None
    created_at: datetime
    updated_at: datetime
