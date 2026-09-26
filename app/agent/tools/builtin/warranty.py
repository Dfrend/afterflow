"""Confirmed warranty submission as one terminal workflow Tool."""

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.agent.tools.base import Tool, ToolContext, ToolSideEffect
from app.agent.tools.results import ToolResult
from app.core.exceptions import BusinessRuleViolation
from app.schemas.after_sales import EligibilityDecision
from app.services.orders import OrderService
from app.services.warranty_workflows import WarrantyWorkflowService


class SubmitWarrantyServiceArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_item_id: int = Field(gt=0)
    reason: str = Field(min_length=1, max_length=1000)
    handoff_summary: str = Field(min_length=1, max_length=2000)

    @field_validator("reason", "handoff_summary")
    @classmethod
    def nonblank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("内容不能为空")
        return value


class SubmitWarrantyServiceTool(Tool):
    name = "submit_warranty_service"
    description = (
        "Propose a formal WARRANTY_SERVICE application and human handoff for an owned "
        "order item after the user requests submission. First check warranty eligibility "
        "with check_after_sales_eligibility and use relevant troubleshooting knowledge. "
        "Only include troubleshooting steps in reason or handoff_summary if the user "
        "explicitly confirms completing them; do not turn document advice into user history. "
        "Only an explicit confirmation executes this single workflow. ALLOW creates the "
        "case and handoff; MANUAL_REVIEW creates only a handoff; DENY creates neither. "
        "Never claim repair or replacement approval."
    )
    input_model = SubmitWarrantyServiceArguments
    side_effect = ToolSideEffect.WRITE
    requires_confirmation = True
    terminal_on_success = True

    def __init__(self, workflow: WarrantyWorkflowService, orders: OrderService) -> None:
        self.workflow = workflow
        self.orders = orders

    def confirmation_summary(self, context: ToolContext,
                             arguments: SubmitWarrantyServiceArguments) -> str:
        item = self.orders.get_user_order_item(arguments.order_item_id, context.user_id)
        product = item.product
        label = f"{product.name}（{product.model}）" if product.model else product.name
        eligibility = self.workflow.check_eligibility(context.user_id, item.id)
        if eligibility.decision == EligibilityDecision.DENY:
            raise BusinessRuleViolation(eligibility.reason, code="AFTER_SALES_NOT_ELIGIBLE")
        if eligibility.decision == EligibilityDecision.MANUAL_REVIEW:
            return (
                f"订单商品 {label}（商品项 {item.id}）的基础质保资格需人工核实，"
                f"故障描述“{arguments.reason}”。确认仅转交人工核实吗？"
                "当前不会创建正式质保服务申请，也不代表已批准维修或换新。"
            )
        return (
            f"将为订单商品 {label}（商品项 {item.id}）提交正式质保服务申请，"
            f"故障描述“{arguments.reason}”，并转交人工审核。"
            "这不代表已批准维修或换新。确认提交吗？"
        )

    def execute(self, context: ToolContext, arguments: SubmitWarrantyServiceArguments) -> ToolResult:
        result = self.workflow.submit(
            user_id=context.user_id, conversation_id=context.conversation_id,
            **arguments.model_dump(),
        )
        return ToolResult.ok({
            "outcome": result.outcome,
            "case_id": result.case.id if result.case else None,
            "case_status": result.case.status.value if result.case else None,
            "handoff_ticket_id": result.ticket.id,
            "handoff_status": result.ticket.status.value,
            "conversation_status": "HANDOFF_PENDING",
        })

    def confirmation_result_message(self, result: ToolResult) -> str:
        if not result.success:
            return f"未能提交质保服务申请：{result.error.message}。请通过已有渠道联系人工客服核实。"
        if result.data["outcome"] == "MANUAL_REVIEW_HANDOFF":
            return "基础质保资格需要人工核实，尚未创建正式质保服务申请；已转交人工继续处理。"
        return (
            f"质保服务申请已提交，单号 {result.data['case_id']}，"
            "并已转交人工继续处理。维修或换新仍需人工审核。"
        )
