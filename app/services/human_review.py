from sqlalchemy.exc import IntegrityError

from app.core.exceptions import (
    BusinessRuleViolation,
    DuplicateRequest,
    PermissionDenied,
    ResourceNotFound,
)
from app.models import (
    AfterSalesCase,
    AfterSalesStatus,
    AfterSalesType,
    Conversation,
    ConversationStatus,
    HandoffReason,
    HandoffStatus,
    HandoffTicket,
    Message,
    WarrantyResolution,
)
from app.repositories.after_sales import AfterSalesRepository
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.repositories.handoffs import HandoffRepository
from app.services.conversations import ConversationService
from app.services.handoffs import HandoffService
from app.services.orders import OrderService
from app.services.support_agents import SupportAgentService


class HumanReviewService:
    """Human-side orchestration for human handoff and review workflows."""

    def __init__(
        self,
        handoffs: HandoffRepository,
        messages: MessageRepository,
        handoff_service: HandoffService,
        conversation_service: ConversationService,
        support_agents: SupportAgentService,
        conversations: ConversationRepository,
        after_sales: AfterSalesRepository,
        orders: OrderService,
    ) -> None:
        self.handoffs = handoffs
        self.messages = messages
        self.handoff_service = handoff_service
        self.conversation_service = conversation_service
        self.support_agents = support_agents
        self.conversations = conversations
        self.after_sales = after_sales
        self.orders = orders
        self.db = conversation_service.db

    def list_handoffs(self, support_agent_id: int) -> list[HandoffTicket]:
        self.support_agents.get_support_agent(support_agent_id)
        return self.handoffs.list_for_support_agent_with_details(support_agent_id)

    def get_handoff(self, ticket_id: int, support_agent_id: int) -> HandoffTicket:
        self.support_agents.get_support_agent(support_agent_id)
        ticket = self.handoffs.get_with_details(ticket_id)
        if ticket is None:
            raise ResourceNotFound("转人工工单不存在", code="HANDOFF_NOT_FOUND")
        if ticket.status != HandoffStatus.PENDING and ticket.support_agent_id != support_agent_id:
            raise PermissionDenied("无权查看该转人工工单", code="HANDOFF_ACCESS_DENIED")
        return ticket

    def accept_handoff(self, ticket_id: int, support_agent_id: int) -> HandoffTicket:
        self.support_agents.get_support_agent(support_agent_id)
        self.handoff_service.accept_handoff(ticket_id, support_agent_id)
        ticket = self.handoffs.get_with_details(ticket_id)
        if ticket is None:
            raise ResourceNotFound("转人工工单不存在", code="HANDOFF_NOT_FOUND")
        return ticket

    def list_conversation_messages(
        self, ticket_id: int, support_agent_id: int
    ) -> list[Message]:
        ticket = self._get_assigned_active_ticket(ticket_id, support_agent_id)
        return self.messages.list_for_conversation(ticket.conversation_id)

    def add_human_message(
        self, ticket_id: int, support_agent_id: int, content: str
    ) -> Message:
        ticket = self._get_assigned_active_ticket(ticket_id, support_agent_id)
        return self.conversation_service.add_human_message(ticket.conversation_id, content)

    def approve_warranty_case(
        self,
        ticket_id: int,
        support_agent_id: int,
        resolution: WarrantyResolution,
        review_note: str,
    ) -> tuple[AfterSalesCase, Message]:
        if resolution not in {WarrantyResolution.REPAIR, WarrantyResolution.REPLACEMENT}:
            raise BusinessRuleViolation("质保处理方式无效", code="WARRANTY_RESOLUTION_INVALID")
        return self._decide_warranty_case(
            ticket_id,
            support_agent_id,
            review_note,
            status=AfterSalesStatus.PROCESSING,
            resolution=resolution,
        )

    def reject_warranty_case(
        self,
        ticket_id: int,
        support_agent_id: int,
        review_note: str,
    ) -> tuple[AfterSalesCase, Message]:
        return self._decide_warranty_case(
            ticket_id,
            support_agent_id,
            review_note,
            status=AfterSalesStatus.REJECTED,
            resolution=None,
        )

    def approve_manual_warranty_eligibility(
        self,
        ticket_id: int,
        support_agent_id: int,
        reason: str,
    ) -> tuple[AfterSalesCase, Message]:
        reason = reason.strip()
        if not reason or len(reason) > 1000:
            raise BusinessRuleViolation(
                "质保原因长度必须为 1 至 1000 字符",
                code="INVALID_AFTER_SALES_REASON",
            )
        order_item_id: int | None = None
        try:
            ticket, conversation = self._lock_active_ticket(
                ticket_id, support_agent_id
            )
            order_item_id = ticket.related_order_item_id
            self._require_manual_review_ticket(ticket)
            if ticket.related_order_item_id is None:
                raise BusinessRuleViolation(
                    "人工质保核实工单缺少订单商品", code="MANUAL_WARRANTY_ORDER_ITEM_REQUIRED"
                )

            locked_item = self.after_sales.get_order_item_for_update(
                ticket.related_order_item_id
            )
            if locked_item is None:
                raise ResourceNotFound(
                    "订单商品项不存在", code="ORDER_ITEM_NOT_FOUND"
                )
            # Keep order ownership decisions in OrderService, even though the
            # repository lock is held to serialize duplicate case creation.
            owned_item = self.orders.get_user_order_item(
                locked_item.id, conversation.user_id
            )
            if self.after_sales.list_effective_cases_for_order_item(owned_item.id):
                raise DuplicateRequest(
                    "该订单商品已有有效售后申请",
                    code="DUPLICATE_AFTER_SALES_CASE",
                    details={"order_item_id": owned_item.id},
                )

            case = AfterSalesCase(
                user_id=conversation.user_id,
                order_item_id=owned_item.id,
                type=AfterSalesType.WARRANTY_SERVICE,
                reason=reason,
                status=AfterSalesStatus.PENDING,
                warranty_resolution=None,
            )
            self.after_sales.add_case(case)
            self.db.flush()
            ticket.related_after_sales_case_id = case.id
            message = self.conversation_service.add_system_message(
                conversation.id,
                f"人工核实质保基础资格通过，已建立待审核的质保申请。申请说明：{reason}",
                commit=False,
            )
            self.db.commit()
            self.db.refresh(case)
            self.db.refresh(message)
            return case, message
        except IntegrityError as exc:
            self.db.rollback()
            if "uq_after_sales_cases_order_item_effective" in str(exc.orig):
                raise DuplicateRequest(
                    "该订单商品已有有效售后申请",
                    code="DUPLICATE_AFTER_SALES_CASE",
                    details={"order_item_id": order_item_id},
                ) from exc
            raise
        except Exception:
            self.db.rollback()
            raise

    def reject_manual_warranty_eligibility(
        self,
        ticket_id: int,
        support_agent_id: int,
        review_note: str,
    ) -> HandoffTicket:
        review_note = review_note.strip()
        if not review_note:
            raise BusinessRuleViolation(
                "人工审核说明不能为空", code="WARRANTY_REVIEW_NOTE_EMPTY"
            )
        try:
            ticket, conversation = self._lock_active_ticket(
                ticket_id, support_agent_id
            )
            self._require_manual_review_ticket(ticket)
            if ticket.related_after_sales_case_id is not None:
                raise BusinessRuleViolation(
                    "人工核实工单不应关联正式售后申请",
                    code="MANUAL_WARRANTY_STATE_INVALID",
                )
            summary = f"人工核实未通过。审核说明：{review_note}"
            self.conversation_service.add_system_message(
                conversation.id, summary, commit=False
            )
            self.handoff_service.close_handoff(
                ticket.id, summary, commit=False
            )
            self.db.commit()
            result = self.handoffs.get_with_details(ticket.id)
            if result is None:
                raise ResourceNotFound(
                    "转人工工单不存在", code="HANDOFF_NOT_FOUND"
                )
            return result
        except Exception:
            self.db.rollback()
            raise

    def close_handoff(
        self,
        ticket_id: int,
        support_agent_id: int,
        resolution_summary: str,
    ) -> HandoffTicket:
        resolution_summary = resolution_summary.strip()
        if not resolution_summary:
            raise BusinessRuleViolation(
                "处理结果摘要不能为空",
                code="HANDOFF_RESOLUTION_SUMMARY_EMPTY",
            )
        try:
            ticket, _conversation = self._lock_active_ticket(
                ticket_id, support_agent_id
            )
            if ticket.related_after_sales_case_id is not None:
                case = self.after_sales.get_for_update(
                    ticket.related_after_sales_case_id
                )
                if case is None:
                    raise ResourceNotFound(
                        "售后记录不存在", code="AFTER_SALES_CASE_NOT_FOUND"
                    )
                if (
                    case.type == AfterSalesType.WARRANTY_SERVICE
                    and case.status == AfterSalesStatus.PENDING
                    and case.warranty_resolution is None
                ):
                    raise BusinessRuleViolation(
                        "质保申请尚未完成审核，不能关闭工单",
                        code="WARRANTY_REVIEW_REQUIRED",
                    )

            self.handoff_service.close_handoff(
                ticket.id, resolution_summary, commit=False
            )
            self.db.commit()
            result = self.handoffs.get_with_details(ticket.id)
            if result is None:
                raise ResourceNotFound(
                    "转人工工单不存在", code="HANDOFF_NOT_FOUND"
                )
            return result
        except Exception:
            self.db.rollback()
            raise

    @staticmethod
    def _require_manual_review_ticket(ticket: HandoffTicket) -> None:
        if ticket.reason != HandoffReason.MANUAL_REVIEW:
            raise BusinessRuleViolation(
                "当前工单不是人工质保核实任务",
                code="MANUAL_WARRANTY_STATE_INVALID",
            )
        if ticket.related_after_sales_case_id is not None:
            raise BusinessRuleViolation(
                "人工核实工单不应关联正式售后申请",
                code="MANUAL_WARRANTY_STATE_INVALID",
            )

    def _decide_warranty_case(
        self,
        ticket_id: int,
        support_agent_id: int,
        review_note: str,
        *,
        status: AfterSalesStatus,
        resolution: WarrantyResolution | None,
    ) -> tuple[AfterSalesCase, Message]:
        review_note = review_note.strip()
        if not review_note:
            raise BusinessRuleViolation(
                "人工审核说明不能为空", code="WARRANTY_REVIEW_NOTE_EMPTY"
            )
        try:
            ticket, conversation = self._lock_active_ticket(ticket_id, support_agent_id)
            if ticket.related_after_sales_case_id is None:
                raise BusinessRuleViolation(
                    "工单未关联售后申请", code="HANDOFF_CASE_REQUIRED"
                )
            case = self.after_sales.get_for_update(ticket.related_after_sales_case_id)
            if case is None:
                raise ResourceNotFound(
                    "售后记录不存在", code="AFTER_SALES_CASE_NOT_FOUND"
                )
            if case.user_id != conversation.user_id:
                raise BusinessRuleViolation(
                    "工单关联售后申请与会话用户不一致",
                    code="HANDOFF_CASE_MISMATCH",
                )
            if (
                ticket.related_order_item_id is not None
                and case.order_item_id != ticket.related_order_item_id
            ):
                raise BusinessRuleViolation(
                    "工单关联售后申请与订单商品不一致",
                    code="HANDOFF_CASE_MISMATCH",
                )
            if case.type != AfterSalesType.WARRANTY_SERVICE:
                raise BusinessRuleViolation(
                    "人工质保审核仅支持质保申请", code="WARRANTY_CASE_REQUIRED"
                )
            if case.status != AfterSalesStatus.PENDING or case.warranty_resolution is not None:
                raise BusinessRuleViolation(
                    "质保申请当前状态不能审核", code="WARRANTY_CASE_STATE_INVALID"
                )

            case.status = status
            case.warranty_resolution = resolution
            if status == AfterSalesStatus.PROCESSING:
                decision = (
                    "已通过，已决定进入维修处理"
                    if resolution == WarrantyResolution.REPAIR
                    else "已通过，已决定进入换新处理"
                )
            else:
                decision = "未通过"
            message = self.conversation_service.add_system_message(
                conversation.id,
                f"人工质保审核{decision}。审核说明：{review_note}",
                commit=False,
            )
            self.db.commit()
            self.db.refresh(case)
            self.db.refresh(message)
            return case, message
        except Exception:
            self.db.rollback()
            raise

    def _lock_active_ticket(
        self, ticket_id: int, support_agent_id: int
    ) -> tuple[HandoffTicket, Conversation]:
        self.support_agents.get_support_agent(support_agent_id)
        ticket = self.handoffs.get(ticket_id)
        if ticket is None:
            raise ResourceNotFound("转人工工单不存在", code="HANDOFF_NOT_FOUND")
        conversation = self.conversations.lock(ticket.conversation_id)
        if conversation is None:
            raise ResourceNotFound("会话不存在", code="CONVERSATION_NOT_FOUND")
        ticket = self.handoffs.get_fresh(ticket_id)
        if ticket is None:
            raise ResourceNotFound("转人工工单不存在", code="HANDOFF_NOT_FOUND")
        if ticket.support_agent_id != support_agent_id:
            raise PermissionDenied(
                "当前客服未接管该转人工工单", code="HANDOFF_ASSIGNEE_REQUIRED"
            )
        if ticket.status != HandoffStatus.PROCESSING:
            raise BusinessRuleViolation(
                "转人工工单当前状态不能执行该操作", code="HANDOFF_STATE_INVALID"
            )
        if conversation.status != ConversationStatus.HUMAN_ACTIVE:
            raise BusinessRuleViolation(
                "会话当前状态不允许人工处理", code="CONVERSATION_STATE_INVALID"
            )
        return ticket, conversation

    def _get_assigned_active_ticket(
        self, ticket_id: int, support_agent_id: int
    ) -> HandoffTicket:
        self.support_agents.get_support_agent(support_agent_id)
        ticket = self.handoffs.get_with_details(ticket_id)
        if ticket is None:
            raise ResourceNotFound("转人工工单不存在", code="HANDOFF_NOT_FOUND")
        if ticket.support_agent_id != support_agent_id:
            raise PermissionDenied(
                "当前客服未接管该转人工工单", code="HANDOFF_ASSIGNEE_REQUIRED"
            )
        if ticket.status != HandoffStatus.PROCESSING:
            raise BusinessRuleViolation(
                "转人工工单当前状态不能发送人工消息", code="HANDOFF_STATE_INVALID"
            )
        if ticket.conversation.status != ConversationStatus.HUMAN_ACTIVE:
            raise BusinessRuleViolation(
                "会话当前状态不允许人工消息", code="CONVERSATION_STATE_INVALID"
            )
        return ticket
