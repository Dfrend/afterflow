"""Opt-in end-to-end acceptance against the configured PostgreSQL Seed data.

Run with AFTERFLOW_RUN_POSTGRES_ACCEPTANCE=1 after starting PostgreSQL and
initializing Seed data. A surrounding transaction rolls back test records.
"""

import os
import json
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import PermissionDenied
from app.agent.llm.fake import FakeLLMClient
from app.agent.tools import Tool, ToolContext, ToolRegistry, ToolResult, ToolSideEffect
from app.agent.tools.builtin import register_action_tools
from app.agent.types import LLMResponse, ToolCall
from pydantic import BaseModel, ConfigDict
from app.db.session import engine, get_db
from app.db.migrations import upgrade_legacy_schema
from app.main import app
from app.models import (
    AfterSalesCase,
    AfterSalesStatus,
    AfterSalesType,
    Order,
    OrderItem,
    OrderStatus,
    Product,
    User,
    ConversationStatus, HandoffReason, HandoffStatus,
    Message,
    ConfirmationRequest, ConfirmationStatus,
)
from app.repositories.confirmations import ConfirmationRepository
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.repositories.handoffs import HandoffRepository
from app.services.warranty_workflows import WarrantyWorkflowService
from app.services.conversations import ConversationService
from app.services.confirmations import ConfirmationService
from app.services.handoffs import HandoffService
from app.repositories.after_sales import AfterSalesRepository
from app.repositories.orders import OrderRepository
from app.repositories.products import ProductRepository
from app.schemas.after_sales import EligibilityDecision
from app.scripts.seed import PRODUCTS, USER_NAMES
from app.services.after_sales import AfterSalesService
from app.services.knowledge import KnowledgeService
from app.services.orders import OrderService
from app.services.products import ProductService


@unittest.skipUnless(
    os.getenv("AFTERFLOW_RUN_POSTGRES_ACCEPTANCE") == "1",
    "set AFTERFLOW_RUN_POSTGRES_ACCEPTANCE=1 to run PostgreSQL acceptance",
)
class PostgreSQLSeedAcceptanceTests(unittest.TestCase):
    def test_warranty_workflow_is_atomic_in_postgres(self) -> None:
        connection = engine.connect()
        outer = connection.begin()
        factory = sessionmaker(bind=connection, expire_on_commit=False,
                               join_transaction_mode="create_savepoint")
        marker = "T11 Warranty acceptance"
        try:
            with factory() as db:
                user = User(name=marker)
                product = Product(name="T11 Test Earbuds", category="Electronics",
                                  price=Decimal("99.00"), warranty_months=12)
                order = Order(user=user, status=OrderStatus.DELIVERED,
                              total_amount=Decimal("99.00"),
                              delivered_at=datetime.now(timezone.utc) - timedelta(days=30))
                item = OrderItem(order=order, product=product, quantity=1,
                                 unit_price=Decimal("99.00"))
                db.add_all((user, product, order, item))
                db.commit()
                conversations_repo = ConversationRepository(db)
                conversation = ConversationService(
                    conversations_repo, MessageRepository(db)).create_conversation(user.id)
                orders = OrderService(OrderRepository(db))
                products = ProductService(ProductRepository(db))
                after_sales = AfterSalesService(AfterSalesRepository(db), orders, products)
                handoffs = HandoffService(HandoffRepository(db), conversations_repo)
                result = WarrantyWorkflowService(after_sales, handoffs).submit(
                    user_id=user.id, conversation_id=conversation.id,
                    order_item_id=item.id, reason="左耳无声", handoff_summary="转人工审核质保",
                )
                self.assertEqual(result.outcome, "WARRANTY_SUBMITTED")
                self.assertEqual(result.case.type, AfterSalesType.WARRANTY_SERVICE)
                self.assertEqual(result.case.status, AfterSalesStatus.PENDING)
                self.assertIsNone(result.case.warranty_resolution)
                self.assertEqual(result.ticket.status, HandoffStatus.PENDING)
                self.assertEqual(result.ticket.related_after_sales_case_id, result.case.id)
                db.refresh(conversation)
                self.assertEqual(conversation.status, ConversationStatus.HANDOFF_PENDING)
        finally:
            if outer.is_active:
                outer.rollback()
            connection.close()
        with engine.connect() as check:
            self.assertIsNone(check.scalar(select(User.id).where(User.name == marker)))

    def test_confirmed_action_tool_in_postgres_transaction(self) -> None:
        connection = engine.connect()
        outer = connection.begin()
        factory = sessionmaker(bind=connection, expire_on_commit=False,
                               join_transaction_mode="create_savepoint")
        try:
            with factory() as db:
                user = User(name="T9 Action acceptance")
                product = Product(name="T9 Test Product", category="Electronics",
                                  price=Decimal("80.00"), warranty_months=12)
                order = Order(user=user, status=OrderStatus.DELIVERED,
                              total_amount=Decimal("80.00"))
                item = OrderItem(order=order, product=product, quantity=1,
                                 unit_price=Decimal("80.00"))
                db.add_all([user, product, order, item])
                db.commit()
                conversation_repo = ConversationRepository(db)
                conversations = ConversationService(conversation_repo, MessageRepository(db))
                conversation = conversations.create_conversation(user.id)
                orders = OrderService(OrderRepository(db))
                products = ProductService(ProductRepository(db))
                after_sales = AfterSalesService(AfterSalesRepository(db), orders, products)
                tools = ToolRegistry()
                register_action_tools(tools, order_service=orders, after_sales_service=after_sales)
                confirmations = ConfirmationService(ConfirmationRepository(db), conversation_repo, tools)
                arguments = {"order_item_id": item.id, "after_sales_type": "REFUND", "reason": "Test request"}
                pending = confirmations.create_request(conversation.id, user.id,
                                                       "create_self_service_case", arguments,
                                                       "Test confirmation")
                self.assertEqual(pending.status, ConfirmationStatus.PENDING)
                result = tools.execute("create_self_service_case",
                                       ToolContext(user_id=user.id, conversation_id=conversation.id),
                                       dict(pending.arguments))
                self.assertTrue(result.success, result)
                executed = confirmations.mark_executed(pending.id)
                self.assertEqual(executed.status, ConfirmationStatus.EXECUTED)
                case = db.get(AfterSalesCase, result.data["id"])
                self.assertEqual((case.user_id, case.order_item_id, case.type, case.status),
                                 (user.id, item.id, AfterSalesType.REFUND, AfterSalesStatus.PENDING))
        finally:
            if outer.is_active:
                outer.rollback()
            connection.close()
        with engine.connect() as check:
            self.assertIsNone(check.scalar(select(User.id).where(User.name == "T9 Action acceptance")))

    def test_confirmation_core_in_postgres(self) -> None:
        class Arguments(BaseModel):
            model_config = ConfigDict(extra="forbid")
            reference: str

        class TestWrite(Tool):
            name = "postgres_confirmation_test"
            description = "Acceptance-only synthetic action"
            input_model = Arguments
            side_effect = ToolSideEffect.WRITE
            requires_confirmation = True

            def execute(self, context: ToolContext, arguments: Arguments) -> ToolResult:
                raise AssertionError("T8 must not execute write Tools")

        connection = engine.connect()
        outer = connection.begin()
        factory = sessionmaker(bind=connection, expire_on_commit=False,
                               join_transaction_mode="create_savepoint")
        try:
            with factory() as db:
                user = User(name="Confirmation acceptance")
                db.add(user)
                db.commit()
                conversations_repo = ConversationRepository(db)
                conversation = ConversationService(conversations_repo, MessageRepository(db)).create_conversation(user.id)
                registry = ToolRegistry()
                registry.register(TestWrite())
                service = ConfirmationService(ConfirmationRepository(db), conversations_repo, registry)
                request = service.create_request(conversation.id, user.id, TestWrite.name,
                                                 {"reference": "seed"}, "Synthetic confirmation")
                self.assertEqual(request.status, ConfirmationStatus.PENDING)
                self.assertEqual(request.arguments, {"reference": "seed"})
                self.assertEqual(db.get(ConfirmationRequest, request.id).tool_name, TestWrite.name)
                self.assertEqual(service.cancel(request.id, user.id).status, ConfirmationStatus.CANCELLED)
                self.assertIsNotNone(request.resolved_at)
        finally:
            if outer.is_active:
                outer.rollback()
            connection.close()
        with engine.connect() as check:
            self.assertIsNone(check.scalar(select(User.id).where(User.name == "Confirmation acceptance")))

    def test_agent_api_reads_seed_orders_without_leaving_records(self) -> None:
        marker = "T7 PostgreSQL Agent acceptance"
        connection = engine.connect()
        outer = connection.begin()
        factory = sessionmaker(bind=connection, expire_on_commit=False,
                               join_transaction_mode="create_savepoint")
        original_overrides = app.dependency_overrides.copy()
        try:
            with factory() as setup:
                user = setup.scalar(select(User).where(User.name == USER_NAMES["alice"]))
                self.assertIsNotNone(user, "run `python -m app.scripts.seed` first")
                user_id = user.id
                service = ConversationService(ConversationRepository(setup), MessageRepository(setup))
                active = service.get_active_conversation(user_id)
                conversation_id = active.id if active else service.create_conversation(user_id).id
                setup.rollback()

            def override_db():
                with factory() as db:
                    yield db

            app.dependency_overrides[get_db] = override_db
            llm = FakeLLMClient([
                LLMResponse(tool_call=ToolCall(id="seed-orders", name="list_user_orders", arguments={})),
                LLMResponse(final_answer="已查询您的订单。"),
            ])
            with patch("app.api.conversations.DeepSeekLLMClient", return_value=llm):
                with TestClient(app) as client:
                    response = client.post(
                        f"/conversations/{conversation_id}/messages",
                        headers={"X-User-Id": str(user_id)}, json={"content": marker},
                    )
            self.assertEqual(response.status_code, 201, response.text)
            body = response.json()
            self.assertEqual(body["user_message"]["content"], marker)
            self.assertEqual(body["output_messages"][0]["content"], "已查询您的订单。")
            self.assertEqual(body["conversation_status"], "AGENT_ACTIVE")
            tool_result = json.loads(llm.calls[1].messages[-1].content)
            self.assertTrue(tool_result["success"])
            self.assertGreater(len(tool_result["data"]), 0)
            self.assertTrue(all(order["items"] for order in tool_result["data"]))
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(original_overrides)
            if outer.is_active:
                outer.rollback()
            connection.close()
        with engine.connect() as check:
            self.assertEqual(check.scalar(select(Message.id).where(Message.content == marker)), None)

    def test_conversation_core_transaction_in_postgres(self) -> None:
        connection = engine.connect()
        outer = connection.begin()
        try:
            factory = sessionmaker(bind=connection, expire_on_commit=False,
                                   join_transaction_mode="create_savepoint")
            with factory() as db:
                user = User(name="Conversation acceptance")
                db.add(user)
                db.commit()
                conversations = ConversationRepository(db)
                service = ConversationService(conversations, MessageRepository(db))
                handoff = HandoffService(HandoffRepository(db), conversations)
                conversation = service.create_conversation(user.id)
                message = service.add_user_message(conversation.id, user.id, "hello")
                self.assertEqual(message.sequence_no, 1)
                ticket = handoff.request_handoff(conversation.id, HandoffReason.USER_REQUEST, "need help")
                self.assertEqual((conversation.status, ticket.status),
                                 (ConversationStatus.HANDOFF_PENDING, HandoffStatus.PENDING))
                handoff.accept_handoff(ticket.id)
                handoff.close_handoff(ticket.id)
                self.assertEqual((conversation.status, ticket.status),
                                 (ConversationStatus.CLOSED, HandoffStatus.CLOSED))
        finally:
            outer.rollback()
            connection.close()

    def test_legacy_warranty_values_upgrade_idempotently(self) -> None:
        with engine.connect() as connection:
            transaction = connection.begin()
            try:
                seeded = connection.execute(text(
                    "SELECT id, status, warranty_resolution FROM after_sales_cases "
                    "WHERE type = 'WARRANTY_SERVICE' ORDER BY id"
                )).all()
                self.assertEqual(len(seeded), 2, "Seed should contain two warranty cases")
                self.assertEqual({(row.status, row.warranty_resolution) for row in seeded},
                                 {("PROCESSING", "REPAIR"), ("PENDING", None)})
                rows = [row.id for row in seeded]
                connection.execute(text('ALTER TABLE after_sales_cases DROP CONSTRAINT after_sales_type'))
                connection.execute(text(
                    "UPDATE after_sales_cases SET type = 'WARRANTY_REPAIR', warranty_resolution = NULL WHERE id = :id"
                ), {"id": rows[0]})
                # A current WARRANTY_SERVICE row must retain its existing resolution.
                current_resolution = connection.execute(text(
                    "SELECT warranty_resolution FROM after_sales_cases WHERE id = :id"
                ), {"id": rows[1]}).scalar_one()
                upgrade_legacy_schema(connection)
                self.assertEqual(connection.execute(text(
                    "SELECT warranty_resolution FROM after_sales_cases WHERE id = :id"
                ), {"id": rows[1]}).scalar_one(), current_resolution)
                connection.execute(text('ALTER TABLE after_sales_cases DROP CONSTRAINT after_sales_type'))
                connection.execute(text('ALTER TABLE after_sales_cases DROP CONSTRAINT warranty_resolution'))
                connection.execute(text('ALTER TABLE after_sales_cases DROP COLUMN warranty_resolution'))
                connection.execute(text(
                    "UPDATE after_sales_cases SET type = 'WARRANTY_REPAIR' WHERE id = :id"
                ), {"id": rows[0]})
                connection.execute(text(
                    "UPDATE after_sales_cases SET type = 'WARRANTY_REPLACEMENT' WHERE id = :id"
                ), {"id": rows[1]})
                upgrade_legacy_schema(connection)
                upgrade_legacy_schema(connection)
                upgraded = connection.execute(text(
                    "SELECT type, warranty_resolution FROM after_sales_cases WHERE id IN (:first, :second) ORDER BY id"
                ), {"first": rows[0], "second": rows[1]}).all()
                self.assertEqual(upgraded, [("WARRANTY_SERVICE", "REPAIR"), ("WARRANTY_SERVICE", "REPLACEMENT")])
                self.assertEqual(connection.execute(text(
                    "SELECT COUNT(*) FROM after_sales_cases WHERE type = 'WARRANTY_SERVICE'"
                )).scalar_one(), 2)
            finally:
                transaction.rollback()

    def test_seed_account_completes_business_flow_in_postgres(self) -> None:
        connection = engine.connect()
        outer_transaction = connection.begin()
        factory = sessionmaker(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        setup_session = factory()
        original_overrides = app.dependency_overrides.copy()
        item_ids: dict[str, int] = {}
        after_sales_ids: list[int] = []
        try:
            owner = setup_session.scalar(
                select(User).where(User.name == USER_NAMES["alice"])
            )
            other_user = setup_session.scalar(
                select(User).where(User.name == USER_NAMES["bob"])
            )
            product = setup_session.scalar(
                select(Product).where(Product.name == PRODUCTS["earbuds"]["name"])
            )
            self.assertIsNotNone(owner, "run `python -m app.scripts.seed` first")
            self.assertIsNotNone(other_user, "run `python -m app.scripts.seed` first")
            self.assertIsNotNone(product, "run `python -m app.scripts.seed` first")

            now = datetime.now(timezone.utc).replace(microsecond=0)

            def add_order(
                user: User,
                *,
                status: OrderStatus,
                delivered_at: datetime | None,
            ) -> int:
                order = Order(
                    user=user,
                    status=status,
                    total_amount=Decimal(str(product.price)),
                    created_at=now - timedelta(days=3),
                    paid_at=now - timedelta(days=3),
                    shipped_at=(now - timedelta(days=2)) if delivered_at else None,
                    delivered_at=delivered_at,
                )
                order.items.append(
                    OrderItem(
                        product=product,
                        quantity=1,
                        unit_price=Decimal(str(product.price)),
                    )
                )
                setup_session.add(order)
                setup_session.flush()
                return order.items[0].id

            item_ids["recent"] = add_order(
                owner,
                status=OrderStatus.DELIVERED,
                delivered_at=now - timedelta(days=1),
            )
            item_ids["manual_review"] = add_order(
                owner,
                status=OrderStatus.DELIVERED,
                delivered_at=now - timedelta(days=10),
            )
            item_ids["expired_warranty"] = add_order(
                owner,
                status=OrderStatus.DELIVERED,
                delivered_at=now - timedelta(days=400),
            )
            item_ids["undelivered"] = add_order(
                owner,
                status=OrderStatus.SHIPPED,
                delivered_at=None,
            )
            other_order = setup_session.scalar(
                select(Order).where(Order.user_id == other_user.id).order_by(Order.id)
            )
            self.assertIsNotNone(other_order, "Seed Bob order is missing")
            setup_session.commit()

            def override_get_db():
                with factory() as db:
                    yield db

            app.dependency_overrides[get_db] = override_get_db
            headers = {"X-User-Id": str(owner.id)}
            with TestClient(app) as client:
                health_response = client.get("/health")
                self.assertEqual(health_response.status_code, 200)
                self.assertEqual(health_response.json()["database"], "ok")

                orders_response = client.get("/orders", headers=headers)
                self.assertEqual(orders_response.status_code, 200)
                orders = orders_response.json()
                recent_order = next(
                    order
                    for order in orders
                    if order["items"][0]["id"] == item_ids["recent"]
                )
                self.assertTrue(
                    all(
                        recent_order[field]
                        for field in ("created_at", "paid_at", "delivered_at")
                    )
                )
                self.assertEqual(
                    recent_order["status"],
                    OrderStatus.DELIVERED.value,
                )
                self.assertEqual(
                    client.get(f"/orders/{other_order.id}", headers=headers).status_code,
                    403,
                )

                item = recent_order["items"][0]
                product_response = client.get(f"/products/{item['product_id']}")
                self.assertEqual(product_response.status_code, 200)
                product_data = product_response.json()
                for field in ("name", "brand", "model", "category", "warranty_months"):
                    self.assertEqual(product_data[field], getattr(product, field))

                with factory() as db:
                    service = AfterSalesService(
                        AfterSalesRepository(db),
                        OrderService(OrderRepository(db)),
                        ProductService(ProductRepository(db)),
                    )
                    for case_type in AfterSalesType:
                        self.assertEqual(
                            service.check_eligibility(
                                owner.id,
                                item_ids["recent"],
                                case_type,
                                now=now,
                            ).decision,
                            EligibilityDecision.ALLOW,
                        )
                    self.assertEqual(
                        service.check_eligibility(
                            owner.id,
                            item_ids["manual_review"],
                            AfterSalesType.RETURN_REFUND,
                            now=now,
                        ).decision,
                        EligibilityDecision.MANUAL_REVIEW,
                    )
                    self.assertEqual(
                        service.check_eligibility(
                            owner.id,
                            item_ids["expired_warranty"],
                            AfterSalesType.WARRANTY_SERVICE,
                            now=now,
                        ).decision,
                        EligibilityDecision.DENY,
                    )
                    self.assertEqual(
                        service.check_eligibility(
                            owner.id,
                            item_ids["undelivered"],
                            AfterSalesType.REFUND,
                            now=now,
                        ).decision,
                        EligibilityDecision.DENY,
                    )
                    with self.assertRaises(PermissionDenied):
                        service.list_open_cases_for_order_item(
                            other_user.id,
                            item_ids["recent"],
                        )

                related = KnowledgeService().get_related_knowledge(
                    category=product_data["category"],
                    brand=product_data["brand"],
                    product_id=product_data["id"],
                )
                self.assertEqual(
                    {document.scope.value for document in related},
                    {"GENERAL", "CATEGORY", "BRAND", "PRODUCT"},
                )

                create_response = client.post(
                    "/after-sales",
                    headers=headers,
                    json={
                        "order_item_id": item_ids["recent"],
                        "after_sales_type": AfterSalesType.RETURN_REFUND.value,
                        "reason": "PostgreSQL Seed acceptance test",
                    },
                )
                self.assertEqual(create_response.status_code, 201, create_response.text)
                created = create_response.json()
                after_sales_ids.append(created["id"])
                self.assertEqual(created["status"], AfterSalesStatus.PENDING.value)

                list_response = client.get("/after-sales", headers=headers)
                self.assertEqual(list_response.status_code, 200)
                listed = next(
                    case for case in list_response.json() if case["id"] == created["id"]
                )
                self.assertEqual(listed["order_item"]["product"]["brand"], product_data["brand"])
                self.assertIsNotNone(listed["created_at"])

                detail_response = client.get(
                    f"/after-sales/{created['id']}",
                    headers=headers,
                )
                self.assertEqual(detail_response.status_code, 200)
                self.assertEqual(detail_response.json()["id"], created["id"])

                self.assertEqual(
                    client.post(
                        "/after-sales",
                        headers=headers,
                        json={
                            "order_item_id": item_ids["recent"],
                            "after_sales_type": AfterSalesType.REFUND.value,
                            "reason": "duplicate acceptance request",
                        },
                    ).status_code,
                    409,
                )

                manual_create = client.post(
                    "/after-sales",
                    headers=headers,
                    json={
                        "order_item_id": item_ids["manual_review"],
                        "after_sales_type": AfterSalesType.RETURN_REFUND.value,
                        "reason": "Manual review acceptance request",
                    },
                )
                self.assertEqual(manual_create.status_code, 201, manual_create.text)
                self.assertEqual(
                    manual_create.json()["status"],
                    AfterSalesStatus.PENDING.value,
                )
                after_sales_ids.append(manual_create.json()["id"])

                denied_create = client.post(
                    "/after-sales",
                    headers=headers,
                    json={
                        "order_item_id": item_ids["undelivered"],
                        "after_sales_type": AfterSalesType.REFUND.value,
                        "reason": "Undelivered order acceptance request",
                    },
                )
                self.assertEqual(denied_create.status_code, 422)
                self.assertEqual(
                    denied_create.json()["error"]["code"],
                    "AFTER_SALES_NOT_ELIGIBLE",
                )
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(original_overrides)
            setup_session.close()
            if outer_transaction.is_active:
                outer_transaction.rollback()
            connection.close()


if __name__ == "__main__":
    unittest.main()
