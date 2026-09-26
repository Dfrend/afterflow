from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agent.tools.base import Tool, ToolContext, ToolSideEffect
from app.agent.tools.results import ToolResult
from app.models.enums import AfterSalesType
from app.schemas.after_sales import AfterSalesCaseDetail, AfterSalesCaseListItem
from app.services.after_sales import AfterSalesService


class NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GetAfterSalesCaseArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: int = Field(gt=0)


class CheckEligibilityArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_item_id: int = Field(gt=0)
    after_sales_type: Literal["REFUND", "EXCHANGE", "RETURN_REFUND", "WARRANTY_SERVICE"]


class ListAfterSalesCasesTool(Tool):
    name = "list_after_sales_cases"
    description = "List the current user's after-sales cases"
    input_model = NoArguments
    side_effect = ToolSideEffect.READ_ONLY
    requires_confirmation = False
    terminal_on_success = False

    def __init__(self, service: AfterSalesService) -> None:
        self.service = service

    def execute(self, context: ToolContext, arguments: NoArguments) -> ToolResult:
        cases = self.service.list_user_cases(context.user_id)
        return ToolResult.ok([
            AfterSalesCaseListItem.model_validate(case).model_dump(mode="json") for case in cases
        ])


class GetAfterSalesCaseTool(Tool):
    name = "get_after_sales_case"
    description = "Get an after-sales case owned by the current user"
    input_model = GetAfterSalesCaseArguments
    side_effect = ToolSideEffect.READ_ONLY
    requires_confirmation = False
    terminal_on_success = False

    def __init__(self, service: AfterSalesService) -> None:
        self.service = service

    def execute(self, context: ToolContext, arguments: GetAfterSalesCaseArguments) -> ToolResult:
        case = self.service.get_user_case(arguments.case_id, context.user_id)
        return ToolResult.ok(AfterSalesCaseDetail.model_validate(case).model_dump(mode="json", exclude={"user_id"}))


class CheckAfterSalesEligibilityTool(Tool):
    name = "check_after_sales_eligibility"
    description = (
        "Check application eligibility for an order item. For WARRANTY_SERVICE, also returns "
        "the Service-determined basic warranty period status and expiration. "
        "Application DENY (for example, an existing case) does not mean the warranty expired. "
        "Use this tool for warranty-period questions; never calculate from dates or warranty_months."
    )
    input_model = CheckEligibilityArguments
    side_effect = ToolSideEffect.READ_ONLY
    requires_confirmation = False
    terminal_on_success = False

    def __init__(self, service: AfterSalesService) -> None:
        self.service = service

    def execute(self, context: ToolContext, arguments: CheckEligibilityArguments) -> ToolResult:
        result = self.service.check_eligibility(
            context.user_id,
            arguments.order_item_id,
            AfterSalesType(arguments.after_sales_type),
        )
        if arguments.after_sales_type == "WARRANTY_SERVICE":
            return ToolResult.ok({
                "warranty_period_status": result.warranty_period_status.value,
                "warranty_expires_at": (
                    result.warranty_expires_at.isoformat() if result.warranty_expires_at else None
                ),
                "application_eligibility": result.decision.value,
                "application_reason": result.reason,
            })
        return ToolResult.ok(result.model_dump(mode="json", exclude_none=True))
