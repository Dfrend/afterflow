from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AfterSalesCase, HandoffTicket, OrderItem


class HandoffRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, ticket_id: int) -> HandoffTicket | None:
        return self.db.get(HandoffTicket, ticket_id)

    def get_for_conversation(self, conversation_id: int) -> HandoffTicket | None:
        return self.db.scalar(select(HandoffTicket).where(HandoffTicket.conversation_id == conversation_id))

    def get_order_item(self, order_item_id: int) -> OrderItem | None:
        return self.db.get(OrderItem, order_item_id)

    def get_after_sales_case(self, case_id: int) -> AfterSalesCase | None:
        return self.db.get(AfterSalesCase, case_id)

    def add(self, ticket: HandoffTicket) -> None:
        self.db.add(ticket)
