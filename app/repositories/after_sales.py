from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import AfterSalesCase, AfterSalesStatus, OrderItem


class AfterSalesRepository:
    """Database access for after-sales cases and their order-item context."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_order_item(self, order_item_id: int) -> OrderItem | None:
        statement = select(OrderItem).where(OrderItem.id == order_item_id)
        return self.db.scalar(statement)

    def get_order_item_for_update(self, order_item_id: int) -> OrderItem | None:
        """Lock an order item to serialize after-sales creation for that item."""
        statement = (
            select(OrderItem)
            .where(OrderItem.id == order_item_id)
            .with_for_update()
        )
        return self.db.scalar(statement)

    def list_cases_for_order_item(self, order_item_id: int) -> list[AfterSalesCase]:
        statement = select(AfterSalesCase).where(
            AfterSalesCase.order_item_id == order_item_id
        )
        return list(self.db.scalars(statement).all())

    def get_for_update(self, case_id: int) -> AfterSalesCase | None:
        """Lock a case while a human review decision is being recorded."""
        statement = (
            select(AfterSalesCase)
            .where(AfterSalesCase.id == case_id)
            .with_for_update()
            .options(
                selectinload(AfterSalesCase.order_item).selectinload(OrderItem.product)
            )
        )
        return self.db.scalar(statement)

    def list_effective_cases_for_order_item(
        self,
        order_item_id: int,
    ) -> list[AfterSalesCase]:
        statement = select(AfterSalesCase).where(
            AfterSalesCase.order_item_id == order_item_id,
            AfterSalesCase.status.in_(
                (
                    AfterSalesStatus.PENDING,
                    AfterSalesStatus.PROCESSING,
                    AfterSalesStatus.COMPLETED,
                )
            ),
        )
        return list(self.db.scalars(statement).all())

    def list_cases_for_order_item_by_status(
        self,
        order_item_id: int,
        statuses: tuple[AfterSalesStatus, ...] | frozenset[AfterSalesStatus],
    ) -> list[AfterSalesCase]:
        statement = (
            select(AfterSalesCase)
            .where(
                AfterSalesCase.order_item_id == order_item_id,
                AfterSalesCase.status.in_(statuses),
            )
            .options(
                selectinload(AfterSalesCase.order_item).selectinload(
                    OrderItem.product
                )
            )
            .order_by(AfterSalesCase.created_at.desc(), AfterSalesCase.id.desc())
        )
        return list(self.db.scalars(statement).all())

    def add_case(self, case: AfterSalesCase) -> AfterSalesCase:
        self.db.add(case)
        return case

    def list_for_user(self, user_id: int) -> list[AfterSalesCase]:
        statement = (
            select(AfterSalesCase)
            .where(AfterSalesCase.user_id == user_id)
            .options(
                selectinload(AfterSalesCase.order_item).selectinload(
                    OrderItem.product
                )
            )
            .order_by(AfterSalesCase.created_at.desc(), AfterSalesCase.id.desc())
        )
        return list(self.db.scalars(statement).all())

    def get_by_id(self, case_id: int) -> AfterSalesCase | None:
        statement = (
            select(AfterSalesCase)
            .where(AfterSalesCase.id == case_id)
            .options(
                selectinload(AfterSalesCase.order_item).selectinload(
                    OrderItem.product
                )
            )
        )
        return self.db.scalar(statement)
