"""Approval domain model."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class Approval(BaseModel):
    """An approval or rejection verdict recorded against a feature or delivery."""

    entity_id: str
    entity_type: Literal["feature", "delivery"]
    approver: str
    verdict: Literal["approved", "rejected"]
    reason: str | None = None
    timestamp: datetime
