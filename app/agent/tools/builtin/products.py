from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.agent.tools.base import Tool, ToolContext, ToolSideEffect
from app.agent.tools.results import ToolResult
from app.services.products import ProductService


class GetProductArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int = Field(gt=0)


class ProductToolData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    brand: str | None
    model: str | None
    category: str
    price: Decimal
    warranty_months: int | None


class GetProductTool(Tool):
    name = "get_product"
    description = "Get product details including price and basic warranty duration"
    input_model = GetProductArguments
    side_effect = ToolSideEffect.READ_ONLY
    requires_confirmation = False
    terminal_on_success = False

    def __init__(self, service: ProductService) -> None:
        self.service = service

    def execute(self, context: ToolContext, arguments: GetProductArguments) -> ToolResult:
        product = self.service.get_product(arguments.product_id)
        return ToolResult.ok(ProductToolData.model_validate(product).model_dump(mode="json"))
