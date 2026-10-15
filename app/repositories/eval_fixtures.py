"""Repository operations for isolated Eval-only fixture data and cleanup."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.evals.dataset import ExistingAfterSalesCaseRecipe
from app.models import (
    AfterSalesCase, AfterSalesStatus, AfterSalesType, AgentRun, AgentStep,
    ConfirmationExecution, ConfirmationRequest, Conversation, GuardEvent,
    HandoffTicket, Message, Order, OrderItem, OrderStatus, Product,
    ProviderAttempt, ToolObservation, User,
)


class EvalFixtureRepository:
    """Database access owned by the Eval fixture lifecycle."""

    def __init__(self, db: Session):
        self.db = db

    def create_disposable_order(
        self,
        *,
        user_name: str,
        product: Product,
        delivered_days_ago: int,
        item_count: int,
        warranty_provider: str | None = None,
        warranty_months: int | None = None,
        store_key: str | None = None,
        existing_case: ExistingAfterSalesCaseRecipe | None = None,
    ) -> tuple[User, Order, list[OrderItem], list[int]]:
        now = datetime.now(timezone.utc)
        user = User(name=user_name)
        price = Decimal(str(product.price))
        order = Order(
            user=user,
            status=OrderStatus.DELIVERED,
            total_amount=price * item_count,
            paid_at=now - timedelta(days=delivered_days_ago + 2),
            shipped_at=now - timedelta(days=delivered_days_ago + 1),
            delivered_at=now - timedelta(days=delivered_days_ago),
        )
        items = [
            OrderItem(
                order=order, product=product, quantity=1, unit_price=price,
                warranty_provider=warranty_provider,
                warranty_months=warranty_months,
                store_key=store_key,
            )
            for _ in range(item_count)
        ]
        self.db.add_all([user, order, *items])
        self.db.flush()
        existing_case_ids: list[int] = []
        if existing_case is not None:
            for item in items:
                case_type = AfterSalesType(existing_case.type)
                case = AfterSalesCase(
                    user=user,
                    order_item=item,
                    type=case_type,
                    status=AfterSalesStatus(existing_case.status),
                    reason="T37 isolated duplicate-request fixture",
                    refund_amount=price if case_type in {
                        AfterSalesType.REFUND, AfterSalesType.RETURN_REFUND
                    } else None,
                )
                self.db.add(case)
                self.db.flush()
                existing_case_ids.append(case.id)
        return user, order, items, existing_case_ids

    def delete_case_artifacts(
        self,
        *,
        conversation_id: int | None,
        owned_user_id: int | None,
    ) -> None:
        conversation_ids = [conversation_id] if conversation_id is not None else []
        run_ids: list[int] = []
        confirmation_ids: list[int] = []
        order_ids: list[int] = []

        if conversation_ids:
            run_ids = list(self.db.scalars(
                select(AgentRun.id).where(AgentRun.conversation_id.in_(conversation_ids))
            ))
            confirmation_ids = list(self.db.scalars(
                select(ConfirmationRequest.id).where(
                    ConfirmationRequest.conversation_id.in_(conversation_ids)
                )
            ))

        if run_ids or confirmation_ids:
            execution_filters = []
            if run_ids:
                execution_filters.append(ConfirmationExecution.source_agent_run_id.in_(run_ids))
            if confirmation_ids:
                execution_filters.append(
                    ConfirmationExecution.confirmation_request_id.in_(confirmation_ids)
                )
            self.db.execute(delete(ConfirmationExecution).where(or_(*execution_filters)))

        if run_ids:
            self.db.execute(delete(ToolObservation).where(ToolObservation.run_id.in_(run_ids)))
            self.db.execute(delete(GuardEvent).where(GuardEvent.run_id.in_(run_ids)))
            self.db.execute(delete(ProviderAttempt).where(ProviderAttempt.run_id.in_(run_ids)))
            self.db.execute(delete(AgentStep).where(AgentStep.run_id.in_(run_ids)))

        if conversation_ids:
            self.db.execute(delete(HandoffTicket).where(
                HandoffTicket.conversation_id.in_(conversation_ids)
            ))
            self.db.execute(delete(ConfirmationRequest).where(
                ConfirmationRequest.conversation_id.in_(conversation_ids)
            ))
            self.db.execute(delete(AgentRun).where(AgentRun.conversation_id.in_(conversation_ids)))
            self.db.execute(delete(Message).where(Message.conversation_id.in_(conversation_ids)))
            self.db.execute(delete(Conversation).where(Conversation.id.in_(conversation_ids)))

        if owned_user_id is not None:
            order_ids = list(self.db.scalars(
                select(Order.id).where(Order.user_id == owned_user_id)
            ))
            if order_ids:
                item_ids = select(OrderItem.id).where(OrderItem.order_id.in_(order_ids))
                self.db.execute(delete(AfterSalesCase).where(
                    AfterSalesCase.user_id == owned_user_id
                ))
                self.db.execute(delete(OrderItem).where(OrderItem.id.in_(item_ids)))
                self.db.execute(delete(Order).where(Order.id.in_(order_ids)))
            else:
                self.db.execute(delete(AfterSalesCase).where(
                    AfterSalesCase.user_id == owned_user_id
                ))
            self.db.execute(delete(User).where(User.id == owned_user_id))
