"""ProgressEvent domain model."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class ProgressEvent(BaseModel):
    """Appended to progress.yaml on every lifecycle state transition."""

    timestamp: datetime
    agent: str
    entity_id: str
    entity_type: Literal["task", "feature", "delivery"]
    from_state: str
    to_state: str
    reason: str | None = None
