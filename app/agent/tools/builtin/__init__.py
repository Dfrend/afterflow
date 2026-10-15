"""Registration of built-in Service adapters."""

from app.agent.tools.builtin.after_sales import (
    CheckAfterSalesEligibilityTool,
    GetAfterSalesCaseTool,
    ListAfterSalesCasesTool,
)
from app.agent.tools.builtin.actions import CreateSelfServiceCaseTool
from app.agent.tools.builtin.handoff import RequestHandoffTool
from app.agent.tools.builtin.knowledge import GetRelatedKnowledgeTool, SearchKnowledgeTool
from app.agent.tools.builtin.warranty import SubmitWarrantyServiceTool
from app.agent.tools.builtin.orders import GetOrderTool, ListUserOrdersTool
from app.agent.tools.builtin.products import GetProductTool
from app.agent.tools.registry import ToolRegistry
from app.services.after_sales import AfterSalesService
from app.services.knowledge import KnowledgeService
from app.services.knowledge_retrieval import KnowledgeRetrievalService
from app.services.orders import OrderService
from app.services.products import ProductService
from app.services.handoff_workflows import HandoffWorkflowService
from app.services.warranty_workflows import WarrantyWorkflowService


def register_read_only_tools(
    registry: ToolRegistry,
    *,
    order_service: OrderService,
    product_service: ProductService,
    after_sales_service: AfterSalesService,
    knowledge_service: KnowledgeService,
    knowledge_retrieval_service: KnowledgeRetrievalService,
) -> None:
    """Register built-in read-only adapters using supplied Service instances."""
    for tool in (
        ListUserOrdersTool(order_service),
        GetOrderTool(order_service),
        GetProductTool(product_service),
        ListAfterSalesCasesTool(after_sales_service),
        GetAfterSalesCaseTool(after_sales_service),
        CheckAfterSalesEligibilityTool(after_sales_service),
        GetRelatedKnowledgeTool(product_service, order_service, knowledge_service),
        SearchKnowledgeTool(knowledge_retrieval_service),
    ):
        registry.register(tool)


def register_action_tools(
    registry: ToolRegistry, *, order_service: OrderService, after_sales_service: AfterSalesService,
    warranty_workflow: WarrantyWorkflowService | None = None,
) -> None:
    registry.register(CreateSelfServiceCaseTool(after_sales_service, order_service))
    if warranty_workflow is not None:
        registry.register(SubmitWarrantyServiceTool(warranty_workflow, order_service))


def register_control_tools(
    registry: ToolRegistry,
    *,
    handoff_workflow: HandoffWorkflowService,
) -> None:
    """Register the explicitly supported terminal Handoff Control Tool."""
    registry.register(RequestHandoffTool(handoff_workflow))


__all__ = [
    "register_read_only_tools",
    "register_action_tools",
    "register_control_tools",
]
