"""End-to-end ordinary after-sales Action Tool flow with a scripted LLM."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.agent.llm.deepseek import DeepSeekLLMClient
from app.agent.llm.fake import FakeLLMClient
from app.agent.types import LLMResponse, ToolCall
from app.core.config import Settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import (
    AfterSalesCase, AfterSalesStatus, AfterSalesType, AgentRun, AgentRunStatus, AgentStep,
    ConfirmationExecution, ConfirmationExecutionStatus, ConfirmationRequest,
    ConfirmationStatus, ConversationStatus, HandoffOrigin, Message, Order, OrderItem,
    OrderStatus, Product, SupportAgent, ToolErrorClass, ToolObservation, User,
)
from app.repositories.after_sales import AfterSalesRepository
from app.repositories.conversations import ConversationRepository
from app.repositories.handoffs import HandoffRepository
from app.repositories.orders import OrderRepository
from app.repositories.products import ProductRepository
from app.services.after_sales import AfterSalesService
from app.services.confirmation_executions import ConfirmationExecutionService
from app.services.agent_traces import AgentTraceService
from app.services.handoffs import HandoffService
from app.services.orders import OrderService
from app.services.products import ProductService
from app.models import HandoffReason
from pydantic import SecretStr


class ActionConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.engine = create_engine(
            f"sqlite+pysqlite:///{Path(self.directory.name) / 'actions.db'}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(self.engine, expire_on_commit=False)
        with self.factory() as db:
            user = User(name="Action owner")
            stranger = User(name="Other")
            product = Product(name="Test Earbuds", model="E1", category="Electronics",
                              price=Decimal("99.00"))
            order = Order(user=user, status=OrderStatus.DELIVERED, total_amount=Decimal("99.00"))
            item = OrderItem(
                order=order, product=product, quantity=1, unit_price=Decimal("99.00"),
                warranty_provider="BRAND", warranty_months=12,
            )
            db.add_all([user, stranger, product, order, item, SupportAgent(name="Agent One")])
            db.commit()
            self.user_id, self.item_id, self.order_id = user.id, item.id, order.id

        def override_db():
            with self.factory() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        self.client = TestClient(app)
        self.headers = {"X-User-Id": str(self.user_id)}
        self.conversation_id = self.client.post("/conversations", headers=self.headers, json={}).json()["id"]
        self.message_url = f"/conversations/{self.conversation_id}/messages"

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.clear()
        self.engine.dispose()
        self.directory.cleanup()

    def count_cases(self):
        with self.factory() as db:
            return db.scalar(select(func.count()).select_from(AfterSalesCase))

    def propose(self, *, kind="RETURN_REFUND", reason="  不再需要  ", order_item_id=None):
        llm = FakeLLMClient([LLMResponse(tool_call=ToolCall(
            id="action-1", name="create_self_service_case",
            arguments={"order_item_id": order_item_id or self.item_id,
                       "after_sales_type": kind, "reason": reason},
        ))])
        with patch("app.api.conversations.DeepSeekLLMClient", return_value=llm):
            response = self.client.post(self.message_url, headers=self.headers,
                                        json={"content": "请提交普通售后"})
        return response, llm

    def test_proposal_then_confirm_uses_frozen_arguments_once(self):
        proposed, llm = self.propose()
        self.assertEqual(proposed.status_code, 201, proposed.text)
        body = proposed.json()
        self.assertEqual(self.count_cases(), 0)
        self.assertEqual(body["confirmation"]["status"], "PENDING")
        self.assertEqual(body["confirmation"]["arguments"], {
            "order_item_id": self.item_id, "after_sales_type": "RETURN_REFUND", "reason": "不再需要",
        })
        self.assertIn("Test Earbuds", body["confirmation"]["summary"])
        self.assertIn("退货退款", body["confirmation"]["summary"])
        self.assertEqual(body["output_messages"][0]["sender_type"], "AGENT")
        self.assertEqual(len(llm.calls), 1)
        self.assertIn("create_self_service_case", {tool.name for tool in llm.calls[0].tools})

        request_id = body["confirmation"]["id"]
        with self.factory() as db:
            request = db.get(ConfirmationRequest, request_id)
            self.assertEqual(request.status, ConfirmationStatus.PENDING)
            self.assertIsNotNone(request.source_agent_run_id)
            self.assertEqual(request.source_agent_step_no, 1)
            run = db.get(AgentRun, request.source_agent_run_id)
            step = db.scalar(select(AgentStep).where(
                AgentStep.run_id == run.id, AgentStep.step_no == request.source_agent_step_no,
            ))
            proposal = db.scalar(select(ToolObservation).where(
                ToolObservation.run_id == run.id, ToolObservation.step_no == request.source_agent_step_no,
            ))
            self.assertEqual(run.status, AgentRunStatus.WAITING_CONFIRMATION)
            self.assertEqual(db.get(Message, run.trigger_message_id).sender_type.value, "USER")
            self.assertEqual(step.confirmation_request_id, request.id)
            self.assertEqual(proposal.tool_name, "create_self_service_case")
            self.assertEqual(proposal.confirmation_request_id, request.id)
            self.assertFalse(proposal.was_executed)
            self.assertEqual(run.tool_execution_count, 0)
            self.assertIsNone(db.scalar(select(ConfirmationExecution).where(
                ConfirmationExecution.confirmation_request_id == request.id,
            )))
            run_id = run.id
            run_duration_before_confirm = run.duration_ms

        confirm_url = f"/confirmations/{request_id}/confirm"
        for payload in ({"reason": "修改原因"}, {"order_item_id": 999},
                        {"after_sales_type": "WARRANTY_SERVICE"},
                        {"tool_name": "other", "arguments": {}}):
            self.assertEqual(self.client.post(confirm_url, headers=self.headers, json=payload).status_code, 422)
        self.assertEqual(self.count_cases(), 0)
        self.assertEqual(self.client.post(confirm_url, headers={"X-User-Id": "2"}, json={}).status_code, 403)
        confirmed = self.client.post(confirm_url, headers=self.headers, json={})
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        executed = confirmed.json()
        self.assertEqual(executed["confirmation"]["status"], "EXECUTED")
        self.assertIsNotNone(executed["confirmation"]["resolved_at"])
        self.assertEqual(executed["tool_result"]["success"], True)
        self.assertIn("申请已创建", executed["output_messages"][0]["content"])
        self.assertEqual(executed["output_messages"][0]["sender_type"], "AGENT")
        self.assertEqual(self.count_cases(), 1)
        with self.factory() as db:
            case = db.scalar(select(AfterSalesCase))
            execution = db.scalar(select(ConfirmationExecution).where(
                ConfirmationExecution.confirmation_request_id == request_id,
            ))
            request = db.get(ConfirmationRequest, request_id)
            run = db.get(AgentRun, run_id)
            self.assertEqual((case.user_id, case.order_item_id, case.type, case.reason, case.status),
                             (self.user_id, self.item_id, AfterSalesType.RETURN_REFUND,
                              "不再需要", AfterSalesStatus.PENDING))
            self.assertEqual((execution.confirmation_request_id, execution.source_agent_run_id,
                              execution.tool_name, execution.status, execution.error_code,
                              execution.confirmation_status, execution.after_sales_case_id,
                              execution.handoff_ticket_id, execution.output_message_id),
                             (request_id, run_id, "create_self_service_case",
                              ConfirmationExecutionStatus.SUCCEEDED, None,
                              ConfirmationStatus.EXECUTED, case.id, None,
                              executed["output_messages"][0]["id"]))
            self.assertLessEqual(execution.started_at, execution.finished_at)
            self.assertGreaterEqual(execution.duration_ms, 0)
            self.assertEqual(request.status, execution.confirmation_status)
            self.assertEqual((run.status, run.duration_ms),
                             (AgentRunStatus.WAITING_CONFIRMATION, run_duration_before_confirm))
            trace = AgentTraceService(self.factory).get_run(run_id)
            self.assertEqual(trace.confirmation_executions[0].after_sales_case_id, case.id)
            self.assertEqual(trace.steps[0].confirmation_request.status, ConfirmationStatus.EXECUTED)
        repeated = self.client.post(confirm_url, headers=self.headers, json={})
        self.assertEqual(repeated.status_code, 422)
        self.assertEqual(repeated.json()["error"]["code"], "CONFIRMATION_STATE_INVALID")
        self.assertEqual(self.count_cases(), 1)

    def test_cancel_does_not_execute_and_cannot_confirm(self):
        proposed, _ = self.propose()
        request_id = proposed.json()["confirmation"]["id"]
        cancelled = self.client.post(f"/confirmations/{request_id}/cancel", headers=self.headers, json={})
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(cancelled.json()["status"], "CANCELLED")
        self.assertEqual(self.count_cases(), 0)
        with self.factory() as db:
            request = db.get(ConfirmationRequest, request_id)
            self.assertEqual(request.status, ConfirmationStatus.CANCELLED)
            self.assertIsNone(db.scalar(select(ConfirmationExecution).where(
                ConfirmationExecution.confirmation_request_id == request_id,
            )))
            run = db.get(AgentRun, request.source_agent_run_id)
            self.assertEqual(run.status, AgentRunStatus.WAITING_CONFIRMATION)
            self.assertEqual(run.confirmation_requests[0].status, ConfirmationStatus.CANCELLED)
        repeated = self.client.post(f"/confirmations/{request_id}/confirm", headers=self.headers, json={})
        self.assertEqual(repeated.json()["error"]["code"], "CONFIRMATION_STATE_INVALID")
        self.assertEqual(self.count_cases(), 0)

    def test_confirmation_trace_failure_does_not_change_committed_business_result(self):
        proposed, _ = self.propose()
        request_id = proposed.json()["confirmation"]["id"]
        trace = Mock(spec=AgentTraceService)
        trace.record_confirmation_execution.side_effect = RuntimeError("trace store unavailable")

        result = ConfirmationExecutionService(self.engine, trace_service=trace).confirm(
            request_id, self.user_id,
        )

        self.assertEqual(result.confirmation.status, ConfirmationStatus.EXECUTED)
        self.assertEqual(result.tool_result.success, True)
        self.assertEqual(self.count_cases(), 1)
        with self.factory() as db:
            self.assertEqual(db.get(ConfirmationRequest, request_id).status, ConfirmationStatus.EXECUTED)
        trace.record_confirmation_execution.assert_called_once()

    def test_concurrent_confirm_creates_one_case(self):
        proposed, _ = self.propose()
        request_id = proposed.json()["confirmation"]["id"]

        def confirm_once():
            try:
                return ConfirmationExecutionService(self.engine).confirm(request_id, self.user_id).confirmation.status
            except Exception as exc:
                return getattr(exc, "code", type(exc).__name__)

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(lambda _: confirm_once(), range(2)))
        self.assertEqual(outcomes.count(ConfirmationStatus.EXECUTED), 1, outcomes)
        self.assertEqual(outcomes.count("CONFIRMATION_STATE_INVALID"), 1, outcomes)
        self.assertEqual(self.count_cases(), 1)

    def test_technical_action_failure_is_not_retried(self):
        proposed, _ = self.propose()
        request_id = proposed.json()["confirmation"]["id"]
        real_tools = ConfirmationExecutionService._tools
        calls = 0

        def failing_tools(db, **kwargs):
            nonlocal calls
            registry = real_tools(db, **kwargs)
            tool = registry.get("create_self_service_case")

            def fail_once(context, arguments):
                nonlocal calls
                calls += 1
                raise RuntimeError("private database detail")

            tool.execute = fail_once
            return registry

        with patch.object(ConfirmationExecutionService, "_tools", side_effect=failing_tools):
            failed = self.client.post(f"/confirmations/{request_id}/confirm", headers=self.headers, json={})
        self.assertEqual(failed.status_code, 200, failed.text)
        self.assertEqual(failed.json()["confirmation"]["status"], "FAILED")
        self.assertEqual(failed.json()["tool_result"]["error"]["code"], "ACTION_TOOL_FAILED")
        self.assertNotIn("private database detail", failed.text)
        self.assertEqual(calls, 1)
        self.assertEqual(self.count_cases(), 0)
        with self.factory() as db:
            execution = db.scalar(select(ConfirmationExecution).where(
                ConfirmationExecution.confirmation_request_id == request_id,
            ))
            self.assertEqual((execution.status, execution.error_code, execution.error_class,
                              execution.confirmation_status, execution.after_sales_case_id),
                             (ConfirmationExecutionStatus.FAILED, "ACTION_TOOL_FAILED",
                              ToolErrorClass.TOOL_TECHNICAL_ERROR, ConfirmationStatus.FAILED, None))

    def test_service_deny_and_duplicate_fail_without_retry(self):
        with self.factory() as db:
            order = db.get(Order, self.order_id)
            order.status = OrderStatus.SHIPPED
            db.commit()
        proposed, _ = self.propose(kind="REFUND")
        request_id = proposed.json()["confirmation"]["id"]
        failed = self.client.post(f"/confirmations/{request_id}/confirm", headers=self.headers, json={})
        self.assertEqual(failed.status_code, 200, failed.text)
        self.assertEqual(failed.json()["confirmation"]["status"], "FAILED")
        self.assertEqual(failed.json()["tool_result"]["error"]["code"], "AFTER_SALES_NOT_ELIGIBLE")
        self.assertIn("未能创建", failed.json()["output_messages"][0]["content"])
        self.assertEqual(self.count_cases(), 0)
        with self.factory() as db:
            execution = db.scalar(select(ConfirmationExecution).where(
                ConfirmationExecution.confirmation_request_id == request_id,
            ))
            self.assertEqual((execution.status, execution.error_code, execution.error_class,
                              execution.confirmation_status),
                             (ConfirmationExecutionStatus.FAILED, "AFTER_SALES_NOT_ELIGIBLE",
                              ToolErrorClass.TOOL_BUSINESS_ERROR, ConfirmationStatus.FAILED))

        with self.factory() as db:
            db.get(Order, self.order_id).status = OrderStatus.DELIVERED
            db.commit()
        proposed, _ = self.propose(kind="EXCHANGE")
        request_id = proposed.json()["confirmation"]["id"]
        with self.factory() as db:
            orders = OrderService(OrderRepository(db))
            products = ProductService(ProductRepository(db))
            after_sales = AfterSalesService(AfterSalesRepository(db), orders, products)
            from app.schemas.after_sales import AfterSalesCaseCreate
            after_sales.create_self_service_case(self.user_id, AfterSalesCaseCreate(
                order_item_id=self.item_id, after_sales_type="REFUND", reason="Existing",
            ))
        duplicate = self.client.post(f"/confirmations/{request_id}/confirm", headers=self.headers, json={})
        self.assertEqual(duplicate.status_code, 200, duplicate.text)
        self.assertEqual(duplicate.json()["confirmation"]["status"], "FAILED")
        self.assertEqual(duplicate.json()["tool_result"]["error"]["code"], "DUPLICATE_AFTER_SALES_CASE")
        self.assertEqual(self.count_cases(), 1)

    def test_state_change_blocks_execution(self):
        proposed, _ = self.propose()
        request_id = proposed.json()["confirmation"]["id"]
        with self.factory() as db:
            conversations = ConversationRepository(db)
            handoffs = HandoffService(HandoffRepository(db), conversations)
            handoffs.request_handoff(self.conversation_id, HandoffReason.USER_REQUEST, "Need help")
        response = self.client.post(f"/confirmations/{request_id}/confirm", headers=self.headers, json={})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"]["code"], "CONFIRMATION_CONVERSATION_INACTIVE")
        self.assertEqual(self.count_cases(), 0)
        with self.factory() as db:
            self.assertEqual(db.get(ConfirmationRequest, request_id).status, ConfirmationStatus.PENDING)
            self.assertEqual(db.get(Order, self.order_id).status, OrderStatus.DELIVERED)

    def test_invalid_tool_arguments_and_multi_tool_response_do_not_write(self):
        proposed, llm = self.propose(kind="WARRANTY_SERVICE")
        self.assertEqual(proposed.status_code, 503)  # Fake has no correction response.
        self.assertEqual(self.count_cases(), 0)
        with self.factory() as db:
            self.assertIsNone(db.scalar(select(ConfirmationRequest)))

        def sdk_call(call_id):
            return SimpleNamespace(id=call_id, type="function", function=SimpleNamespace(
                name="create_self_service_case",
                arguments=f'{{"order_item_id":{self.item_id},"after_sales_type":"REFUND","reason":"test"}}',
            ))

        response = SimpleNamespace(choices=[SimpleNamespace(
            finish_reason="tool_calls",
            message=SimpleNamespace(content=None, tool_calls=[sdk_call("a"), sdk_call("b")]),
        )])
        sdk = Mock()
        sdk.chat.completions.create.return_value = response
        provider = DeepSeekLLMClient(
            Settings(postgres_password="test", deepseek_api_key=SecretStr("test-key")), client=sdk,
        )
        with patch("app.api.conversations.DeepSeekLLMClient", return_value=provider):
            multi = self.client.post(self.message_url, headers=self.headers, json={"content": "请退款"})
        self.assertEqual(multi.status_code, 503)
        self.assertEqual(sdk.chat.completions.create.call_count, 2)
        self.assertEqual(self.count_cases(), 0)
        with self.factory() as db:
            self.assertIsNone(db.scalar(select(ConfirmationRequest)))

    def test_read_only_facts_precede_return_refund_confirmation(self):
        with self.factory() as db:
            db.get(Order, self.order_id).delivered_at = datetime.now(timezone.utc) - timedelta(days=1)
            db.commit()
        scripted = FakeLLMClient([
            LLMResponse(tool_call=ToolCall(id="orders", name="list_user_orders", arguments={})),
            LLMResponse(tool_call=ToolCall(id="eligibility", name="check_after_sales_eligibility",
                                           arguments={"order_item_id": self.item_id,
                                                      "after_sales_type": "RETURN_REFUND"})),
            LLMResponse(tool_call=ToolCall(id="propose", name="create_self_service_case",
                                           arguments={"order_item_id": self.item_id,
                                                      "after_sales_type": "RETURN_REFUND",
                                                      "reason": "不再需要"})),
        ])
        with patch("app.api.conversations.DeepSeekLLMClient", return_value=scripted):
            proposed = self.client.post(self.message_url, headers=self.headers,
                                        json={"content": "帮我把昨天收到的耳机退掉。"})
        self.assertEqual(proposed.status_code, 201, proposed.text)
        self.assertEqual(proposed.json()["confirmation"]["status"], "PENDING")
        self.assertEqual(self.count_cases(), 0)
        self.assertEqual(len(scripted.calls), 3)
        tool_messages = [message for call in scripted.calls for message in call.messages
                         if message.role.value == "TOOL"]
        self.assertTrue(any(message.tool_name == "check_after_sales_eligibility"
                            for message in tool_messages))
        eligibility_message = next(message for message in tool_messages
                                   if message.tool_name == "check_after_sales_eligibility")
        self.assertIn('"success": true', eligibility_message.content)
        request_id = proposed.json()["confirmation"]["id"]
        confirmed = self.client.post(f"/confirmations/{request_id}/confirm",
                                     headers=self.headers, json={})
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        self.assertEqual(confirmed.json()["confirmation"]["status"], "EXECUTED")
        self.assertEqual(confirmed.json()["tool_result"]["data"]["type"], "RETURN_REFUND")
        self.assertEqual(self.count_cases(), 1)

    def test_exchange_and_refund_share_confirmation_flow(self):
        for kind in ("EXCHANGE", "REFUND"):
            with self.subTest(kind=kind):
                proposed, _ = self.propose(kind=kind)
                self.assertEqual(proposed.status_code, 201, proposed.text)
                self.assertEqual(self.count_cases(), 0)
                request_id = proposed.json()["confirmation"]["id"]
                confirmed = self.client.post(f"/confirmations/{request_id}/confirm",
                                             headers=self.headers, json={})
                self.assertEqual(confirmed.status_code, 200, confirmed.text)
                self.assertEqual(confirmed.json()["tool_result"]["data"]["type"], kind)
                self.assertEqual(confirmed.json()["confirmation"]["status"], "EXECUTED")
                if kind == "EXCHANGE":
                    with self.factory() as db:
                        first_case = db.scalar(select(AfterSalesCase))
                        db.delete(first_case)
                        db.commit()

    def _assert_changed_resource_fails(self, change, expected):
        proposed, _ = self.propose()
        self.assertEqual(proposed.status_code, 201, proposed.text)
        request_id = proposed.json()["confirmation"]["id"]
        with self.factory() as db:
            if change == "missing":
                db.delete(db.get(OrderItem, self.item_id))
            else:
                db.get(Order, self.order_id).user_id = 2
            db.commit()
        failed = self.client.post(f"/confirmations/{request_id}/confirm",
                                  headers=self.headers, json={})
        self.assertEqual(failed.status_code, 200, failed.text)
        self.assertEqual(failed.json()["confirmation"]["status"], "FAILED")
        self.assertEqual(failed.json()["tool_result"]["error"]["code"], expected)
        self.assertEqual(self.count_cases(), 0)
        repeated = self.client.post(f"/confirmations/{request_id}/confirm",
                                    headers=self.headers, json={})
        self.assertEqual(repeated.status_code, 422)

    def test_missing_item_after_proposal_fails_safely(self):
        self._assert_changed_resource_fails("missing", "ORDER_ITEM_NOT_FOUND")

    def test_changed_ownership_after_proposal_fails_safely(self):
        self._assert_changed_resource_fails("ownership", "ORDER_ACCESS_DENIED")

    def _assert_inactive_conversation_blocks(self, close):
        proposed, _ = self.propose()
        request_id = proposed.json()["confirmation"]["id"]
        with self.factory() as db:
            handoffs = HandoffService(HandoffRepository(db), ConversationRepository(db))
            ticket = handoffs.request_handoff(self.conversation_id, HandoffReason.USER_REQUEST, "Need help")
            handoffs.accept_handoff(ticket.id, 1)
            if close:
                handoffs.close_handoff(ticket.id, "人工处理完成")
        response = self.client.post(f"/confirmations/{request_id}/confirm",
                                    headers=self.headers, json={})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"]["code"],
                         "CONFIRMATION_CONVERSATION_INACTIVE")
        self.assertEqual(self.count_cases(), 0)

    def test_human_active_blocks_confirm(self):
        self._assert_inactive_conversation_blocks(False)

    def test_closed_blocks_confirm(self):
        self._assert_inactive_conversation_blocks(True)


if __name__ == "__main__":
    unittest.main()
