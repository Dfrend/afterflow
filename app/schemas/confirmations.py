from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.models import ConfirmationStatus


class ConfirmationAction(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConfirmationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    conversation_id: int
    tool_name: str
    arguments: dict[str, Any]
    summary: str
    status: ConfirmationStatus
    created_at: datetime
    resolved_at: datetime | None


class PendingConfirmationRead(BaseModel):
    confirmation: ConfirmationRead | None
