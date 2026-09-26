from pydantic import BaseModel, ConfigDict, Field

from app.agent.tools.base import Tool, ToolContext, ToolSideEffect
from app.agent.tools.results import ToolResult
from app.schemas.orders import OrderRead
from app.services.orders import OrderService


class NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GetOrderArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: int = Field(gt=0)


def _order_data(order: object) -> dict:
    return OrderRead.model_validate(order).model_dump(mode="json", exclude={"user_id"})


class ListUserOrdersTool(Tool):
    name = "list_user_orders"
    description = "List the current user's orders and their items"
    input_model = NoArguments
    side_effect = ToolSideEffect.READ_ONLY
    requires_confirmation = False
    terminal_on_success = False

    def __init__(self, service: OrderService) -> None:
        self.service = service

    def execute(self, context: ToolContext, arguments: NoArguments) -> ToolResult:
        return ToolResult.ok([_order_data(order) for order in self.service.list_user_orders(context.user_id)])


class GetOrderTool(Tool):
    name = "get_order"
    description = "Get an order owned by the current user"
    input_model = GetOrderArguments
    side_effect = ToolSideEffect.READ_ONLY
    requires_confirmation = False
    terminal_on_success = False

    def __init__(self, service: OrderService) -> None:
        self.service = service

    def execute(self, context: ToolContext, arguments: GetOrderArguments) -> ToolResult:
        order = self.service.get_user_order(arguments.order_id, context.user_id)
        return ToolResult.ok(_order_data(order))
