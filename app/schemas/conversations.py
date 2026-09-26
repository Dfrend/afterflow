from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models import ConversationStatus, HandoffReason, HandoffStatus, MessageSenderType
from app.schemas.confirmations import ConfirmationRead
from app.agent.tools.results import ToolResult


class ConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConversationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int
    status: ConversationStatus
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None


class MessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1)

    @field_validator("content")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("content 不能为空")
        return value.strip()


class MessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    conversation_id: int
    sender_type: MessageSenderType
    content: str
    sequence_no: int
    created_at: datetime


class ConversationInteractionRead(BaseModel):
    user_message: MessageRead
    output_messages: list[MessageRead]
    conversation_status: ConversationStatus
    confirmation: ConfirmationRead | None = None


class ConfirmationExecutionRead(BaseModel):
    confirmation: ConfirmationRead
    output_messages: list[MessageRead]
    tool_result: ToolResult


class HandoffTicketRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    conversation_id: int
    status: HandoffStatus
    reason: HandoffReason
    summary: str
    related_order_item_id: int | None
    related_after_sales_case_id: int | None
    created_at: datetime
    accepted_at: datetime | None
    closed_at: datetime | None
