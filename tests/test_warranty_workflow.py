"""Confirmed warranty workflow through the existing HTTP and Service boundary."""

import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.agent.llm.fake import FakeLLMClient
from app.agent.llm.deepseek import DeepSeekLLMClient
from app.agent.types import LLMResponse, ToolCall
from app.db.base import Base
from app.core.config import Settings
from app.db.session import get_db
from app.main import app
from app.models import (
    AfterSalesCase, AfterSalesStatus, AfterSalesType, AgentRun, AgentRunStatus,
    ConfirmationExecution, ConfirmationExecutionStatus, ConfirmationRequest,
    ConfirmationStatus, Conversation, ConversationStatus, HandoffOrigin,
    HandoffReason, HandoffStatus, HandoffTicket, Order, OrderItem, OrderStatus,
    ToolErrorClass,
    Product, SupportAgent, User,
)
from app.services.handoffs import HandoffService
from app.repositories.handoffs import HandoffRepository
from app.repositories.conversations import ConversationRepository
from app.services.agent_traces import AgentTraceService


class WarrantyWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.engine = create_engine(
            f"sqlite+pysqlite:///{Path(self.directory.name) / 'warranty.db'}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(self.engine, expire_on_commit=False)
        with self.factory() as db:
            user = User(name="Warranty owner")
            stranger = User(name="Stranger")
            product = Product(name="Earbuds", brand="Xiaomi", model="Buds 5 Pro",
                              category="Electronics", price=Decimal("199.90"))
            order = Order(user=user, status=OrderStatus.DELIVERED,
                          total_amount=Decimal("199.90"),
                          delivered_at=datetime.now(timezone.utc) - timedelta(days=30))
            item = OrderItem(order=order, product=product, quantity=1,
                             unit_price=Decimal("199.90"),
                             warranty_provider="BRAND", warranty_months=12)
            db.add_all((user, stranger, product, order, item, SupportAgent(name="Agent One")))
            db.commit()
            self.user_id, self.item_id, self.order_id = user.id, item.id, order.id

        def override_db():
            with self.factory() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        self.client = TestClient(app)
        self.headers = {"X-User-Id": str(self.user_id)}
        response = self.client.post("/conversations", headers=self.headers, json={})
        self.conversation_id = response.json()["id"]

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.clear()
        self.engine.dispose()
        self.directory.cleanup()

    def counts(self):
        with self.factory() as db:
            return (db.scalar(select(func.count()).select_from(AfterSalesCase)),
                    db.scalar(select(func.count()).select_from(HandoffTicket)))

    def propose(self, *, full=False, arguments=None):
        arguments = arguments or {"order_item_id": self.item_id,
                                  "reason": "左耳无声，基础排障后仍未解决",
                                  "handoff_summary": "耳机左耳无声，用户要求质保人工审核"}
        responses = []
        if full:
            responses.extend((
                LLMResponse(tool_call=ToolCall(id="orders", name="list_user_orders", arguments={})),
                LLMResponse(tool_call=ToolCall(id="eligibility",
                    name="check_after_sales_eligibility",
                    arguments={"order_item_id": self.item_id,
                               "after_sales_type": "WARRANTY_SERVICE"})),
                LLMResponse(tool_call=ToolCall(id="knowledge", name="get_related_knowledge",
                    arguments={"product_id": 1, "knowledge_type": "TROUBLESHOOTING"})),
            ))
        responses.append(LLMResponse(tool_call=ToolCall(
            id="warranty", name="submit_warranty_service", arguments=arguments,
        )))
        llm = FakeLLMClient(responses)
        with patch("app.api.conversations.DeepSeekLLMClient", return_value=llm):
            response = self.client.post(
                f"/conversations/{self.conversation_id}/messages", headers=self.headers,
                json={"content": "耳机左边没声音，排障后仍未解决，请正式申请质保。"},
            )
        return response, llm

    def confirm(self, request_id):
        return self.client.post(f"/confirmations/{request_id}/confirm",
                                headers=self.headers, json={})

    def test_allow_full_read_proposal_and_confirm(self):
        proposed, llm = self.propose(full=True)
        self.assertEqual(proposed.status_code, 201, proposed.text)
        confirmation = proposed.json()["confirmation"]
        self.assertEqual(confirmation["tool_name"], "submit_warranty_service")
        self.assertEqual(confirmation["status"], "PENDING")
        self.assertEqual(self.counts(), (0, 0))
        self.assertIn("不代表已批准维修或换新", confirmation["summary"])
        self.assertEqual(len(llm.calls), 4)
        tool_names = [message.tool_name for call in llm.calls for message in call.messages
                      if message.role.value == "TOOL"]
        self.assertIn("check_after_sales_eligibility", tool_names)
        self.assertIn("get_related_knowledge", tool_names)

        request_id = confirmation["id"]
        with self.factory() as db:
            request = db.get(ConfirmationRequest, request_id)
            run = db.get(AgentRun, request.source_agent_run_id)
            self.assertEqual(request.status, ConfirmationStatus.PENDING)
            self.assertEqual(run.status, AgentRunStatus.WAITING_CONFIRMATION)
            run_id = run.id
            run_duration_before_confirm = run.duration_ms
        self.assertEqual(self.client.post(f"/confirmations/{request_id}/confirm",
                                          headers=self.headers,
                                          json={"reason": "改写"}).status_code, 422)
        self.assertEqual(self.client.post(f"/confirmations/{request_id}/confirm",
                                          headers={"X-User-Id": "2"}, json={}).status_code, 403)
        confirmed = self.confirm(request_id)
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        body = confirmed.json()
        self.assertEqual(len(llm.calls), 4)  # Confirm is terminal; no further LLM call.
        self.assertEqual(body["confirmation"]["status"], "EXECUTED")
        self.assertEqual(body["tool_result"]["data"]["outcome"], "WARRANTY_SUBMITTED")
        self.assertEqual(body["output_messages"][0]["sender_type"], "SYSTEM")
        self.assertEqual(self.counts(), (1, 1))
        with self.factory() as db:
            case = db.scalar(select(AfterSalesCase))
            ticket = db.scalar(select(HandoffTicket))
            execution = db.scalar(select(ConfirmationExecution).where(
                ConfirmationExecution.confirmation_request_id == request_id,
            ))
            request = db.get(ConfirmationRequest, request_id)
            run = db.get(AgentRun, run_id)
            conversation = db.get(Conversation, self.conversation_id)
            self.assertEqual((case.type, case.status, case.warranty_resolution),
                             (AfterSalesType.WARRANTY_SERVICE, AfterSalesStatus.PENDING, None))
            self.assertEqual((ticket.status, ticket.related_after_sales_case_id),
                             (HandoffStatus.PENDING, case.id))
            self.assertEqual((ticket.origin, ticket.source_confirmation_id,
                              ticket.source_agent_run_id, ticket.source_agent_step_no,
                              ticket.system_message_id),
                             (HandoffOrigin.CONFIRMATION_WORKFLOW, request_id, run_id, 4,
                              body["output_messages"][0]["id"]))
            self.assertEqual((execution.status, execution.confirmation_status,
                              execution.source_agent_run_id, execution.after_sales_case_id,
                              execution.handoff_ticket_id, execution.output_message_id),
                             (ConfirmationExecutionStatus.SUCCEEDED, ConfirmationStatus.EXECUTED,
                              run_id, case.id, ticket.id, body["output_messages"][0]["id"]))
            self.assertEqual((run.status, run.duration_ms),
                             (AgentRunStatus.WAITING_CONFIRMATION, run_duration_before_confirm))
            self.assertEqual(conversation.status, ConversationStatus.HANDOFF_PENDING)
        trace = AgentTraceService(self.factory).get_by_handoff(ticket.id)
        self.assertEqual(trace.id, run_id)
        self.assertEqual(trace.confirmation_executions[0].handoff_ticket_id, ticket.id)
        self.assertEqual(self.confirm(request_id).status_code, 422)
        self.assertEqual(self.counts(), (1, 1))
        with patch("app.api.conversations.DeepSeekLLMClient",
                   side_effect=AssertionError("Agent must not run after handoff")):
            follow_up = self.client.post(
                f"/conversations/{self.conversation_id}/messages",
                headers=self.headers, json={"content": "人工什么时候回复？"},
            )
        self.assertEqual(follow_up.status_code, 201, follow_up.text)
        self.assertEqual(follow_up.json()["conversation_status"], "HANDOFF_PENDING")
        self.assertEqual(follow_up.json()["output_messages"], [])

        with self.factory() as db:
            ticket = db.scalar(select(HandoffTicket))
            ticket_id = ticket.id
        accepted = self.client.post(
            f"/support/handoffs/{ticket_id}/accept",
            headers={"X-Support-Agent-Id": "1"},
        )
        self.assertEqual(accepted.status_code, 200, accepted.text)
        reviewed = self.client.post(
            f"/support/handoffs/{ticket_id}/warranty/approve",
            headers={"X-Support-Agent-Id": "1"},
            json={"resolution": "REPAIR", "review_note": "核实后同意进入维修处理"},
        )
        self.assertEqual(reviewed.status_code, 200, reviewed.text)
        self.assertEqual(reviewed.json()["case"]["status"], "PROCESSING")
        self.assertEqual(reviewed.json()["case"]["warranty_resolution"], "REPAIR")
        closed = self.client.post(
            f"/support/handoffs/{ticket_id}/close",
            headers={"X-Support-Agent-Id": "1"},
            json={"resolution_summary": "已告知用户审核决定，维修履约后续处理。"},
        )
        self.assertEqual(closed.status_code, 200, closed.text)
        self.assertEqual(closed.json()["status"], "CLOSED")
        self.assertEqual(closed.json()["conversation_status"], "CLOSED")
        with self.factory() as db:
            case = db.scalar(select(AfterSalesCase))
            self.assertEqual(case.status, AfterSalesStatus.PROCESSING)
            self.assertEqual(case.warranty_resolution.value, "REPAIR")
            self.assertNotEqual(case.status, AfterSalesStatus.COMPLETED)

    def test_cancel_has_no_business_writes(self):
        proposed, _ = self.propose()
        request_id = proposed.json()["confirmation"]["id"]
        cancelled = self.client.post(f"/confirmations/{request_id}/cancel",
                                     headers=self.headers, json={})
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(cancelled.json()["status"], "CANCELLED")
        self.assertEqual(self.counts(), (0, 0))
        self.assertEqual(self.confirm(request_id).status_code, 422)

    def test_deny_fails_without_case_or_handoff(self):
        proposed, _ = self.propose()
        request_id = proposed.json()["confirmation"]["id"]
        with self.factory() as db:
            db.get(Order, self.order_id).status = OrderStatus.SHIPPED
            db.commit()
        failed = self.confirm(request_id)
        self.assertEqual(failed.status_code, 200, failed.text)
        self.assertEqual(failed.json()["confirmation"]["status"], "FAILED")
        self.assertEqual(failed.json()["tool_result"]["error"]["code"],
                         "AFTER_SALES_NOT_ELIGIBLE")
        self.assertEqual(self.counts(), (0, 0))

    def test_manual_review_handoffs_without_formal_case(self):
        with self.factory() as db:
            db.get(Order, self.order_id).delivered_at = None
            db.commit()
        proposed, _ = self.propose()
        request_id = proposed.json()["confirmation"]["id"]
        self.assertIn("仅转交人工核实", proposed.json()["confirmation"]["summary"])
        self.assertIn("不会创建正式质保", proposed.json()["confirmation"]["summary"])
        confirmed = self.confirm(request_id)
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        self.assertEqual(confirmed.json()["confirmation"]["status"], "EXECUTED")
        self.assertEqual(confirmed.json()["tool_result"]["data"]["outcome"],
                         "MANUAL_REVIEW_HANDOFF")
        self.assertIn("尚未创建正式质保", confirmed.json()["output_messages"][0]["content"])
        self.assertEqual(self.counts(), (0, 1))
        with self.factory() as db:
            self.assertEqual(db.get(Conversation, self.conversation_id).status,
                             ConversationStatus.HANDOFF_PENDING)

    def test_handoff_failure_rolls_back_created_case(self):
        proposed, _ = self.propose()
        request_id = proposed.json()["confirmation"]["id"]
        with patch.object(HandoffService, "request_handoff",
                          side_effect=RuntimeError("private failure")) as handoff_call:
            failed = self.confirm(request_id)
        self.assertEqual(handoff_call.call_count, 1)
        self.assertEqual(failed.status_code, 200, failed.text)
        self.assertEqual(failed.json()["confirmation"]["status"], "FAILED")
        self.assertEqual(failed.json()["tool_result"]["error"]["code"], "ACTION_TOOL_FAILED")
        self.assertNotIn("private failure", failed.text)
        self.assertEqual(self.counts(), (0, 0))
        with self.factory() as db:
            request = db.get(ConfirmationRequest, request_id)
            execution = db.scalar(select(ConfirmationExecution).where(
                ConfirmationExecution.confirmation_request_id == request_id,
            ))
            self.assertEqual(execution.status, ConfirmationExecutionStatus.FAILED)
            self.assertEqual((execution.error_code, execution.error_class,
                              execution.confirmation_status, execution.after_sales_case_id,
                              execution.handoff_ticket_id),
                             ("ACTION_TOOL_FAILED", ToolErrorClass.TOOL_TECHNICAL_ERROR,
                              ConfirmationStatus.FAILED, None, None))
            self.assertEqual(db.get(Conversation, self.conversation_id).status,
                             ConversationStatus.AGENT_ACTIVE)

    def test_existing_case_denied_and_not_reexecuted(self):
        proposed, _ = self.propose()
        request_id = proposed.json()["confirmation"]["id"]
        with self.factory() as db:
            db.add(AfterSalesCase(user_id=self.user_id, order_item_id=self.item_id,
                                  type=AfterSalesType.REFUND, reason="existing",
                                  status=AfterSalesStatus.PENDING))
            db.commit()
        denied = self.confirm(request_id)
        self.assertEqual(denied.json()["confirmation"]["status"], "FAILED")
        self.assertEqual(self.counts(), (1, 0))
        self.assertEqual(self.confirm(request_id).status_code, 422)

    def _assert_inactive_blocks(self, state):
        proposed, _ = self.propose()
        request_id = proposed.json()["confirmation"]["id"]
        with self.factory() as db:
            handoffs = HandoffService(HandoffRepository(db), ConversationRepository(db))
            ticket = handoffs.request_handoff(
                self.conversation_id, HandoffReason.USER_REQUEST, "other handoff",
            )
            if state in ("HUMAN_ACTIVE", "CLOSED"):
                handoffs.accept_handoff(ticket.id, 1)
            if state == "CLOSED":
                handoffs.close_handoff(ticket.id, "人工处理完成")
        refused = self.confirm(request_id)
        self.assertEqual(refused.status_code, 422)
        self.assertEqual(refused.json()["error"]["code"],
                         "CONFIRMATION_CONVERSATION_INACTIVE")
        self.assertEqual(self.counts(), (0, 1))

    def test_handoff_pending_blocks_confirm(self):
        self._assert_inactive_blocks("HANDOFF_PENDING")

    def test_human_active_blocks_confirm(self):
        self._assert_inactive_blocks("HUMAN_ACTIVE")

    def test_closed_blocks_confirm(self):
        self._assert_inactive_blocks("CLOSED")

    def test_multi_tool_response_never_proposes_warranty(self):
        def sdk_call(call_id):
            return SimpleNamespace(id=call_id, type="function", function=SimpleNamespace(
                name="submit_warranty_service",
                arguments=(f'{{"order_item_id":{self.item_id},"reason":"left silent",'
                           '"handoff_summary":"manual review"}'),
            ))

        sdk = Mock()
        sdk.chat.completions.create.return_value = SimpleNamespace(choices=[SimpleNamespace(
            finish_reason="tool_calls",
            message=SimpleNamespace(content=None, tool_calls=[sdk_call("a"), sdk_call("b")]),
        )])
        provider = DeepSeekLLMClient(
            Settings(postgres_password="test", deepseek_api_key=SecretStr("test-key")), client=sdk,
        )
        with patch("app.api.conversations.DeepSeekLLMClient", return_value=provider):
            response = self.client.post(f"/conversations/{self.conversation_id}/messages",
                                        headers=self.headers, json={"content": "请提交质保"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(sdk.chat.completions.create.call_count, 2)
        self.assertEqual(self.counts(), (0, 0))
        with self.factory() as db:
            self.assertIsNone(db.scalar(select(ConfirmationRequest)))


if __name__ == "__main__":
    unittest.main()
