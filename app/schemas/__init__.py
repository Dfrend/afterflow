"""Pydantic request and response schemas."""

from app.schemas.after_sales import (
    AfterSalesCaseCreate,
    AfterSalesCaseCreated,
    AfterSalesCaseDetail,
    AfterSalesCaseListItem,
    AfterSalesCaseRead,
    EligibilityDecision,
    EligibilityResult,
)
from app.schemas.orders import OrderItemRead, OrderRead, ProductSummary
from app.schemas.products import ProductRead
from app.schemas.knowledge import KnowledgeDocumentRead, KnowledgeScope, KnowledgeType

__all__ = [
    "AfterSalesCaseCreate",
    "AfterSalesCaseCreated",
    "AfterSalesCaseDetail",
    "AfterSalesCaseListItem",
    "AfterSalesCaseRead",
    "EligibilityDecision",
    "EligibilityResult",
    "OrderItemRead",
    "OrderRead",
    "ProductSummary",
    "ProductRead",
    "KnowledgeDocumentRead",
    "KnowledgeScope",
    "KnowledgeType",
]
