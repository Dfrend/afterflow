from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agent.tools.base import Tool, ToolContext, ToolSideEffect
from app.agent.tools.results import ToolResult
from app.schemas.knowledge import KnowledgeDocumentRead, KnowledgeType
from app.services.knowledge import KnowledgeService
from app.services.products import ProductService


class GetRelatedKnowledgeArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int | None = Field(default=None, gt=0)
    knowledge_type: Literal[
        "RETURN_POLICY", "WARRANTY_POLICY", "PRODUCT_MANUAL", "TROUBLESHOOTING", "FAQ"
    ] | None = None


class GetRelatedKnowledgeTool(Tool):
    name = "get_related_knowledge"
    description = (
        "Get product-related policy, manual, and troubleshooting documents. "
        "For a fault, use returned TROUBLESHOOTING steps only; if no document covers "
        "the symptom, state the gap instead of inventing repair or diagnostic steps. "
        "These development documents are not official brand guidance."
    )
    input_model = GetRelatedKnowledgeArguments
    side_effect = ToolSideEffect.READ_ONLY
    requires_confirmation = False
    terminal_on_success = False

    def __init__(self, products: ProductService, knowledge: KnowledgeService) -> None:
        self.products = products
        self.knowledge = knowledge

    def execute(self, context: ToolContext, arguments: GetRelatedKnowledgeArguments) -> ToolResult:
        category = brand = None
        if arguments.product_id is not None:
            product = self.products.get_product(arguments.product_id)
            category = product.category
            brand = product.brand
        documents = self.knowledge.get_related_knowledge(
            category=category,
            brand=brand,
            product_id=arguments.product_id,
            type=KnowledgeType(arguments.knowledge_type) if arguments.knowledge_type else None,
        )
        return ToolResult.ok([
            KnowledgeDocumentRead.model_validate(document).model_dump(mode="json")
            for document in documents
        ])
