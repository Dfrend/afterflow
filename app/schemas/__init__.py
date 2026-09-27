"""Pydantic request and response schemas."""

from app.schemas.after_sales import (
    AfterSalesCaseCreate,
    AfterSalesCaseCreated,
    AfterSalesCaseDetail,
    AfterSalesCaseListItem,
    AfterSalesCaseRead,
    EligibilityDecision,
    EligibilityResult,
    WarrantyPeriodStatus,
)
from app.schemas.orders import OrderItemRead, OrderRead, ProductSummary
from app.schemas.products import ProductRead
from app.schemas.knowledge import KnowledgeDocumentRead, KnowledgeScope, KnowledgeType
from app.schemas.confirmations import ConfirmationAction, ConfirmationRead, PendingConfirmationRead
from app.schemas.dev import DevIdentitiesRead, DevIdentityRead
from app.schemas.conversations import ConfirmationExecutionRead

__all__ = [
    "AfterSalesCaseCreate",
    "AfterSalesCaseCreated",
    "AfterSalesCaseDetail",
    "AfterSalesCaseListItem",
    "AfterSalesCaseRead",
    "EligibilityDecision",
    "EligibilityResult",
    "WarrantyPeriodStatus",
    "OrderItemRead",
    "OrderRead",
    "ProductSummary",
    "ProductRead",
    "KnowledgeDocumentRead",
    "KnowledgeScope",
    "KnowledgeType",
    "ConfirmationAction",
    "ConfirmationRead",
    "PendingConfirmationRead",
    "DevIdentitiesRead",
    "DevIdentityRead",
    "ConfirmationExecutionRead",
]
