from enum import Enum
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models import AfterSalesStatus, AfterSalesType, WarrantyResolution
from app.schemas.orders import OrderItemRead


class EligibilityDecision(str, Enum):
    ALLOW = "ALLOW"
    DENY = "DENY"
    MANUAL_REVIEW = "MANUAL_REVIEW"


class WarrantyPeriodStatus(str, Enum):
    ACTIVE = "ACTIVE"
    EXPIRED = "EXPIRED"
    UNKNOWN = "UNKNOWN"


class EligibilityResult(BaseModel):
    decision: EligibilityDecision
    reason: str
    warranty_period_status: WarrantyPeriodStatus | None = None
    warranty_expires_at: datetime | None = None


class AfterSalesCaseCreate(BaseModel):
    order_item_id: int = Field(gt=0)
    after_sales_type: Literal[
        AfterSalesType.REFUND,
        AfterSalesType.EXCHANGE,
        AfterSalesType.RETURN_REFUND,
    ]
    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("reason")
    @classmethod
    def reason_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("reason 不能为空")
        return value


class AfterSalesCaseCreated(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_item_id: int
    type: AfterSalesType
    status: AfterSalesStatus
    reason: str
    warranty_resolution: WarrantyResolution | None


class AfterSalesCaseRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    order_item_id: int
    type: AfterSalesType
    reason: str
    status: AfterSalesStatus
    refund_amount: Decimal | None
    warranty_resolution: WarrantyResolution | None
    created_at: datetime
    updated_at: datetime


class AfterSalesCaseListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_item_id: int
    type: AfterSalesType
    status: AfterSalesStatus
    reason: str
    warranty_resolution: WarrantyResolution | None
    created_at: datetime
    order_item: OrderItemRead


class AfterSalesCaseDetail(AfterSalesCaseRead):
    order_item: OrderItemRead
