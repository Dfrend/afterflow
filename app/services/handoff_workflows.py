"""Atomic application workflows for creating human handoffs."""

from dataclasses import dataclass
from datetime import datetime, timezone

from app.core.exceptions import PermissionDenied, ResourceNotFound
from app.models import (
    ConfirmationStatus,
    HandoffOrigin,
    HandoffReason,
    HandoffTicket,
    Message,
)
from app.repositories.confirmations import ConfirmationRepository
from app.services.conversations import ConversationService
from app.services.handoffs import HandoffService


@dataclass(frozen=True)
class HandoffWorkflowResult:
    ticket: HandoffTicket
    system_message: Message | None


class HandoffWorkflowService:
    """Create a Handoff and clean up stale confirmations in one transaction."""

    def __init__(
        self,
        handoffs: HandoffService,
        conversations: ConversationService,
        confirmations: ConfirmationRepository,
    ) -> None:
        self.handoffs = handoffs
        self.conversations = conversations
        self.confirmations = confirmations
        self.db = handoffs.db

    def request_handoff(
        self,
        *,
        user_id: int,
        conversation_id: int,
        reason: HandoffReason,
        summary: str,
        related_order_item_id: int | None = None,
        related_after_sales_case_id: int | None = None,
        initiating_confirmation_id: int | None = None,
        system_message: str | None = None,
        origin: HandoffOrigin | None = None,
        source_agent_run_id: int | None = None,
        source_agent_step_no: int | None = None,
    ) -> HandoffWorkflowResult:
        """Cancel an older pending Confirmation and create the Handoff atomically.

        ``initiating_confirmation_id`` is reserved for the confirmed warranty
        workflow: that Confirmation is the action that creates the Handoff and
        is marked EXECUTED by its owning outer transaction.
        """
        try:
            conversation = self.handoffs.conversations.lock(conversation_id)
            if conversation is None:
                raise ResourceNotFound("会话不存在", code="CONVERSATION_NOT_FOUND")
            if conversation.user_id != user_id:
                raise PermissionDenied(
                    "无权请求该会话转人工", code="CONVERSATION_ACCESS_DENIED"
                )

            pending = self.confirmations.get_pending(conversation_id)
            if pending is not None and pending.id != initiating_confirmation_id:
                pending.status = ConfirmationStatus.CANCELLED
                pending.resolved_at = datetime.now(timezone.utc)

            ticket = self.handoffs.request_handoff(
                conversation_id,
                reason,
                summary,
                related_order_item_id=related_order_item_id,
                related_after_sales_case_id=related_after_sales_case_id,
                commit=False,
            )
            source_confirmation = (
                self.confirmations.get(initiating_confirmation_id)
                if initiating_confirmation_id is not None else None
            )
            ticket.origin = origin or (
                HandoffOrigin.CONFIRMATION_WORKFLOW if initiating_confirmation_id is not None
                else HandoffOrigin.OTHER
            )
            ticket.source_confirmation_id = initiating_confirmation_id
            ticket.source_agent_run_id = source_agent_run_id or (
                source_confirmation.source_agent_run_id if source_confirmation is not None else None
            )
            ticket.source_agent_step_no = source_agent_step_no if source_agent_run_id is not None else (
                source_confirmation.source_agent_step_no if source_confirmation is not None else None
            )
            message = None
            if system_message is not None:
                message = self.conversations.add_system_message(
                    conversation_id, system_message, commit=False
                )
                ticket.system_message_id = message.id

            self.db.commit()
            self.db.refresh(ticket)
            if message is not None:
                self.db.refresh(message)
            return HandoffWorkflowResult(ticket=ticket, system_message=message)
        except Exception:
            self.db.rollback()
            raise
