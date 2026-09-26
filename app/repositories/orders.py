from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Order, OrderItem


class OrderRepository:
    """Database access for orders and their display details."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def list_for_user(self, user_id: int) -> list[Order]:
        statement = (
            select(Order)
            .where(Order.user_id == user_id)
            .options(
                selectinload(Order.items).selectinload(OrderItem.product),
            )
            .order_by(Order.created_at.desc(), Order.id.desc())
        )
        return list(self.db.scalars(statement).all())

    def get_by_id(self, order_id: int) -> Order | None:
        statement = (
            select(Order)
            .where(Order.id == order_id)
            .options(
                selectinload(Order.items).selectinload(OrderItem.product),
            )
        )
        return self.db.scalar(statement)

    def get_item_by_id(self, order_item_id: int) -> OrderItem | None:
        return self.db.scalar(
            select(OrderItem).where(OrderItem.id == order_item_id)
            .options(selectinload(OrderItem.product)),
        )
