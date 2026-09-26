from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError

from app.core.exceptions import BusinessRuleViolation, DuplicateRequest, ResourceNotFound
from app.models import ConversationStatus, HandoffReason, HandoffStatus, HandoffTicket
from app.repositories.conversations import ConversationRepository
from app.repositories.handoffs import HandoffRepository
from app.repositories.support_agents import SupportAgentRepository


class HandoffService:
    def __init__(self, repository: HandoffRepository, conversations: ConversationRepository,
                 support_agents: SupportAgentRepository | None = None) -> None:
        self.repository = repository
        self.conversations = conversations
        self.support_agents = support_agents or SupportAgentRepository(repository.db)
        self.db = repository.db

    def request_handoff(
        self,
        conversation_id: int,
        reason: HandoffReason,
        summary: str,
        related_order_item_id: int | None = None,
        related_after_sales_case_id: int | None = None,
        *,
        commit: bool = True,
    ) -> HandoffTicket:
        summary = summary.strip()
        if not summary:
            raise BusinessRuleViolation("转人工摘要不能为空", code="HANDOFF_SUMMARY_EMPTY")
        try:
            conversation = self.conversations.lock(conversation_id)
            if conversation is None:
                raise ResourceNotFound("会话不存在", code="CONVERSATION_NOT_FOUND")
            if self.repository.get_for_conversation(conversation_id):
                raise DuplicateRequest("该会话已创建转人工工单", code="HANDOFF_ALREADY_EXISTS")
            if conversation.status != ConversationStatus.AGENT_ACTIVE:
                raise BusinessRuleViolation("当前会话状态不能请求转人工", code="HANDOFF_STATE_INVALID")
            if related_order_item_id is not None and self.repository.get_order_item(related_order_item_id) is None:
                raise ResourceNotFound("订单商品项不存在", code="ORDER_ITEM_NOT_FOUND")
            if related_after_sales_case_id is not None and self.repository.get_after_sales_case(related_after_sales_case_id) is None:
                raise ResourceNotFound("售后记录不存在", code="AFTER_SALES_CASE_NOT_FOUND")
            if related_order_item_id is not None:
                item = self.repository.get_order_item(related_order_item_id)
                if item.order.user_id != conversation.user_id:
                    raise BusinessRuleViolation("关联订单商品不属于会话用户", code="HANDOFF_RELATED_RESOURCE_INVALID")
            if related_after_sales_case_id is not None:
                case = self.repository.get_after_sales_case(related_after_sales_case_id)
                if case.user_id != conversation.user_id or (related_order_item_id is not None and case.order_item_id != related_order_item_id):
                    raise BusinessRuleViolation("关联售后记录与会话不一致", code="HANDOFF_RELATED_RESOURCE_INVALID")
            ticket = HandoffTicket(conversation_id=conversation_id, status=HandoffStatus.PENDING,
                                   reason=reason, summary=summary, related_order_item_id=related_order_item_id,
                                   related_after_sales_case_id=related_after_sales_case_id)
            self.repository.add(ticket)
            conversation.status = ConversationStatus.HANDOFF_PENDING
            conversation.updated_at = datetime.now(timezone.utc)
            if commit:
                self.db.commit()
                self.db.refresh(ticket)
            else:
                self.db.flush()
            return ticket
        except IntegrityError as exc:
            self.db.rollback()
            if "handoff_tickets.conversation_id" in str(exc.orig) or "handoff_tickets_conversation_id_key" in str(exc.orig):
                raise DuplicateRequest("该会话已创建转人工工单", code="HANDOFF_ALREADY_EXISTS") from exc
            raise
        except Exception:
            self.db.rollback()
            raise

    def accept_handoff(self, ticket_id: int, support_agent_id: int) -> HandoffTicket:
        if self.support_agents.get(support_agent_id) is None:
            raise ResourceNotFound("客服身份不存在", code="SUPPORT_AGENT_NOT_FOUND")
        return self._transition(ticket_id, ConversationStatus.HANDOFF_PENDING, HandoffStatus.PENDING,
                                ConversationStatus.HUMAN_ACTIVE, HandoffStatus.PROCESSING,
                                support_agent_id=support_agent_id)

    def close_handoff(
        self, ticket_id: int, resolution_summary: str, *, commit: bool = True
    ) -> HandoffTicket:
        resolution_summary = resolution_summary.strip()
        if not resolution_summary:
            raise BusinessRuleViolation("处理结果摘要不能为空", code="HANDOFF_RESOLUTION_SUMMARY_EMPTY")
        return self._transition(ticket_id, ConversationStatus.HUMAN_ACTIVE, HandoffStatus.PROCESSING,
                                ConversationStatus.CLOSED, HandoffStatus.CLOSED,
                                resolution_summary=resolution_summary, commit=commit)

    def _transition(self, ticket_id: int, expected_conversation: ConversationStatus,
                    expected_ticket: HandoffStatus, next_conversation: ConversationStatus,
                    next_ticket: HandoffStatus, *, support_agent_id: int | None = None,
                    resolution_summary: str | None = None, commit: bool = True) -> HandoffTicket:
        try:
            ticket = self.repository.get(ticket_id)
            if ticket is None:
                raise ResourceNotFound("转人工工单不存在", code="HANDOFF_NOT_FOUND")
            conversation = self.conversations.lock(ticket.conversation_id)
            self.db.refresh(ticket)
            if conversation.status != expected_conversation or ticket.status != expected_ticket:
                raise BusinessRuleViolation("转人工工单状态不允许该操作", code="HANDOFF_STATE_INVALID")
            now = datetime.now(timezone.utc)
            ticket.status = next_ticket
            conversation.status = next_conversation
            conversation.updated_at = now
            if next_ticket == HandoffStatus.PROCESSING:
                ticket.accepted_at = now
                ticket.support_agent_id = support_agent_id
            else:
                ticket.resolution_summary = resolution_summary
                ticket.closed_at = now
                conversation.closed_at = now
            if commit:
                self.db.commit()
            else:
                self.db.flush()
            return ticket
        except Exception:
            self.db.rollback()
            raise
