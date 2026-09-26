from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.agent.tools.base import Tool, ToolContext, ToolSideEffect
from app.agent.tools.results import ToolResult
from app.schemas.after_sales import AfterSalesCaseCreate, AfterSalesCaseCreated
from app.services.after_sales import AfterSalesService
from app.services.orders import OrderService


AFTER_SALES_LABELS = {
    "REFUND": "退款",
    "EXCHANGE": "换货",
    "RETURN_REFUND": "退货退款",
}


class CreateSelfServiceCaseArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_item_id: int = Field(gt=0)
    after_sales_type: Literal["REFUND", "EXCHANGE", "RETURN_REFUND"]
    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("reason 不能为空")
        return value


class CreateSelfServiceCaseTool(Tool):
    name = "create_self_service_case"
    description = (
        "Propose a REFUND, EXCHANGE, or RETURN_REFUND after-sales application for one "
        "owned order item. First call check_after_sales_eligibility for the same "
        "order_item_id and after_sales_type, and use its Service decision. "
        "This writes only after explicit user confirmation. "
        "The Service decides eligibility and duplicate requests; do not promise approval or refund."
    )
    input_model = CreateSelfServiceCaseArguments
    side_effect = ToolSideEffect.WRITE
    requires_confirmation = True
    terminal_on_success = False

    def __init__(self, after_sales: AfterSalesService, orders: OrderService) -> None:
        self.after_sales = after_sales
        self.orders = orders

    def confirmation_summary(self, context: ToolContext, arguments: CreateSelfServiceCaseArguments) -> str:
        item = self.orders.get_user_order_item(arguments.order_item_id, context.user_id)
        product_name = item.product.name
        product_model = item.product.model
        product_label = f"{product_name}（{product_model}）" if product_model else product_name
        return (
            f"将为订单商品 {product_label}（商品项 {item.id}）提交"
            f"{AFTER_SALES_LABELS[arguments.after_sales_type]}申请，"
            f"原因“{arguments.reason}”。确认提交吗？"
        )

    def execute(self, context: ToolContext, arguments: CreateSelfServiceCaseArguments) -> ToolResult:
        case = self.after_sales.create_self_service_case(
            context.user_id,
            AfterSalesCaseCreate(**arguments.model_dump()),
        )
        return ToolResult.ok(AfterSalesCaseCreated.model_validate(case).model_dump(mode="json"))

    def confirmation_result_message(self, result: ToolResult) -> str:
        if not result.success:
            return f"未能创建售后申请：{result.error.message}。如有疑问，请通过已有渠道联系人工客服。"
        case = result.data
        return (
            f"售后申请已创建，单号 {case['id']}，类型为{AFTER_SALES_LABELS[case['type']]}，"
            "当前状态为待处理。申请结果与后续处理仍需审核，请留意售后记录。"
        )
