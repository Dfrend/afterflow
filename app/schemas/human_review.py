from datetime import datetime
from typing import Annotated

from pydantic import AliasPath, BaseModel, ConfigDict, Field, field_validator

from app.models import ConversationStatus, HandoffReason, HandoffStatus, OrderStatus, WarrantyResolution
from app.schemas.after_sales import AfterSalesCaseDetail, AfterSalesCaseRead
from app.schemas.conversations import MessageRead
from app.schemas.orders import OrderItemRead


class HandoffOrderContextRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: OrderStatus
    created_at: datetime
    paid_at: datetime | None
    shipped_at: datetime | None
    delivered_at: datetime | None


class SupportAgentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class HandoffQueueRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ticket_id: Annotated[int, Field(validation_alias=AliasPath("id"))]
    conversation_id: int
    status: HandoffStatus
    reason: HandoffReason
    summary: str
    related_order_item_id: int | None
    related_after_sales_case_id: int | None
    support_agent_id: int | None
    support_agent: SupportAgentRead | None
    created_at: datetime


class HandoffDetailRead(HandoffQueueRead):
    resolution_summary: str | None
    accepted_at: datetime | None
    closed_at: datetime | None
    conversation_status: Annotated[
        ConversationStatus,
        Field(validation_alias=AliasPath("conversation", "status")),
    ]
    messages: Annotated[
        list[MessageRead],
        Field(validation_alias=AliasPath("conversation", "messages")),
    ]
    related_order_item: OrderItemRead | None
    related_order: Annotated[
        HandoffOrderContextRead | None,
        Field(validation_alias=AliasPath("related_order_item", "order")),
    ] = None
    related_after_sales_case: AfterSalesCaseDetail | None



class WarrantyReviewApproveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolution: WarrantyResolution
    review_note: str = Field(min_length=1, max_length=2000)

    @field_validator("review_note")
    @classmethod
    def nonblank_review_note(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("review_note 不能为空")
        return value


class WarrantyReviewRejectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_note: str = Field(min_length=1, max_length=2000)

    @field_validator("review_note")
    @classmethod
    def nonblank_review_note(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("review_note 不能为空")
        return value


class HumanWarrantyDecisionRead(BaseModel):
    case: AfterSalesCaseRead
    message: MessageRead

class ManualWarrantyApproveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("reason")
    @classmethod
    def nonblank_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("reason 不能为空")
        return value


class ManualWarrantyRejectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_note: str = Field(min_length=1, max_length=2000)

    @field_validator("review_note")
    @classmethod
    def nonblank_review_note(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("review_note 不能为空")
        return value


class CloseHandoffRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolution_summary: str = Field(min_length=1, max_length=4000)

    @field_validator("resolution_summary")
    @classmethod
    def nonblank_resolution_summary(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("resolution_summary 不能为空")
        return value
