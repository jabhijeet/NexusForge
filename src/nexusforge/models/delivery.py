"""Delivery domain model."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class DeliveryState(StrEnum):
    """Lifecycle states for a Delivery."""

    PLANNED = "planned"
    IN_PROGRESS = "in_progress"
    PENDING_APPROVAL = "pending_approval"
    RELEASED = "released"


class Delivery(BaseModel):
    """A releasable bundle of features."""

    id: str = Field(pattern=r"^NF-D\d+$")
    title: str
    state: DeliveryState = DeliveryState.PLANNED
    feature_ids: list[str] = Field(default_factory=list)
    target_date: datetime | None = None
    created_at: datetime
    updated_at: datetime
