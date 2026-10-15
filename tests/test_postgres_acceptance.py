"""Opt-in end-to-end acceptance against the configured PostgreSQL Seed data.

Run with AFTERFLOW_RUN_POSTGRES_ACCEPTANCE=1 after starting PostgreSQL and
initializing Seed data. A surrounding transaction rolls back test records.
"""

import os
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import delete, func, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import BusinessRuleViolation, PermissionDenied
from app.constants import KNOWLEDGE_EMBEDDING_DIMENSIONS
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
    WarrantyProvider,
    Conversation, ConversationStatus, HandoffReason, HandoffStatus,
    Message, MessageSenderType, SupportAgent, WarrantyResolution,
    HandoffTicket,
    ConfirmationRequest, ConfirmationStatus,
)
from app.repositories.confirmations import ConfirmationRepository
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.repositories.handoffs import HandoffRepository
from app.repositories.support_agents import SupportAgentRepository
from app.services.warranty_workflows import WarrantyWorkflowService
from app.services.conversations import ConversationService
from app.services.confirmations import ConfirmationService
from app.services.handoffs import HandoffService
from app.services.human_review import HumanReviewService
from app.repositories.after_sales import AfterSalesRepository
from app.repositories.orders import OrderRepository
from app.repositories.products import ProductRepository
from app.repositories.knowledge_index import KnowledgeIndexRepository
from app.schemas.after_sales import EligibilityDecision
from app.schemas.knowledge import KnowledgeScope, KnowledgeType
from app.schemas.knowledge_retrieval import KnowledgeRetrievalRequest, KnowledgeScopeFilter
from app.scripts.seed import PRODUCTS, USER_NAMES
from app.services.after_sales import AfterSalesService
from app.services.knowledge import KnowledgeService
from app.services.knowledge_embeddings import DeterministicEmbeddingProvider
from app.services.knowledge_index import KnowledgeIndexPipeline
from app.services.knowledge_retrieval import KnowledgeRetrievalService
from app.services.orders import OrderService
from app.services.products import ProductService
from app.services.support_agents import SupportAgentService


@unittest.skipUnless(
    os.getenv("AFTERFLOW_RUN_POSTGRES_ACCEPTANCE") == "1",
    "set AFTERFLOW_RUN_POSTGRES_ACCEPTANCE=1 to run PostgreSQL acceptance",
)
class PostgreSQLSeedAcceptanceTests(unittest.TestCase):
    def test_t42_stable_product_key_and_warranty_data_migration(self) -> None:
        connection = engine.connect()
        outer = connection.begin()
        factory = sessionmaker(
            bind=connection, expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            with factory() as db:
                user = User(name="T42 PostgreSQL identity owner")
                product = Product(
                    name="T42 migration product", brand="Test Brand", model="T42-M1",
                    category="Electronics", price=Decimal("25.00"),
                    knowledge_key="t42_migration_product",
                )
                zero_product = Product(
                    name="T42 zero term product", category="Electronics",
                    price=Decimal("10.00"), knowledge_key="t42_zero_term_product",
                )
                order = Order(
                    user=user, status=OrderStatus.DELIVERED,
                    total_amount=Decimal("25.00"),
                    delivered_at=datetime.now(timezone.utc),
                )
                zero_order = Order(
                    user=user, status=OrderStatus.DELIVERED,
                    total_amount=Decimal("10.00"),
                    delivered_at=datetime.now(timezone.utc),
                )
                item = OrderItem(
                    order=order, product=product, quantity=1,
                    unit_price=Decimal("25.00"),
                )
                zero_item = OrderItem(
                    order=zero_order, product=zero_product, quantity=1,
                    unit_price=Decimal("10.00"),
                )
                db.add_all((user, product, zero_product, order, zero_order, item, zero_item))
                db.commit()
                item_id, zero_item_id = item.id, zero_item.id
                product_id, zero_product_id = product.id, zero_product.id

                with self.assertRaises(IntegrityError):
                    with db.begin_nested():
                        db.add(Product(
                            name="T42 duplicate key", category="Electronics",
                            price=Decimal("1.00"),
                            knowledge_key="t42_migration_product",
                        ))
                        db.flush()

            # Recreate the legacy Product shape so this acceptance exercises key backfill.
            connection.execute(text('DROP INDEX "ix_products_knowledge_key"'))
            connection.execute(text(
                'ALTER TABLE "products" DROP CONSTRAINT '
                '"ck_products_knowledge_key_non_blank"'
            ))
            connection.execute(text('ALTER TABLE "products" DROP COLUMN "knowledge_key"'))
            connection.execute(text(
                'ALTER TABLE "products" ADD COLUMN "warranty_months" INTEGER'
            ))
            connection.execute(text(
                'ALTER TABLE "products" ADD CONSTRAINT '
                '"ck_products_warranty_months_non_negative" '
                'CHECK (warranty_months IS NULL OR warranty_months >= 0)'
            ))
            connection.execute(text(
                "UPDATE products SET warranty_months = 18 WHERE id = :id"
            ), {"id": product_id})
            connection.execute(text(
                "UPDATE products SET warranty_months = 0 WHERE id = :id"
            ), {"id": zero_product_id})

            upgrade_legacy_schema(connection)
            with factory() as db:
                first_key = db.get(Product, product_id).knowledge_key
                zero_key = db.get(Product, zero_product_id).knowledge_key
            upgrade_legacy_schema(connection)

            columns = {column["name"] for column in inspect(connection).get_columns("products")}
            indexes = {
                index["name"]: index
                for index in inspect(connection).get_indexes("products")
            }
            self.assertIn("knowledge_key", columns)
            self.assertNotIn("warranty_months", columns)
            self.assertTrue(indexes["ix_products_knowledge_key"]["unique"])
            with factory() as db:
                migrated = db.get(OrderItem, item_id)
                migrated_zero = db.get(OrderItem, zero_item_id)
                self.assertEqual(db.get(Product, product_id).knowledge_key, first_key)
                self.assertEqual(db.get(Product, zero_product_id).knowledge_key, zero_key)
                self.assertIsNone(migrated.warranty_provider)
                self.assertEqual(migrated.warranty_months, 18)
                self.assertIsNone(migrated.store_key)
                self.assertEqual(migrated_zero.warranty_provider, WarrantyProvider.NONE)
                self.assertEqual(migrated_zero.warranty_months, 0)
                self.assertIsNone(migrated_zero.store_key)

                with self.assertRaises(IntegrityError):
                    with db.begin_nested():
                        db.add(Product(
                            name="T42 post-migration duplicate", category="Electronics",
                            price=Decimal("1.00"), knowledge_key=first_key,
                        ))
                        db.flush()
        finally:
            if outer.is_active:
                outer.rollback()
            connection.close()

    def test_t44_knowledge_index_rebuild_and_pg_indexes(self) -> None:
        from app.db.init_db import init_db

        init_db()
        with engine.connect() as check:
            extension = check.scalar(
                text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
            )
            indexes = set(check.scalars(text(
                "SELECT indexname FROM pg_indexes "
                "WHERE tablename = 'knowledge_chunk_indexes'"
            )).all())
        self.assertEqual(extension, "vector")
        self.assertTrue({
            "ix_kci_lexical_gin", "ix_kci_embedding_hnsw", "ix_kci_knowledge_scope"
        }.issubset(indexes))

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first_path = root / "first.md"
            second_path = root / "second.md"
            first_path.write_text(
                "---\nid: t44_pg_first\ntitle: First\nknowledge_type: FAQ\n"
                "scope: PRODUCT\nscope_key: t44_pg_product\n---\n"
                "# First\n\n## Pairing\n\nBluetooth pairing steps.\n",
                encoding="utf-8",
            )
            second_path.write_text(
                "---\nid: t44_pg_second\ntitle: Second\nknowledge_type: FAQ\n"
                "scope: PRODUCT\nscope_key: t44_pg_product\n---\n"
                "# Second\n\n## Charging\n\nCharging steps.\n",
                encoding="utf-8",
            )
            connection = engine.connect()
            outer = connection.begin()
            factory = sessionmaker(
                bind=connection, expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            )
            try:
                pipeline = KnowledgeIndexPipeline(
                    KnowledgeService(root),
                    KnowledgeIndexRepository(factory),
                    DeterministicEmbeddingProvider(),
                )
                first = pipeline.rebuild_all()
                first_entries = pipeline.list_indexed_chunks()
                repeated = pipeline.rebuild_all()
                self.assertEqual((first.document_count, first.chunk_count), (2, 2))
                self.assertEqual(repeated.chunk_count, 2)
                self.assertEqual(
                    [entry.evidence_id for entry in first_entries],
                    [entry.evidence_id for entry in pipeline.list_indexed_chunks()],
                )
                persisted = pipeline.get_indexed_chunk("t44_pg_first", "pairing")
                self.assertIsNotNone(persisted)
                self.assertEqual(persisted.scope_key, "t44_pg_product")
                self.assertEqual(len(persisted.embedding), KNOWLEDGE_EMBEDDING_DIMENSIONS)
                self.assertIn("bluetooth", persisted.lexical_text)

                second_path.unlink()
                after_delete = pipeline.rebuild_all()
                self.assertEqual((after_delete.document_count, after_delete.chunk_count), (1, 1))
                self.assertIsNone(pipeline.get_indexed_chunk("t44_pg_second", "charging"))
            finally:
                if outer.is_active:
                    outer.rollback()
                connection.close()

    def test_t45_postgres_fts_vector_and_filtered_retrieval(self) -> None:
        from app.db.init_db import init_db

        init_db()
        with engine.connect() as check:
            extension = check.scalar(text(
                "SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')"
            ))
            embedding_type = check.scalar(text(
                "SELECT format_type(attribute.atttypid, attribute.atttypmod) "
                "FROM pg_attribute AS attribute "
                "JOIN pg_class AS relation ON relation.oid = attribute.attrelid "
                "WHERE relation.relname = 'knowledge_chunk_indexes' "
                "AND attribute.attname = 'embedding' AND NOT attribute.attisdropped"
            ))
        self.assertTrue(extension)
        self.assertEqual(embedding_type, f"vector({KNOWLEDGE_EMBEDDING_DIMENSIONS})")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "left.md").write_text(
                "---\nid: t45_pg_left\ntitle: Left ear troubleshooting\n"
                "knowledge_type: TROUBLESHOOTING\ntopic: AUDIO\n"
                "scope: PRODUCT\nscope_key: t45_product_a\n---\n"
                "# Left ear\n\n## 左耳无声\n\n重新放入充电盒并检查连接。\n",
                encoding="utf-8",
            )
            (root / "other.md").write_text(
                "---\nid: t45_pg_other\ntitle: Other product\n"
                "knowledge_type: TROUBLESHOOTING\ntopic: AUDIO\n"
                "scope: PRODUCT\nscope_key: t45_product_b\n---\n"
                "# Other product\n\n## GPU 故障\n\n检查显卡温度。\n",
                encoding="utf-8",
            )
            connection = engine.connect()
            outer = connection.begin()
            factory = sessionmaker(
                bind=connection, expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            )
            try:
                repository = KnowledgeIndexRepository(factory)
                provider = DeterministicEmbeddingProvider()
                pipeline = KnowledgeIndexPipeline(KnowledgeService(root), repository, provider)
                pipeline.rebuild_all()
                left = pipeline.get_indexed_chunk("t45_pg_left", "左耳无声")
                self.assertIsNotNone(left)
                filters = [(KnowledgeScope.PRODUCT, "t45_product_a")]
                lexical = repository.search_lexical(
                    ("左耳无声", "左耳", "耳无", "无声"),
                    scope_filters=filters,
                    knowledge_type=KnowledgeType.TROUBLESHOOTING,
                    limit=5,
                )
                vector = repository.search_vector(
                    left.embedding,
                    scope_filters=filters,
                    knowledge_type=KnowledgeType.TROUBLESHOOTING,
                    limit=5,
                )
                self.assertEqual([hit.entry.document_id for hit in lexical], ["t45_pg_left"])
                self.assertEqual([hit.entry.document_id for hit in vector], ["t45_pg_left"])
                self.assertAlmostEqual(vector[0].score, 1.0, places=5)

                response = KnowledgeRetrievalService(repository, provider).search(
                    KnowledgeRetrievalRequest(
                        query="左耳无声",
                        scope_filters=[KnowledgeScopeFilter(
                            scope=KnowledgeScope.PRODUCT,
                            scope_key="t45_product_a",
                        )],
                        knowledge_type=KnowledgeType.TROUBLESHOOTING,
                        top_k=3,
                    )
                )
                self.assertEqual(
                    [item.evidence_id for item in response.results],
                    ["t45_pg_left:左耳无声"],
                )
                self.assertEqual(response.results[0].title, "Left ear troubleshooting")
            finally:
                if outer.is_active:
                    outer.rollback()
                connection.close()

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
                                  price=Decimal("99.00"))
                order = Order(user=user, status=OrderStatus.DELIVERED,
                              total_amount=Decimal("99.00"),
                              delivered_at=datetime.now(timezone.utc) - timedelta(days=30))
                item = OrderItem(order=order, product=product, quantity=1,
                                 unit_price=Decimal("99.00"),
                                 warranty_provider=WarrantyProvider.BRAND, warranty_months=12)
                db.add_all((user, product, order, item))
                db.commit()
                conversations_repo = ConversationRepository(db)
                conversation = ConversationService(
                    conversations_repo, MessageRepository(db)).create_conversation(user.id)
                orders = OrderService(OrderRepository(db))
                products = ProductService(ProductRepository(db))
                after_sales = AfterSalesService(AfterSalesRepository(db), orders, products)
                handoffs = HandoffService(HandoffRepository(db), conversations_repo)
                stale_confirmation = ConfirmationRequest(
                    conversation_id=conversation.id,
                    tool_name="create_self_service_case",
                    arguments={"order_item_id": item.id},
                    summary="Old pending request before handoff",
                    status=ConfirmationStatus.PENDING,
                )
                db.add(stale_confirmation)
                db.flush()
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
                db.refresh(stale_confirmation)
                self.assertEqual(stale_confirmation.status, ConfirmationStatus.CANCELLED)
                self.assertIsNotNone(stale_confirmation.resolved_at)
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
                                  price=Decimal("80.00"))
                order = Order(user=user, status=OrderStatus.DELIVERED,
                              total_amount=Decimal("80.00"))
                item = OrderItem(order=order, product=product, quantity=1,
                                 unit_price=Decimal("80.00"),
                                 warranty_provider=WarrantyProvider.BRAND, warranty_months=12)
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
        """Exercise the normal independent SessionLocal Trace path on PostgreSQL."""
        import uuid

        from app.models import AgentRun, AgentStep, ProviderAttempt, ToolObservation

        marker = f"T7 PostgreSQL Agent acceptance {uuid.uuid4().hex}"
        try:
            with Session(engine, expire_on_commit=False) as setup:
                user = User(name=marker)
                product = Product(name=f"{marker} Product", category="Electronics",
                                  price=Decimal("99.00"))
                order = Order(user=user, status=OrderStatus.DELIVERED,
                              total_amount=Decimal("99.00"))
                item = OrderItem(order=order, product=product, quantity=1,
                                 unit_price=Decimal("99.00"),
                                 warranty_provider=WarrantyProvider.BRAND, warranty_months=12)
                setup.add_all((user, product, order, item))
                setup.commit()
                user_id = user.id
                conversation = ConversationService(
                    ConversationRepository(setup), MessageRepository(setup)
                ).create_conversation(user_id)
                conversation_id = conversation.id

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
            self.assertEqual(len(tool_result["data"]), 1)
            self.assertTrue(all(order["items"] for order in tool_result["data"]))

            with Session(engine) as traced:
                trigger_message_id = body["user_message"]["id"]
                run = traced.scalar(select(AgentRun).where(
                    AgentRun.trigger_message_id == trigger_message_id
                ))
                self.assertIsNotNone(run, "the completed Agent turn must have a PostgreSQL Trace")
                self.assertEqual(run.status.value, "COMPLETED")
                self.assertEqual(run.step_count, 2)
                self.assertEqual(run.provider_attempt_count, 2)
                self.assertEqual(traced.scalar(select(func.count()).select_from(AgentStep).where(
                    AgentStep.run_id == run.id
                )), 2)
                steps = list(traced.scalars(select(AgentStep).where(
                    AgentStep.run_id == run.id
                ).order_by(AgentStep.step_no)))
                self.assertEqual(steps[-1].evaluation_facts, {
                    "retrieved_document_ids": [],
                    "retrieved_chunk_ids": [],
                    "retrieved_evidence_ids": [],
                    "used_evidence_ids": [],
                    "retrieval_method": [],
                })
                self.assertEqual(traced.scalar(select(func.count()).select_from(ProviderAttempt).where(
                    ProviderAttempt.run_id == run.id
                )), 2)
                observations = list(traced.scalars(select(ToolObservation).where(
                    ToolObservation.run_id == run.id
                )))
                self.assertEqual(len(observations), 1)
                self.assertTrue(observations[0].was_executed)
        finally:
            # Trace persistence intentionally uses independent transactions, so
            # clean this disposable integration fixture explicitly instead of
            # wrapping the request in a test transaction that production never uses.
            with Session(engine) as cleanup:
                user = cleanup.scalar(select(User).where(User.name == marker))
                if user is not None:
                    conversation_ids = select(Conversation.id).where(
                        Conversation.user_id == user.id
                    )
                    run_ids = select(AgentRun.id).where(
                        AgentRun.conversation_id.in_(conversation_ids)
                    )
                    cleanup.execute(delete(AgentStep).where(AgentStep.run_id.in_(run_ids)))
                    cleanup.execute(delete(ProviderAttempt).where(ProviderAttempt.run_id.in_(run_ids)))
                    cleanup.execute(delete(ToolObservation).where(ToolObservation.run_id.in_(run_ids)))
                    cleanup.execute(delete(AgentRun).where(AgentRun.id.in_(run_ids)))
                    cleanup.execute(delete(Message).where(
                        Message.conversation_id.in_(conversation_ids)
                    ))
                    cleanup.execute(delete(Conversation).where(
                        Conversation.id.in_(conversation_ids)
                    ))
                    order_ids = select(Order.id).where(Order.user_id == user.id)
                    cleanup.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
                    cleanup.execute(delete(Order).where(Order.id.in_(order_ids)))
                    cleanup.execute(delete(Product).where(Product.name == f"{marker} Product"))
                    cleanup.delete(user)
                    cleanup.commit()

    def test_conversation_core_transaction_in_postgres(self) -> None:
        connection = engine.connect()
        outer = connection.begin()
        try:
            factory = sessionmaker(bind=connection, expire_on_commit=False,
                                   join_transaction_mode="create_savepoint")
            with factory() as db:
                user = User(name="Conversation acceptance")
                support_agent = SupportAgent(name="Conversation acceptance Agent")
                db.add_all((user, support_agent))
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
                handoff.accept_handoff(ticket.id, support_agent.id)
                human_message = service.add_human_message(
                    conversation.id, "PostgreSQL support reply"
                )
                user_message = service.add_user_message(
                    conversation.id, user.id, "PostgreSQL user follow-up"
                )
                self.assertEqual(
                    (human_message.sender_type, human_message.sequence_no),
                    (MessageSenderType.HUMAN, 2),
                )
                self.assertEqual(
                    (user_message.sender_type, user_message.sequence_no),
                    (MessageSenderType.USER, 3),
                )
                handoff.close_handoff(ticket.id, "PostgreSQL acceptance complete")
                self.assertEqual((conversation.status, ticket.status),
                                 (ConversationStatus.CLOSED, HandoffStatus.CLOSED))
        finally:
            outer.rollback()
            connection.close()

    def test_two_support_agents_cannot_accept_same_handoff(self) -> None:
        """Exercise the competing accept transition on independent PostgreSQL sessions."""
        from app.db.init_db import init_db

        init_db()
        owner_name = f"T14 PG concurrent owner {datetime.now(timezone.utc).timestamp()}"
        agent_names = (owner_name + " Agent A", owner_name + " Agent B")
        conversation_id = None
        ticket_id = None
        agent_ids: list[int] = []
        user_id = None
        try:
            with Session(engine, expire_on_commit=False) as setup:
                user = User(name=owner_name)
                agents = [SupportAgent(name=name) for name in agent_names]
                setup.add_all([user, *agents])
                setup.commit()
                user_id = user.id
                agent_ids = [agent.id for agent in agents]
                conversations = ConversationRepository(setup)
                conversation = ConversationService(
                    conversations, MessageRepository(setup)
                ).create_conversation(user.id)
                ticket = HandoffService(
                    HandoffRepository(setup), conversations
                ).request_handoff(
                    conversation.id, HandoffReason.USER_REQUEST, "PostgreSQL concurrent accept"
                )
                conversation_id, ticket_id = conversation.id, ticket.id

            barrier = Barrier(2)

            def accept(agent_id: int) -> str:
                with Session(engine, expire_on_commit=False) as db:
                    conversations = ConversationRepository(db)
                    handoffs = HandoffService(HandoffRepository(db), conversations)
                    barrier.wait(timeout=10)
                    try:
                        handoffs.accept_handoff(ticket_id, agent_id)
                    except BusinessRuleViolation:
                        return "rejected"
                    return "accepted"

            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes = list(pool.map(accept, agent_ids))
            self.assertEqual(sorted(outcomes), ["accepted", "rejected"])
            with Session(engine) as check:
                ticket = check.get(HandoffTicket, ticket_id)
                conversation = check.get(Conversation, conversation_id)
                self.assertEqual(ticket.status, HandoffStatus.PROCESSING)
                self.assertIn(ticket.support_agent_id, agent_ids)
                self.assertEqual(conversation.status, ConversationStatus.HUMAN_ACTIVE)
        finally:
            if user_id is not None:
                with Session(engine) as cleanup:
                    if conversation_id is not None:
                        cleanup.execute(delete(Message).where(Message.conversation_id == conversation_id))
                    if ticket_id is not None:
                        cleanup.execute(delete(HandoffTicket).where(HandoffTicket.id == ticket_id))
                    if conversation_id is not None:
                        cleanup.execute(delete(Conversation).where(Conversation.id == conversation_id))
                    cleanup.execute(delete(User).where(User.id == user_id))
                    if agent_ids:
                        cleanup.execute(delete(SupportAgent).where(SupportAgent.id.in_(agent_ids)))
                    cleanup.commit()

    def test_phase3_postgres_warranty_review_close_and_pending_close_guard(self) -> None:
        connection = engine.connect()
        outer = connection.begin()
        factory = sessionmaker(
            bind=connection, expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            with factory() as db:
                user = User(name="T20 PostgreSQL review owner")
                agent = SupportAgent(name="T20 PostgreSQL review agent")
                product = Product(
                    name="T20 PostgreSQL review product",
                    category="Electronics", price=Decimal("45.00"),
                )
                order = Order(
                    user=user, status=OrderStatus.DELIVERED,
                    total_amount=Decimal("45.00"),
                    delivered_at=datetime.now(timezone.utc),
                )
                item = OrderItem(
                    order=order, product=product, quantity=1,
                    unit_price=Decimal("45.00"),
                    warranty_provider=WarrantyProvider.BRAND, warranty_months=12,
                )
                case = AfterSalesCase(
                    user=user, order_item=item,
                    type=AfterSalesType.WARRANTY_SERVICE,
                    reason="T20 PostgreSQL pending warranty",
                    status=AfterSalesStatus.PENDING,
                )
                db.add_all((user, agent, product, order, item, case))
                db.commit()
                conversations = ConversationRepository(db)
                messages = MessageRepository(db)
                conversation = ConversationService(
                    conversations, messages
                ).create_conversation(user.id)
                ticket = HandoffService(
                    HandoffRepository(db), conversations
                ).request_handoff(
                    conversation.id, HandoffReason.USER_REQUEST,
                    "T20 PostgreSQL warranty review",
                    related_order_item_id=item.id,
                    related_after_sales_case_id=case.id,
                )
                HandoffService(
                    HandoffRepository(db), conversations
                ).accept_handoff(ticket.id, agent.id)
                ticket_id, agent_id = ticket.id, agent.id
                conversation_id, case_id = conversation.id, case.id

            def build_review(db: Session) -> HumanReviewService:
                conversations = ConversationRepository(db)
                messages = MessageRepository(db)
                handoffs = HandoffRepository(db)
                support_agents = SupportAgentRepository(db)
                return HumanReviewService(
                    handoffs, messages,
                    HandoffService(handoffs, conversations, support_agents),
                    ConversationService(conversations, messages),
                    SupportAgentService(support_agents), conversations,
                    AfterSalesRepository(db), OrderService(OrderRepository(db)),
                )

            with factory() as db:
                review = build_review(db)
                with self.assertRaises(BusinessRuleViolation):
                    review.close_handoff(
                        ticket_id, agent_id, "尚未审核，不可关闭"
                    )

            with factory() as db:
                review = build_review(db)
                case, _message = review.approve_warranty_case(
                    ticket_id, agent_id, WarrantyResolution.REPLACEMENT,
                    "PostgreSQL T20 核实后批准换新",
                )
                self.assertEqual(case.status, AfterSalesStatus.PROCESSING)
                review.close_handoff(
                    ticket_id, agent_id, "已记录审核结论，履约尚未完成"
                )

            with factory() as db:
                case = db.get(AfterSalesCase, case_id)
                ticket = db.get(HandoffTicket, ticket_id)
                conversation = db.get(Conversation, conversation_id)
                self.assertEqual(
                    (case.status, case.warranty_resolution),
                    (AfterSalesStatus.PROCESSING, WarrantyResolution.REPLACEMENT),
                )
                self.assertEqual(ticket.status, HandoffStatus.CLOSED)
                self.assertEqual(conversation.status, ConversationStatus.CLOSED)
        finally:
            if outer.is_active:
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
                        warranty_provider=WarrantyProvider.BRAND, warranty_months=12,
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
                for field in ("name", "brand", "model", "category", "knowledge_key"):
                    self.assertEqual(product_data[field], getattr(product, field))
                self.assertEqual(item["warranty_provider"], "BRAND")
                self.assertEqual(item["warranty_months"], 12)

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

                from app.services.knowledge import stable_scope_key
                from app.schemas.knowledge import KnowledgeScope
                related = KnowledgeService().get_related_knowledge(
                    scope_keys={
                        KnowledgeScope.PLATFORM: "afterflow",
                        KnowledgeScope.CATEGORY: stable_scope_key(product_data["category"]),
                        KnowledgeScope.BRAND: stable_scope_key(product_data["brand"]),
                        KnowledgeScope.PRODUCT: product_data["knowledge_key"],
                    },
                )
                self.assertEqual(
                    {document.scope.value for document in related},
                    {"PLATFORM", "CATEGORY", "BRAND", "PRODUCT"},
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


    def test_warranty_approve_and_reject_race_has_one_postgres_winner(self) -> None:
        marker = f"T16 PG decision race {datetime.now(timezone.utc).timestamp()}"
        user_id = agent_id = item_id = case_id = conversation_id = ticket_id = None
        try:
            with Session(engine, expire_on_commit=False) as setup:
                user = User(name=marker)
                agent = SupportAgent(name=marker + " Agent")
                product = Product(
                    name=marker + " Product", category="Electronics",
                    price=Decimal("50.00"),
                )
                order = Order(
                    user=user, status=OrderStatus.DELIVERED,
                    total_amount=Decimal("50.00"), delivered_at=datetime.now(timezone.utc),
                )
                item = OrderItem(
                    order=order, product=product, quantity=1,
                    unit_price=Decimal("50.00"),
                    warranty_provider=WarrantyProvider.BRAND, warranty_months=12,
                )
                case = AfterSalesCase(
                    user=user, order_item=item, type=AfterSalesType.WARRANTY_SERVICE,
                    reason="人工审核并发验收", status=AfterSalesStatus.PENDING,
                )
                setup.add_all((user, agent, product, order, item, case))
                setup.commit()
                user_id, agent_id, item_id, case_id = user.id, agent.id, item.id, case.id
                conversations = ConversationRepository(setup)
                conversation = ConversationService(
                    conversations, MessageRepository(setup)
                ).create_conversation(user.id)
                ticket = HandoffService(
                    HandoffRepository(setup), conversations
                ).request_handoff(
                    conversation.id,
                    HandoffReason.USER_REQUEST,
                    "PostgreSQL review decision race",
                    related_order_item_id=item.id,
                    related_after_sales_case_id=case.id,
                )
                HandoffService(HandoffRepository(setup), conversations).accept_handoff(
                    ticket.id, agent.id
                )
                conversation_id, ticket_id = conversation.id, ticket.id

            barrier = Barrier(2)

            def decide(action: str) -> str:
                with Session(engine, expire_on_commit=False) as db:
                    conversations = ConversationRepository(db)
                    messages = MessageRepository(db)
                    handoffs = HandoffRepository(db)
                    review = HumanReviewService(
                        handoffs,
                        messages,
                        HandoffService(
                            handoffs, conversations, SupportAgentRepository(db)
                        ),
                        ConversationService(conversations, messages),
                        SupportAgentService(SupportAgentRepository(db)),
                        conversations,
                        AfterSalesRepository(db),
                        OrderService(OrderRepository(db)),
                    )
                    barrier.wait(timeout=10)
                    try:
                        if action == "approve":
                            review.approve_warranty_case(
                                ticket_id, agent_id, WarrantyResolution.REPAIR,
                                "PG 并发批准",
                            )
                        else:
                            review.reject_warranty_case(
                                ticket_id, agent_id, "PG 并发拒绝"
                            )
                    except (BusinessRuleViolation, PermissionDenied):
                        return "rejected"
                    return "accepted"

            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes = list(pool.map(decide, ("approve", "reject")))
            self.assertEqual(sorted(outcomes), ["accepted", "rejected"])
            with Session(engine) as check:
                case = check.get(AfterSalesCase, case_id)
                self.assertIn(case.status, (AfterSalesStatus.PROCESSING, AfterSalesStatus.REJECTED))
                self.assertEqual(
                    case.warranty_resolution,
                    WarrantyResolution.REPAIR if case.status == AfterSalesStatus.PROCESSING else None,
                )
                self.assertEqual(
                    check.scalar(select(func.count(Message.id)).where(
                        Message.conversation_id == conversation_id,
                        Message.sender_type == MessageSenderType.SYSTEM,
                    )),
                    1,
                )
        finally:
            if user_id is not None:
                with Session(engine) as cleanup:
                    if conversation_id is not None:
                        cleanup.execute(delete(Message).where(Message.conversation_id == conversation_id))
                    if ticket_id is not None:
                        cleanup.execute(delete(HandoffTicket).where(HandoffTicket.id == ticket_id))
                    if case_id is not None:
                        cleanup.execute(delete(AfterSalesCase).where(AfterSalesCase.id == case_id))
                    if conversation_id is not None:
                        cleanup.execute(delete(Conversation).where(Conversation.id == conversation_id))
                    if item_id is not None:
                        cleanup.execute(delete(OrderItem).where(OrderItem.id == item_id))
                    cleanup.execute(delete(Order).where(Order.user_id == user_id))
                    cleanup.execute(delete(Product).where(Product.name == marker + " Product"))
                    cleanup.execute(delete(User).where(User.id == user_id))
                    if agent_id is not None:
                        cleanup.execute(delete(SupportAgent).where(SupportAgent.id == agent_id))
                    cleanup.commit()

    def test_manual_warranty_approval_race_creates_one_case_in_postgres(self) -> None:
        marker = f"T17 PG manual approval race {datetime.now(timezone.utc).timestamp()}"
        user_id = agent_id = item_id = conversation_id = ticket_id = None
        case_id = None
        try:
            with Session(engine, expire_on_commit=False) as setup:
                user = User(name=marker)
                agent = SupportAgent(name=marker + " Agent")
                product = Product(
                    name=marker + " Product", category="Electronics",
                    price=Decimal("50.00"),
                )
                order = Order(
                    user=user, status=OrderStatus.DELIVERED,
                    total_amount=Decimal("50.00"), delivered_at=None,
                )
                item = OrderItem(
                    order=order, product=product, quantity=1,
                    unit_price=Decimal("50.00"),
                    warranty_provider=None, warranty_months=None,
                )
                setup.add_all((user, agent, product, order, item))
                setup.commit()
                user_id, agent_id, item_id = user.id, agent.id, item.id
                conversations = ConversationRepository(setup)
                conversation = ConversationService(
                    conversations, MessageRepository(setup)
                ).create_conversation(user.id)
                ticket = HandoffService(
                    HandoffRepository(setup), conversations
                ).request_handoff(
                    conversation.id,
                    HandoffReason.MANUAL_REVIEW,
                    "PostgreSQL manual warranty approval race",
                    related_order_item_id=item.id,
                )
                HandoffService(HandoffRepository(setup), conversations).accept_handoff(
                    ticket.id, agent.id
                )
                conversation_id, ticket_id = conversation.id, ticket.id

            barrier = Barrier(2)

            def approve() -> str:
                with Session(engine, expire_on_commit=False) as db:
                    conversations = ConversationRepository(db)
                    messages = MessageRepository(db)
                    handoffs = HandoffRepository(db)
                    support_agents = SupportAgentRepository(db)
                    review = HumanReviewService(
                        handoffs,
                        messages,
                        HandoffService(handoffs, conversations, support_agents),
                        ConversationService(conversations, messages),
                        SupportAgentService(support_agents),
                        conversations,
                        AfterSalesRepository(db),
                        OrderService(OrderRepository(db)),
                    )
                    barrier.wait(timeout=10)
                    try:
                        review.approve_manual_warranty_eligibility(
                            ticket_id, agent_id, "PG 并发核验通过"
                        )
                    except (BusinessRuleViolation, PermissionDenied):
                        return "rejected"
                    return "accepted"

            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes = list(pool.map(lambda _index: approve(), range(2)))
            self.assertEqual(sorted(outcomes), ["accepted", "rejected"])
            with Session(engine) as check:
                ticket = check.get(HandoffTicket, ticket_id)
                self.assertIsNotNone(ticket.related_after_sales_case_id)
                case_id = ticket.related_after_sales_case_id
                case = check.get(AfterSalesCase, case_id)
                self.assertEqual(case.type, AfterSalesType.WARRANTY_SERVICE)
                self.assertEqual(case.status, AfterSalesStatus.PENDING)
                self.assertIsNone(case.warranty_resolution)
                self.assertEqual(
                    check.scalar(select(func.count(AfterSalesCase.id)).where(
                        AfterSalesCase.order_item_id == item_id,
                    )),
                    1,
                )
        finally:
            if user_id is not None:
                with Session(engine) as cleanup:
                    if conversation_id is not None:
                        cleanup.execute(delete(Message).where(Message.conversation_id == conversation_id))
                    if ticket_id is not None:
                        cleanup.execute(delete(HandoffTicket).where(HandoffTicket.id == ticket_id))
                    if case_id is not None:
                        cleanup.execute(delete(AfterSalesCase).where(AfterSalesCase.id == case_id))
                    if conversation_id is not None:
                        cleanup.execute(delete(Conversation).where(Conversation.id == conversation_id))
                    if item_id is not None:
                        cleanup.execute(delete(OrderItem).where(OrderItem.id == item_id))
                    cleanup.execute(delete(Order).where(Order.user_id == user_id))
                    cleanup.execute(delete(Product).where(Product.name == marker + " Product"))
                    cleanup.execute(delete(User).where(User.id == user_id))
                    if agent_id is not None:
                        cleanup.execute(delete(SupportAgent).where(SupportAgent.id == agent_id))
                    cleanup.commit()



if __name__ == "__main__":
    unittest.main()
