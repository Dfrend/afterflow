from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models import AfterSalesCase, Conversation, HandoffStatus, HandoffTicket, OrderItem


class HandoffRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, ticket_id: int) -> HandoffTicket | None:
        return self.db.get(HandoffTicket, ticket_id)

    def get_fresh(self, ticket_id: int) -> HandoffTicket | None:
        return self.db.scalar(
            select(HandoffTicket).where(HandoffTicket.id == ticket_id)
            .execution_options(populate_existing=True)
        )

    def get_with_details(self, ticket_id: int) -> HandoffTicket | None:
        return self.db.scalar(
            select(HandoffTicket)
            .where(HandoffTicket.id == ticket_id)
            .options(*self._detail_options())
        )

    def list_for_support_agent_with_details(self, support_agent_id: int) -> list[HandoffTicket]:
        visible_to_agent = or_(
            HandoffTicket.status == HandoffStatus.PENDING,
            and_(
                HandoffTicket.status == HandoffStatus.PROCESSING,
                HandoffTicket.support_agent_id == support_agent_id,
            ),
        )
        return list(
            self.db.scalars(
                select(HandoffTicket)
                .where(visible_to_agent)
                .options(*self._detail_options())
                .order_by(HandoffTicket.created_at, HandoffTicket.id)
            )
        )

    @staticmethod
    def _detail_options():
        return (
            selectinload(HandoffTicket.conversation).selectinload(Conversation.messages),
            selectinload(HandoffTicket.related_order_item).selectinload(OrderItem.product),
            selectinload(HandoffTicket.related_order_item).selectinload(OrderItem.order),
            selectinload(HandoffTicket.related_after_sales_case)
            .selectinload(AfterSalesCase.order_item)
            .selectinload(OrderItem.product),
            selectinload(HandoffTicket.support_agent),
        )

    def get_for_conversation(self, conversation_id: int) -> HandoffTicket | None:
        return self.db.scalar(select(HandoffTicket).where(HandoffTicket.conversation_id == conversation_id))

    def get_order_item(self, order_item_id: int) -> OrderItem | None:
        return self.db.get(OrderItem, order_item_id)

    def get_after_sales_case(self, case_id: int) -> AfterSalesCase | None:
        return self.db.get(AfterSalesCase, case_id)

    def add(self, ticket: HandoffTicket) -> None:
        self.db.add(ticket)
