import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from app.core.exceptions import ResourceNotFound
from app.db.base import Base
from app.db.migrations import upgrade_legacy_schema
from app.db.session import get_db
from app.main import app
from app.models import (
    AfterSalesCase,
    AfterSalesStatus,
    AfterSalesType,
    ConversationStatus,
    HandoffReason,
    HandoffStatus,
    MessageSenderType,
    Order,
    OrderItem,
    OrderStatus,
    Product,
    SupportAgent,
    User,
    WarrantyResolution,
)
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.repositories.handoffs import HandoffRepository
from app.repositories.support_agents import SupportAgentRepository
from app.services.conversations import ConversationService
from app.services.handoffs import HandoffService
from app.services.support_agents import SupportAgentService


class HumanReviewTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.engine = create_engine(
            f"sqlite+pysqlite:///{Path(self.directory.name) / 'human-review.db'}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(self.engine, expire_on_commit=False)
        with self.factory() as db:
            db.add_all([
                User(name="Human Review Owner"),
                User(name="Human Review Other User"),
                SupportAgent(name="Agent One"),
                SupportAgent(name="Agent Two"),
            ])
            db.commit()

        def override_db():
            with self.factory() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.clear()
        self.engine.dispose()
        self.directory.cleanup()

    def create_handoff(
        self,
        *,
        with_order=False,
        with_case=True,
        owner_id=1,
        reason=HandoffReason.USER_REQUEST,
        case_type=AfterSalesType.WARRANTY_SERVICE,
        case_status=AfterSalesStatus.PENDING,
    ):
        with self.factory() as db:
            conversations = ConversationRepository(db)
            conversation_service = ConversationService(conversations, MessageRepository(db))
            conversation = conversation_service.create_conversation(owner_id)
            conversation_service.add_user_message(conversation.id, owner_id, "需要人工协助")

            order_item_id = None
            case_id = None
            if with_order:
                product = Product(
                    name="Review Product", category="Electronics",
                    price=Decimal("49.00"),
                )
                order = Order(
                    user_id=owner_id, status=OrderStatus.DELIVERED,
                    total_amount=Decimal("49.00"), delivered_at=datetime.now(timezone.utc),
                )
                item = OrderItem(order=order, product=product, quantity=1,
                                 unit_price=Decimal("49.00"), warranty_provider="BRAND",
                                 warranty_months=12)
                db.add_all((product, order, item))
                db.flush()
                order_item_id = item.id
                if with_case:
                    case = AfterSalesCase(
                        user_id=owner_id, order_item_id=item.id, type=case_type,
                        reason="商品异常，需要人工审核", status=case_status,
                    )
                    db.add(case)
                    db.flush()
                    case_id = case.id

            ticket = HandoffService(HandoffRepository(db), conversations).request_handoff(
                conversation.id,
                reason,
                "用户要求转人工",
                related_order_item_id=order_item_id,
                related_after_sales_case_id=case_id,
            )
            return ticket.id, conversation.id

    def test_support_agent_lookup_and_missing_identity(self):
        with self.factory() as db:
            service = SupportAgentService(SupportAgentRepository(db))
            self.assertEqual(service.get_support_agent(1).name, "Agent One")
            with self.assertRaises(ResourceNotFound):
                service.get_support_agent(999)

        ticket_id, _ = self.create_handoff()
        self.assertEqual(self.client.get("/support/handoffs").status_code, 401)
        self.assertEqual(
            self.client.get("/support/handoffs", headers={"X-User-Id": "1"}).status_code,
            401,
        )
        self.assertEqual(
            self.client.get("/support/handoffs", headers={"X-Support-Agent-Id": "999"}).status_code,
            401,
        )
        response = self.client.get(
            f"/support/handoffs/{ticket_id}", headers={"X-Support-Agent-Id": "1"}
        )
        self.assertEqual(response.status_code, 200, response.text)

    def test_t13_model_migration_and_handoff_assignment_fields(self):
        ticket_id, _ = self.create_handoff()
        with self.factory() as db:
            ticket = HandoffRepository(db).get(ticket_id)
            self.assertIsNone(ticket.support_agent_id)
            self.assertIsNone(ticket.resolution_summary)
            service = HandoffService(HandoffRepository(db), ConversationRepository(db))
            with self.assertRaises(ResourceNotFound):
                service.accept_handoff(ticket_id, 999)
            ticket = HandoffRepository(db).get(ticket_id)
            self.assertEqual(ticket.status, HandoffStatus.PENDING)
            self.assertIsNone(ticket.support_agent_id)
            self.assertEqual(ticket.conversation.status, ConversationStatus.HANDOFF_PENDING)

        legacy_engine = create_engine("sqlite+pysqlite:///:memory:")
        try:
            with legacy_engine.begin() as connection:
                connection.execute(text("CREATE TABLE support_agents (id INTEGER PRIMARY KEY, name VARCHAR(255) NOT NULL)"))
                connection.execute(text("CREATE TABLE handoff_tickets (id INTEGER PRIMARY KEY, status VARCHAR(20) NOT NULL)"))
                upgrade_legacy_schema(connection)
                upgrade_legacy_schema(connection)
                columns = {column["name"] for column in inspect(connection).get_columns("handoff_tickets")}
                self.assertIn("support_agent_id", columns)
                self.assertIn("resolution_summary", columns)
                handoff_foreign_keys = inspect(connection).get_foreign_keys("handoff_tickets")
                self.assertEqual(
                    {fk["constrained_columns"][0] for fk in handoff_foreign_keys},
                    {"support_agent_id", "source_agent_run_id", "source_confirmation_id", "system_message_id"},
                )
        finally:
            legacy_engine.dispose()

    def test_seed_creates_two_support_agents_idempotently(self):
        from app.scripts import seed as seed_module

        with patch.object(seed_module, "init_db", side_effect=lambda: Base.metadata.create_all(self.engine)), \
                patch.object(seed_module, "SessionLocal", self.factory), \
                redirect_stdout(StringIO()):
            seed_module.seed()
            seed_module.seed()

        with self.factory() as db:
            names = [row.name for row in db.query(SupportAgent).order_by(SupportAgent.id)]
            self.assertEqual(names, ["Agent One", "Agent Two", *seed_module.SUPPORT_AGENT_NAMES.values()])

    def test_list_and_detail_show_only_ticket_related_context(self):
        ticket_id, conversation_id = self.create_handoff(with_order=True)
        expected = {
            "created_at": datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
            "paid_at": datetime(2025, 1, 2, 4, 4, 5, tzinfo=timezone.utc),
            "shipped_at": datetime(2025, 1, 3, 5, 4, 5, tzinfo=timezone.utc),
            "delivered_at": datetime(2025, 1, 4, 6, 4, 5, tzinfo=timezone.utc),
        }
        with self.factory() as db:
            ticket = HandoffRepository(db).get(ticket_id)
            order = ticket.related_order_item.order
            order.status = OrderStatus.SHIPPED
            order.total_amount = Decimal("49.00")
            order.created_at = expected["created_at"]
            order.paid_at = expected["paid_at"]
            order.shipped_at = expected["shipped_at"]
            order.delivered_at = expected["delivered_at"]
            expected["id"] = order.id
            db.commit()
        headers = {"X-Support-Agent-Id": "1"}
        queue = self.client.get("/support/handoffs", headers=headers)
        self.assertEqual(queue.status_code, 200, queue.text)
        self.assertEqual(len(queue.json()), 1)
        self.assertEqual(queue.json()[0]["ticket_id"], ticket_id)
        self.assertEqual(queue.json()[0]["status"], "PENDING")
        self.assertEqual(queue.json()[0]["support_agent"], None)

        detail = self.client.get(f"/support/handoffs/{ticket_id}", headers=headers)
        self.assertEqual(detail.status_code, 200, detail.text)
        body = detail.json()
        self.assertEqual(body["conversation_id"], conversation_id)
        self.assertEqual(body["conversation_status"], "HANDOFF_PENDING")
        self.assertEqual(body["messages"][0]["sender_type"], "USER")
        self.assertEqual(body["related_order_item"]["product"]["name"], "Review Product")
        self.assertEqual(body["related_order"]["id"], expected["id"])
        self.assertEqual(body["related_order"]["status"], "SHIPPED")
        for field in ("created_at", "paid_at", "shipped_at", "delivered_at"):
            actual = datetime.fromisoformat(body["related_order"][field])
            self.assertEqual(actual.replace(tzinfo=timezone.utc), expected[field])
        self.assertEqual(body["related_after_sales_case"]["type"], "WARRANTY_SERVICE")
        self.assertNotIn("other_user", str(body).lower())



    def test_handoff_detail_without_order_item_returns_null_order_context(self):
        ticket_id, _ = self.create_handoff(with_order=False)
        response = self.client.get(
            f"/support/handoffs/{ticket_id}",
            headers={"X-Support-Agent-Id": "1"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(response.json()["related_order_item"])
        self.assertIsNone(response.json()["related_order"])

    def test_queue_lists_pending_and_only_the_current_agents_processing_handoffs(self):
        with self.factory() as db:
            db.add_all([User(name="Human Review Third User"), User(name="Human Review Fourth User")])
            db.commit()

        own_processing, _ = self.create_handoff(owner_id=1, with_order=True)
        other_processing, _ = self.create_handoff(owner_id=2, with_order=True)
        pending, _ = self.create_handoff(owner_id=3)
        closed, _ = self.create_handoff(owner_id=4)

        self.assertEqual(self.accept_handoff(own_processing, support_agent_id=1).status_code, 200)
        self.assertEqual(self.accept_handoff(other_processing, support_agent_id=2).status_code, 200)
        forbidden_detail = self.client.get(
            f"/support/handoffs/{other_processing}",
            headers={"X-Support-Agent-Id": "1"},
        )
        self.assertEqual(forbidden_detail.status_code, 403, forbidden_detail.text)
        self.assertEqual(forbidden_detail.json()["error"]["code"], "HANDOFF_ACCESS_DENIED")
        self.assertNotIn("related_order", forbidden_detail.json())
        self.assertEqual(self.accept_handoff(closed, support_agent_id=1).status_code, 200)
        closed_response = self.client.post(
            f"/support/handoffs/{closed}/close",
            headers={"X-Support-Agent-Id": "1"},
            json={"resolution_summary": "Closed test ticket"},
        )
        self.assertEqual(closed_response.status_code, 200, closed_response.text)

        agent_one = self.client.get(
            "/support/handoffs", headers={"X-Support-Agent-Id": "1"}
        )
        self.assertEqual(agent_one.status_code, 200, agent_one.text)
        visible_one = {ticket["ticket_id"]: ticket["status"] for ticket in agent_one.json()}
        self.assertEqual(
            visible_one,
            {pending: "PENDING", own_processing: "PROCESSING"},
        )
        self.assertNotIn(other_processing, visible_one)
        self.assertNotIn(closed, visible_one)

        agent_two = self.client.get(
            "/support/handoffs", headers={"X-Support-Agent-Id": "2"}
        )
        self.assertEqual(agent_two.status_code, 200, agent_two.text)
        visible_two = {ticket["ticket_id"]: ticket["status"] for ticket in agent_two.json()}
        self.assertEqual(
            visible_two,
            {pending: "PENDING", other_processing: "PROCESSING"},
        )
        self.assertNotIn(own_processing, visible_two)
        self.assertNotIn(closed, visible_two)


    def test_accept_binds_header_identity_atomically_and_only_once(self):
        ticket_id, conversation_id = self.create_handoff()
        response = self.client.post(
            f"/support/handoffs/{ticket_id}/accept",
            headers={"X-Support-Agent-Id": "1"},
            json={"support_agent_id": 2},
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["status"], "PROCESSING")
        self.assertEqual(body["support_agent_id"], 1)
        self.assertEqual(body["support_agent"]["name"], "Agent One")
        self.assertEqual(body["conversation_status"], "HUMAN_ACTIVE")
        self.assertIsNotNone(body["accepted_at"])

        with self.factory() as db:
            ticket = HandoffRepository(db).get(ticket_id)
            self.assertEqual(ticket.status, HandoffStatus.PROCESSING)
            self.assertEqual(ticket.support_agent_id, 1)
            self.assertEqual(ticket.conversation.status, ConversationStatus.HUMAN_ACTIVE)

        duplicate = self.client.post(
            f"/support/handoffs/{ticket_id}/accept", headers={"X-Support-Agent-Id": "1"}
        )
        other_agent = self.client.post(
            f"/support/handoffs/{ticket_id}/accept", headers={"X-Support-Agent-Id": "2"}
        )
        self.assertEqual(duplicate.status_code, 422)
        self.assertEqual(other_agent.status_code, 422)

    def test_human_message_access_state_sequence_and_user_history(self):
        ticket_id, conversation_id = self.create_handoff()
        url = f"/support/handoffs/{ticket_id}/messages"
        pending = self.client.post(
            url, headers={"X-Support-Agent-Id": "1"}, json={"content": "待接单不能发"}
        )
        self.assertEqual(pending.status_code, 403)

        self.client.post(
            f"/support/handoffs/{ticket_id}/accept", headers={"X-Support-Agent-Id": "1"}
        )
        wrong_agent = self.client.post(
            url, headers={"X-Support-Agent-Id": "2"}, json={"content": "越权"}
        )
        self.assertEqual(wrong_agent.status_code, 403)
        blank = self.client.post(
            url, headers={"X-Support-Agent-Id": "1"}, json={"content": "   "}
        )
        self.assertEqual(blank.status_code, 422)

        with patch("app.api.conversations.DeepSeekLLMClient", side_effect=AssertionError("Agent must not run")):
            sent = self.client.post(
                url, headers={"X-Support-Agent-Id": "1"}, json={"content": "我来协助处理"}
            )
            self.assertEqual(sent.status_code, 201, sent.text)
            self.assertEqual(sent.json()["sender_type"], "HUMAN")
            self.assertEqual(sent.json()["sequence_no"], 2)

            user_message = self.client.post(
                f"/conversations/{conversation_id}/messages",
                headers={"X-User-Id": "1"}, json={"content": "补充情况"},
            )
        self.assertEqual(user_message.status_code, 201, user_message.text)
        self.assertEqual(user_message.json()["output_messages"], [])
        self.assertEqual(user_message.json()["conversation_status"], "HUMAN_ACTIVE")

        history = self.client.get(
            f"/conversations/{conversation_id}/messages", headers={"X-User-Id": "1"}
        )
        self.assertEqual(history.status_code, 200)
        self.assertEqual(
            [(message["sender_type"], message["sequence_no"]) for message in history.json()],
            [("USER", 1), ("HUMAN", 2), ("USER", 3)],
        )
        support_history = self.client.get(url, headers={"X-Support-Agent-Id": "1"})
        self.assertEqual(support_history.status_code, 200)
        self.assertEqual(len(support_history.json()), 3)

        with self.factory() as db:
            service = HandoffService(HandoffRepository(db), ConversationRepository(db))
            service.close_handoff(ticket_id, "已完成人工沟通")
        closed = self.client.post(
            url, headers={"X-Support-Agent-Id": "1"}, json={"content": "关闭后发送"}
        )
        self.assertEqual(closed.status_code, 422)

    def accept_handoff(self, ticket_id, support_agent_id=1):
        return self.client.post(
            f"/support/handoffs/{ticket_id}/accept",
            headers={"X-Support-Agent-Id": str(support_agent_id)},
        )

    def test_t16_repair_approval_records_case_and_conversation_decision(self):
        ticket_id, conversation_id = self.create_handoff(with_order=True)
        accepted = self.accept_handoff(ticket_id)
        self.assertEqual(accepted.status_code, 200, accepted.text)

        response = self.client.post(
            f"/support/handoffs/{ticket_id}/warranty/approve",
            headers={"X-Support-Agent-Id": "1"},
            json={"resolution": "REPAIR", "review_note": "已核实故障，符合维修条件"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["case"]["type"], "WARRANTY_SERVICE")
        self.assertEqual(body["case"]["status"], "PROCESSING")
        self.assertEqual(body["case"]["warranty_resolution"], "REPAIR")
        self.assertEqual(body["message"]["sender_type"], "SYSTEM")
        self.assertIn("进入维修处理", body["message"]["content"])
        self.assertIn("符合维修条件", body["message"]["content"])

        with self.factory() as db:
            case = db.get(AfterSalesCase, body["case"]["id"])
            self.assertEqual(case.status, AfterSalesStatus.PROCESSING)
            self.assertNotEqual(case.status, AfterSalesStatus.COMPLETED)
        history = self.client.get(
            f"/conversations/{conversation_id}/messages", headers={"X-User-Id": "1"}
        )
        self.assertEqual(history.status_code, 200)
        self.assertEqual(history.json()[-1]["content"], body["message"]["content"])

    def test_t16_replacement_approval(self):
        ticket_id, _ = self.create_handoff(with_order=True)
        self.assertEqual(self.accept_handoff(ticket_id).status_code, 200)
        response = self.client.post(
            f"/support/handoffs/{ticket_id}/warranty/approve",
            headers={"X-Support-Agent-Id": "1"},
            json={"resolution": "REPLACEMENT", "review_note": "核实后批准换新"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["case"]["status"], "PROCESSING")
        self.assertEqual(response.json()["case"]["warranty_resolution"], "REPLACEMENT")
        self.assertNotIn("已完成换新", response.json()["message"]["content"])

    def test_t16_reject_review_note_and_authorization_guards(self):
        ticket_id, _ = self.create_handoff(with_order=True)
        self.assertEqual(self.accept_handoff(ticket_id).status_code, 200)
        base_url = f"/support/handoffs/{ticket_id}/warranty/approve"
        blank = self.client.post(
            base_url, headers={"X-Support-Agent-Id": "1"},
            json={"resolution": "REPAIR", "review_note": "   "},
        )
        wrong_assignee = self.client.post(
            base_url, headers={"X-Support-Agent-Id": "2"},
            json={"resolution": "REPAIR", "review_note": "审核说明"},
        )
        self.assertEqual(blank.status_code, 422)
        self.assertEqual(wrong_assignee.status_code, 403)

    def test_t16_reject_non_warranty_and_non_pending_cases(self):
        non_warranty_ticket, _ = self.create_handoff(
            with_order=True, case_type=AfterSalesType.REFUND
        )
        self.assertEqual(self.accept_handoff(non_warranty_ticket).status_code, 200)
        non_warranty = self.client.post(
            f"/support/handoffs/{non_warranty_ticket}/warranty/approve",
            headers={"X-Support-Agent-Id": "1"},
            json={"resolution": "REPAIR", "review_note": "质保审核"},
        )
        self.assertEqual(non_warranty.status_code, 422)
        self.assertEqual(non_warranty.json()["error"]["code"], "WARRANTY_CASE_REQUIRED")

        # End the first case and conversation so the same seeded user can open another.
        with self.factory() as db:
            HandoffService(HandoffRepository(db), ConversationRepository(db)).close_handoff(
                non_warranty_ticket, "普通售后工单结束"
            )
        pending_ticket, _ = self.create_handoff(with_order=True)
        self.assertEqual(self.accept_handoff(pending_ticket).status_code, 200)
        with self.factory() as db:
            ticket = HandoffRepository(db).get(pending_ticket)
            case = db.get(AfterSalesCase, ticket.related_after_sales_case_id)
            case.status = AfterSalesStatus.PROCESSING
            case.warranty_resolution = WarrantyResolution.REPAIR
            db.commit()
        non_pending = self.client.post(
            f"/support/handoffs/{pending_ticket}/warranty/reject",
            headers={"X-Support-Agent-Id": "1"},
            json={"review_note": "重复审核"},
        )
        self.assertEqual(non_pending.status_code, 422)
        self.assertEqual(non_pending.json()["error"]["code"], "WARRANTY_CASE_STATE_INVALID")

    def test_t16_rejects_and_duplicate_review_is_blocked(self):
        ticket_id, _ = self.create_handoff(with_order=True)
        self.assertEqual(self.accept_handoff(ticket_id).status_code, 200)
        url = f"/support/handoffs/{ticket_id}/warranty/reject"
        request = {"review_note": "检测结果不符合质保条件"}
        response = self.client.post(url, headers={"X-Support-Agent-Id": "1"}, json=request)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["case"]["status"], "REJECTED")
        self.assertIsNone(response.json()["case"]["warranty_resolution"])
        self.assertIn("不符合质保条件", response.json()["message"]["content"])
        repeated = self.client.post(
            f"/support/handoffs/{ticket_id}/warranty/approve",
            headers={"X-Support-Agent-Id": "1"},
            json={"resolution": "REPAIR", "review_note": "再次操作"},
        )
        self.assertEqual(repeated.status_code, 422)
        self.assertEqual(repeated.json()["error"]["code"], "WARRANTY_CASE_STATE_INVALID")


    def test_t17_manual_approval_creates_linked_pending_case_then_uses_t16_review(self):
        ticket_id, _ = self.create_handoff(
            with_order=True, with_case=False, reason=HandoffReason.MANUAL_REVIEW
        )
        self.assertEqual(self.accept_handoff(ticket_id).status_code, 200)
        response = self.client.post(
            f"/support/handoffs/{ticket_id}/manual-warranty/approve",
            headers={"X-Support-Agent-Id": "1"},
            json={"reason": "凭证核验后确认处于基础质保范围"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        case_data = response.json()["case"]
        self.assertEqual(case_data["type"], "WARRANTY_SERVICE")
        self.assertEqual(case_data["status"], "PENDING")
        self.assertIsNone(case_data["warranty_resolution"])
        with self.factory() as db:
            ticket = HandoffRepository(db).get(ticket_id)
            self.assertEqual(ticket.related_after_sales_case_id, case_data["id"])
            case = db.get(AfterSalesCase, case_data["id"])
            self.assertEqual(case.user_id, 1)

        reviewed = self.client.post(
            f"/support/handoffs/{ticket_id}/warranty/approve",
            headers={"X-Support-Agent-Id": "1"},
            json={"resolution": "REPAIR", "review_note": "审核后进入维修处理"},
        )
        self.assertEqual(reviewed.status_code, 200, reviewed.text)
        self.assertEqual(reviewed.json()["case"]["status"], "PROCESSING")
        self.assertEqual(reviewed.json()["case"]["warranty_resolution"], "REPAIR")
        closed = self.client.post(
            f"/support/handoffs/{ticket_id}/close",
            headers={"X-Support-Agent-Id": "1"},
            json={"resolution_summary": "人工已说明资格核实通过，维修审核记录已保存。"},
        )
        self.assertEqual(closed.status_code, 200, closed.text)
        self.assertEqual(closed.json()["status"], "CLOSED")
        self.assertEqual(closed.json()["conversation_status"], "CLOSED")
        with self.factory() as db:
            ticket = HandoffRepository(db).get(ticket_id)
            case = db.get(AfterSalesCase, ticket.related_after_sales_case_id)
            self.assertEqual(case.status, AfterSalesStatus.PROCESSING)
            self.assertEqual(case.warranty_resolution.value, "REPAIR")
            self.assertNotEqual(case.status, AfterSalesStatus.COMPLETED)

    def test_t17_manual_rejection_is_terminal_and_creates_no_case(self):
        ticket_id, conversation_id = self.create_handoff(
            with_order=True, with_case=False, reason=HandoffReason.MANUAL_REVIEW
        )
        self.assertEqual(self.accept_handoff(ticket_id).status_code, 200)
        explanation = self.client.post(
            f"/support/handoffs/{ticket_id}/messages",
            headers={"X-Support-Agent-Id": "1"},
            json={"content": "我已核实您提供的凭证，向您说明核验结果。"},
        )
        self.assertEqual(explanation.status_code, 201, explanation.text)
        self.assertEqual(explanation.json()["sender_type"], "HUMAN")
        response = self.client.post(
            f"/support/handoffs/{ticket_id}/manual-warranty/reject",
            headers={"X-Support-Agent-Id": "1"},
            json={"review_note": "有效凭证显示已超过质保期限"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "CLOSED")
        self.assertEqual(response.json()["conversation_status"], "CLOSED")
        self.assertIn("超过质保期限", response.json()["resolution_summary"])
        self.assertEqual(response.json()["messages"][-1]["sender_type"], "SYSTEM")
        with self.factory() as db:
            ticket = HandoffRepository(db).get(ticket_id)
            self.assertIsNone(ticket.related_after_sales_case_id)
            self.assertEqual(db.query(AfterSalesCase).count(), 0)
        again = self.client.post(
            f"/support/handoffs/{ticket_id}/manual-warranty/approve",
            headers={"X-Support-Agent-Id": "1"},
            json={"reason": "不允许再次批准"},
        )
        self.assertEqual(again.status_code, 422)
        self.assertEqual(again.json()["error"]["code"], "HANDOFF_STATE_INVALID")

    def test_t17_manual_review_guards(self):
        ordinary, _ = self.create_handoff(with_order=True, with_case=False)
        self.assertEqual(self.accept_handoff(ordinary).status_code, 200)
        wrong_reason = self.client.post(
            f"/support/handoffs/{ordinary}/manual-warranty/approve",
            headers={"X-Support-Agent-Id": "1"},
            json={"reason": "not manual"},
        )
        self.assertEqual(wrong_reason.status_code, 422)
        self.assertEqual(wrong_reason.json()["error"]["code"], "MANUAL_WARRANTY_STATE_INVALID")
        with self.factory() as db:
            HandoffService(HandoffRepository(db), ConversationRepository(db)).close_handoff(
                ordinary, "结束普通工单"
            )

        missing_item, _ = self.create_handoff(
            reason=HandoffReason.MANUAL_REVIEW, with_order=False
        )
        self.assertEqual(self.accept_handoff(missing_item).status_code, 200)
        no_item = self.client.post(
            f"/support/handoffs/{missing_item}/manual-warranty/approve",
            headers={"X-Support-Agent-Id": "1"},
            json={"reason": "核实资格"},
        )
        self.assertEqual(no_item.status_code, 422)
        self.assertEqual(no_item.json()["error"]["code"], "MANUAL_WARRANTY_ORDER_ITEM_REQUIRED")
        with self.factory() as db:
            HandoffService(HandoffRepository(db), ConversationRepository(db)).close_handoff(
                missing_item, "无订单商品，结束核实"
            )

        wrong_assignee, _ = self.create_handoff(
            with_order=True, with_case=False, reason=HandoffReason.MANUAL_REVIEW
        )
        self.assertEqual(self.accept_handoff(wrong_assignee).status_code, 200)
        forbidden = self.client.post(
            f"/support/handoffs/{wrong_assignee}/manual-warranty/approve",
            headers={"X-Support-Agent-Id": "2"},
            json={"reason": "跨客服"},
        )
        self.assertEqual(forbidden.status_code, 403)

    def test_t17_manual_approval_rejects_foreign_and_duplicate_order_items(self):
        ticket_id, _ = self.create_handoff(
            with_order=True, with_case=False, reason=HandoffReason.MANUAL_REVIEW
        )
        self.assertEqual(self.accept_handoff(ticket_id).status_code, 200)
        with self.factory() as db:
            foreign_product = Product(
                name="Foreign Product", category="Electronics",
                price=Decimal("20.00"),
            )
            foreign_order = Order(
                user_id=2, status=OrderStatus.DELIVERED,
                total_amount=Decimal("20.00"), delivered_at=datetime.now(timezone.utc),
            )
            foreign_item = OrderItem(
                order=foreign_order, product=foreign_product, quantity=1,
                unit_price=Decimal("20.00"), warranty_provider="BRAND",
                warranty_months=12,
            )
            db.add_all((foreign_product, foreign_order, foreign_item))
            db.flush()
            ticket = HandoffRepository(db).get(ticket_id)
            ticket.related_order_item_id = foreign_item.id
            db.commit()
        foreign = self.client.post(
            f"/support/handoffs/{ticket_id}/manual-warranty/approve",
            headers={"X-Support-Agent-Id": "1"},
            json={"reason": "跨用户验证"},
        )
        self.assertEqual(foreign.status_code, 403)
        self.assertEqual(foreign.json()["error"]["code"], "ORDER_ACCESS_DENIED")

        with self.factory() as db:
            ticket = HandoffRepository(db).get(ticket_id)
            # Restore the owner's order item, then create a competing effective case.
            owner_item = db.query(OrderItem).join(Order).filter(Order.user_id == 1).one()
            ticket.related_order_item_id = owner_item.id
            db.add(AfterSalesCase(
                user_id=1, order_item_id=owner_item.id,
                type=AfterSalesType.REFUND, reason="已有有效申请",
                status=AfterSalesStatus.PENDING,
            ))
            db.commit()
        duplicate = self.client.post(
            f"/support/handoffs/{ticket_id}/manual-warranty/approve",
            headers={"X-Support-Agent-Id": "1"},
            json={"reason": "重复申请"},
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(duplicate.json()["error"]["code"], "DUPLICATE_AFTER_SALES_CASE")
        with self.factory() as db:
            ticket = HandoffRepository(db).get(ticket_id)
            self.assertIsNone(ticket.related_after_sales_case_id)

    def test_t17_manual_case_and_ticket_link_roll_back_together(self):
        from app.api.support import get_human_review_service

        ticket_id, _ = self.create_handoff(
            with_order=True, with_case=False, reason=HandoffReason.MANUAL_REVIEW
        )
        self.assertEqual(self.accept_handoff(ticket_id).status_code, 200)
        with self.factory() as db:
            review = get_human_review_service(db)
            with patch.object(
                review.conversation_service,
                "add_system_message",
                side_effect=RuntimeError("injected message failure"),
            ):
                with self.assertRaises(RuntimeError):
                    review.approve_manual_warranty_eligibility(
                        ticket_id, 1, "核实通过但消息写入失败"
                    )
        with self.factory() as db:
            ticket = HandoffRepository(db).get(ticket_id)
            self.assertIsNone(ticket.related_after_sales_case_id)
            self.assertEqual(db.query(AfterSalesCase).count(), 0)

    def test_t18_close_without_case_and_reviewed_cases_preserves_case_state(self):
        variants = [
            (False, None, None),
            (True, AfterSalesStatus.PROCESSING, WarrantyResolution.REPAIR),
            (True, AfterSalesStatus.PROCESSING, WarrantyResolution.REPLACEMENT),
            (True, AfterSalesStatus.REJECTED, None),
        ]
        for with_case, case_status, resolution in variants:
            with self.subTest(case_status=case_status, resolution=resolution):
                ticket_id, _ = self.create_handoff(
                    with_order=with_case,
                    with_case=with_case,
                    case_status=case_status or AfterSalesStatus.PENDING,
                )
                self.assertEqual(self.accept_handoff(ticket_id).status_code, 200)
                if with_case:
                    with self.factory() as db:
                        ticket = HandoffRepository(db).get(ticket_id)
                        case = db.get(AfterSalesCase, ticket.related_after_sales_case_id)
                        case.status = case_status
                        case.warranty_resolution = resolution
                        db.commit()
                response = self.client.post(
                    f"/support/handoffs/{ticket_id}/close",
                    headers={"X-Support-Agent-Id": "1"},
                    json={"resolution_summary": "已告知用户当前处理结果"},
                )
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["status"], "CLOSED")
                self.assertEqual(response.json()["conversation_status"], "CLOSED")
                self.assertEqual(response.json()["resolution_summary"], "已告知用户当前处理结果")
                if with_case:
                    with self.factory() as db:
                        case = db.get(AfterSalesCase, response.json()["related_after_sales_case_id"])
                        self.assertEqual(case.status, case_status)
                        self.assertEqual(case.warranty_resolution, resolution)

    def test_t18_pending_warranty_cannot_close_and_requires_assignee_and_summary(self):
        ticket_id, _ = self.create_handoff(with_order=True)
        self.assertEqual(self.accept_handoff(ticket_id).status_code, 200)
        base = f"/support/handoffs/{ticket_id}/close"
        blank = self.client.post(
            base, headers={"X-Support-Agent-Id": "1"},
            json={"resolution_summary": "   "},
        )
        wrong_agent = self.client.post(
            base, headers={"X-Support-Agent-Id": "2"},
            json={"resolution_summary": "其他客服关闭"},
        )
        blocked = self.client.post(
            base, headers={"X-Support-Agent-Id": "1"},
            json={"resolution_summary": "申请还未审核"},
        )
        self.assertEqual(blank.status_code, 422)
        self.assertEqual(wrong_agent.status_code, 403)
        self.assertEqual(blocked.status_code, 422)
        self.assertEqual(blocked.json()["error"]["code"], "WARRANTY_REVIEW_REQUIRED")

    def test_t18_close_rolls_back_ticket_and_conversation_together(self):
        from app.api.support import get_human_review_service

        ticket_id, conversation_id = self.create_handoff()
        self.assertEqual(self.accept_handoff(ticket_id).status_code, 200)
        with self.factory() as db:
            review = get_human_review_service(db)
            with patch.object(db, "commit", side_effect=RuntimeError("commit failed")):
                with self.assertRaises(RuntimeError):
                    review.close_handoff(ticket_id, 1, "此事务应整体回滚")
        with self.factory() as db:
            ticket = HandoffRepository(db).get(ticket_id)
            self.assertEqual(ticket.status, HandoffStatus.PROCESSING)
            self.assertEqual(ticket.conversation.status, ConversationStatus.HUMAN_ACTIVE)



if __name__ == "__main__":
    unittest.main()
