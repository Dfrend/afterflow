"""One confirmed warranty action composed from existing business services.

The caller must hold the outer transaction used by ConfirmationExecutionService.
The existing Services commit only their Session savepoints inside that boundary.
"""

from dataclasses import dataclass

from sqlalchemy.engine import Connection

from app.core.exceptions import BusinessRuleViolation
from app.models import AfterSalesCase, AfterSalesType, HandoffReason, HandoffTicket
from app.schemas.after_sales import EligibilityDecision, EligibilityResult
from app.services.after_sales import AfterSalesService
from app.repositories.confirmations import ConfirmationRepository
from app.repositories.conversations import MessageRepository
from app.services.conversations import ConversationService
from app.services.handoffs import HandoffService
from app.services.handoff_workflows import HandoffWorkflowService


class WarrantyWorkflowFailed(RuntimeError):
    """Force the confirmed action's outer transaction to roll back."""


@dataclass(frozen=True)
class WarrantyWorkflowResult:
    outcome: str
    case: AfterSalesCase | None
    ticket: HandoffTicket


class WarrantyWorkflowService:
    def __init__(
        self,
        after_sales: AfterSalesService,
        handoffs: HandoffService,
        handoff_workflow: HandoffWorkflowService | None = None,
        *,
        initiating_confirmation_id: int | None = None,
    ) -> None:
        self.after_sales = after_sales
        self.handoffs = handoffs
        self.handoff_workflow = handoff_workflow or HandoffWorkflowService(
            handoffs,
            ConversationService(
                handoffs.conversations, MessageRepository(handoffs.db)
            ),
            ConfirmationRepository(handoffs.db),
        )
        self.initiating_confirmation_id = initiating_confirmation_id

    def check_eligibility(self, user_id: int, order_item_id: int) -> EligibilityResult:
        return self.after_sales.check_eligibility(
            user_id, order_item_id, AfterSalesType.WARRANTY_SERVICE,
        )

    def submit(self, *, user_id: int, conversation_id: int, order_item_id: int,
               reason: str, handoff_summary: str) -> WarrantyWorkflowResult:
        db = self.after_sales.repository.db
        bind = db.get_bind()
        if (not isinstance(bind, Connection) or not bind.in_transaction()
                or db.join_transaction_mode != "create_savepoint"):
            raise WarrantyWorkflowFailed("Warranty workflow requires an outer transaction")
        eligibility = self.check_eligibility(user_id, order_item_id)
        if eligibility.decision == EligibilityDecision.DENY:
            raise BusinessRuleViolation(eligibility.reason, code="AFTER_SALES_NOT_ELIGIBLE")
        if eligibility.decision == EligibilityDecision.MANUAL_REVIEW:
            handoff = self.handoff_workflow.request_handoff(
                user_id=user_id,
                conversation_id=conversation_id,
                reason=HandoffReason.MANUAL_REVIEW,
                summary=handoff_summary,
                related_order_item_id=order_item_id,
                initiating_confirmation_id=self.initiating_confirmation_id,
            )
            return WarrantyWorkflowResult(
                "MANUAL_REVIEW_HANDOFF", None, handoff.ticket
            )

        case = self.after_sales.create_warranty_case(user_id, order_item_id, reason)
        try:
            handoff = self.handoff_workflow.request_handoff(
                user_id=user_id,
                conversation_id=conversation_id,
                reason=HandoffReason.USER_REQUEST,
                summary=handoff_summary,
                related_order_item_id=order_item_id,
                related_after_sales_case_id=case.id,
                initiating_confirmation_id=self.initiating_confirmation_id,
            )
        except Exception as exc:
            # A case has already been staged in the caller's outer transaction.
            # Do not let ToolRegistry turn this into a commit-able ToolResult.
            raise WarrantyWorkflowFailed("Warranty handoff failed") from exc
        return WarrantyWorkflowResult("WARRANTY_SUBMITTED", case, handoff.ticket)
