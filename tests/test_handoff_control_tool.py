from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent.context import ContextBuilder
from app.agent.llm.fake import FakeLLMClient
from app.agent.runtime import AgentRuntime
from app.agent.tools import ToolContext, ToolRegistry, ToolResult
from app.agent.tools.builtin.handoff import RequestHandoffTool
from app.agent.types import LLMResponse, ToolCall
from app.core.exceptions import DuplicateRequest
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import (
    ConfirmationRequest,
    ConfirmationStatus,
    ConversationStatus,
    HandoffReason,
    HandoffStatus,
    HandoffTicket,
    MessageSenderType,
    SupportAgent,
    User,
)
from app.repositories.confirmations import ConfirmationRepository
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.repositories.handoffs import HandoffRepository
from app.services.conversations import ConversationService
from app.services.handoffs import HandoffService
from app.services.handoff_workflows import HandoffWorkflowService


def handoff_call(reason="USER_REQUEST", summary="用户需要人工协助"):
    return LLMResponse(
        tool_call=ToolCall(
            id="handoff-1",
            name="request_handoff",
            arguments={"reason": reason, "summary": summary},
        )
    )


class HandoffControlToolTests(TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(self.engine, expire_on_commit=False)
        with self.factory() as db:
            db.add_all([
                User(name="Handoff Control User"),
                SupportAgent(name="Handoff Control Agent"),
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

    def create_conversation(self):
        with self.factory() as db:
            repository = ConversationRepository(db)
            conversations = ConversationService(repository, MessageRepository(db))
            conversation = conversations.create_conversation(1)
            message = conversations.add_user_message(
                conversation.id, 1, "请安排人工客服处理"
            )
            return conversation.id, message.id

    def workflow(self, db):
        conversation_repository = ConversationRepository(db)
        conversations = ConversationService(
            conversation_repository, MessageRepository(db)
        )
        handoffs = HandoffService(HandoffRepository(db), conversation_repository)
        return HandoffWorkflowService(
            handoffs, conversations, ConfirmationRepository(db)
        )

    def runtime(self, db, conversation_id, script, *, workflow=None):
        conversation_repository = ConversationRepository(db)
        messages = MessageRepository(db)
        conversations = ConversationService(conversation_repository, messages)
        handoffs = HandoffService(HandoffRepository(db), conversation_repository)
        workflow = workflow or HandoffWorkflowService(
            handoffs, conversations, ConfirmationRepository(db)
        )
        registry = ToolRegistry()
        registry.register(RequestHandoffTool(workflow))
        llm = FakeLLMClient(script)
        runtime = AgentRuntime(
            conversations,
            ContextBuilder(conversations, registry),
            llm,
            registry,
            clock=lambda: datetime(2026, 9, 26, tzinfo=timezone.utc),
        )
        return runtime, llm, conversations, registry

    def test_only_supported_business_reasons_and_no_trusted_tool_arguments(self):
        with self.factory() as db:
            workflow = self.workflow(db)
            registry = ToolRegistry()
            registry.register(RequestHandoffTool(workflow))
            for reason in (
                "USER_REQUEST",
                "KNOWLEDGE_INSUFFICIENT",
                "AGENT_CANNOT_RESOLVE",
            ):
                with self.subTest(reason=reason):
                    arguments = registry.validate_arguments(
                        "request_handoff",
                        {"reason": reason, "summary": "用户明确需要人工"},
                    )
                    self.assertNotIsInstance(arguments, ToolResult)
            for reason in ("TOOL_FAILURE", "SYSTEM_ERROR"):
                with self.subTest(reason=reason):
                    result = registry.validate_arguments(
                        "request_handoff",
                        {"reason": reason, "summary": "内部错误原因不可选"},
                    )
                    self.assertIsInstance(result, ToolResult)
                    self.assertEqual(result.error.code, "TOOL_ARGUMENTS_INVALID")
            for trusted in ("user_id", "conversation_id"):
                result = registry.validate_arguments(
                    "request_handoff",
                    {
                        "reason": "USER_REQUEST",
                        "summary": "用户需要人工",
                        trusted: 1,
                    },
                )
                self.assertIsInstance(result, ToolResult)
                self.assertEqual(result.error.code, "TOOL_ARGUMENTS_INVALID")

    def test_runtime_success_persists_notice_and_terminates_the_turn(self):
        conversation_id, user_message_id = self.create_conversation()
        with self.factory() as db:
            runtime, llm, conversations, registry = self.runtime(
                db,
                conversation_id,
                [handoff_call(), LLMResponse(final_answer="这条回复不应执行")],
            )
            result = runtime.process_turn(conversation_id, user_message_id)
            self.assertEqual(len(llm.calls), 1)
            self.assertIn(
                "request_handoff",
                {definition.name for definition in llm.calls[0].tools},
            )
            self.assertEqual(result.sender_type, MessageSenderType.SYSTEM)
            self.assertEqual(result.content, "已为您转接人工客服，请稍候。")
            self.assertEqual(result.sequence_no, 2)
            self.assertFalse(registry.get("request_handoff").requires_confirmation)
            self.assertEqual(
                conversations.get_conversation_for_runtime(conversation_id).status,
                ConversationStatus.HANDOFF_PENDING,
            )
            ticket = db.scalar(
                select(HandoffTicket).where(
                    HandoffTicket.conversation_id == conversation_id
                )
            )
            self.assertEqual(ticket.reason, HandoffReason.USER_REQUEST)
            self.assertEqual(ticket.status, HandoffStatus.PENDING)

    def test_terminal_handoff_can_succeed_on_last_runtime_step(self):
        conversation_id, user_message_id = self.create_conversation()
        with self.factory() as db:
            runtime, llm, _conversations, _registry = self.runtime(
                db, conversation_id, [handoff_call()]
            )
            runtime.max_steps = 1
            result = runtime.process_turn(conversation_id, user_message_id)
            self.assertEqual(len(llm.calls), 1)
            self.assertEqual(result.sender_type, MessageSenderType.SYSTEM)
            self.assertEqual(result.content, "已为您转接人工客服，请稍候。")

    def test_control_failure_is_returned_to_model_without_claiming_success(self):
        conversation_id, user_message_id = self.create_conversation()
        failure = DuplicateRequest("已存在转人工工单", code="HANDOFF_ALREADY_EXISTS")
        workflow = Mock(spec=HandoffWorkflowService)
        workflow.request_handoff.side_effect = failure
        with self.factory() as db:
            runtime, llm, _conversations, _registry = self.runtime(
                db,
                conversation_id,
                [
                    handoff_call(),
                    LLMResponse(final_answer="当前未能成功转接人工，请稍后再试。"),
                ],
                workflow=workflow,
            )
            result = runtime.process_turn(conversation_id, user_message_id)
            self.assertEqual(len(llm.calls), 2)
            self.assertEqual(result.sender_type, MessageSenderType.AGENT)
            self.assertIn("未能成功", result.content)
            tool_result = llm.calls[1].messages[-1]
            self.assertEqual(tool_result.role.value, "TOOL")
            import json

            self.assertEqual(
                json.loads(tool_result.content)["error"]["code"],
                "HANDOFF_ALREADY_EXISTS",
            )
            self.assertIsNone(
                db.scalar(
                    select(HandoffTicket.id).where(
                        HandoffTicket.conversation_id == conversation_id
                    )
                )
            )

    def test_pending_confirmation_is_cancelled_with_handoff_and_notice(self):
        conversation_id, _ = self.create_conversation()
        with self.factory() as db:
            pending = ConfirmationRequest(
                conversation_id=conversation_id,
                tool_name="create_self_service_case",
                arguments={"order_item_id": 1},
                summary="旧待确认请求",
                status=ConfirmationStatus.PENDING,
            )
            db.add(pending)
            db.commit()
            pending_id = pending.id
            result = self.workflow(db).request_handoff(
                user_id=1,
                conversation_id=conversation_id,
                reason=HandoffReason.USER_REQUEST,
                summary="用户要求人工处理",
                system_message="已为您转接人工客服，请稍候。",
            )
            self.assertEqual(result.ticket.status, HandoffStatus.PENDING)
            self.assertEqual(result.system_message.sender_type, MessageSenderType.SYSTEM)
            self.assertEqual(result.system_message.conversation_id, conversation_id)
            db.refresh(pending)
            self.assertEqual(pending.status, ConfirmationStatus.CANCELLED)
            self.assertIsNotNone(pending.resolved_at)

        with self.factory() as db:
            pending = db.get(ConfirmationRequest, pending_id)
            conversation = ConversationRepository(db).get(conversation_id)
            messages = MessageRepository(db).list_for_conversation(conversation_id)
            self.assertEqual(pending.status, ConfirmationStatus.CANCELLED)
            self.assertEqual(conversation.status, ConversationStatus.HANDOFF_PENDING)
            self.assertEqual(messages[-1].sender_type, MessageSenderType.SYSTEM)

    def test_handoff_failure_rolls_back_confirmation_ticket_status_and_notice(self):
        conversation_id, _ = self.create_conversation()
        with self.factory() as db:
            pending = ConfirmationRequest(
                conversation_id=conversation_id,
                tool_name="create_self_service_case",
                arguments={"order_item_id": 1},
                summary="待确认请求",
                status=ConfirmationStatus.PENDING,
            )
            db.add(pending)
            db.commit()
            pending_id = pending.id
            workflow = self.workflow(db)
            with patch.object(
                workflow.conversations,
                "add_system_message",
                side_effect=RuntimeError("notice persistence failed"),
            ):
                with self.assertRaises(RuntimeError):
                    workflow.request_handoff(
                        user_id=1,
                        conversation_id=conversation_id,
                        reason=HandoffReason.KNOWLEDGE_INSUFFICIENT,
                        summary="知识不足，需要人工处理",
                        system_message="已为您转接人工客服，请稍候。",
                    )

        with self.factory() as db:
            pending = db.get(ConfirmationRequest, pending_id)
            conversation = ConversationRepository(db).get(conversation_id)
            ticket = db.scalar(
                select(HandoffTicket).where(
                    HandoffTicket.conversation_id == conversation_id
                )
            )
            messages = MessageRepository(db).list_for_conversation(conversation_id)
            self.assertEqual(pending.status, ConfirmationStatus.PENDING)
            self.assertEqual(conversation.status, ConversationStatus.AGENT_ACTIVE)
            self.assertIsNone(ticket)
            self.assertEqual(len(messages), 1)

    def test_conversation_api_returns_system_notice_and_skips_agent_after_handoff(self):
        conversation_id, _ = self.create_conversation()
        with self.factory() as db:
            pending = ConfirmationRequest(
                conversation_id=conversation_id,
                tool_name="create_self_service_case",
                arguments={"order_item_id": 1},
                summary="待确认请求",
                status=ConfirmationStatus.PENDING,
            )
            db.add(pending)
            db.commit()
            pending_id = pending.id

        llm = FakeLLMClient([handoff_call()])
        with patch("app.api.conversations.DeepSeekLLMClient", return_value=llm):
            response = self.client.post(
                f"/conversations/{conversation_id}/messages",
                headers={"X-User-Id": "1"},
                json={"content": "请转人工"},
            )
        self.assertEqual(response.status_code, 201, response.text)
        body = response.json()
        self.assertEqual(body["conversation_status"], "HANDOFF_PENDING")
        self.assertEqual(len(body["output_messages"]), 1)
        self.assertEqual(body["output_messages"][0]["sender_type"], "SYSTEM")
        self.assertEqual(body["output_messages"][0]["content"], "已为您转接人工客服，请稍候。")
        self.assertIsNone(body["confirmation"])
        self.assertEqual(len(llm.calls), 1)
        with self.factory() as db:
            pending = db.get(ConfirmationRequest, pending_id)
            self.assertEqual(pending.status, ConfirmationStatus.CANCELLED)
            ticket = db.scalar(
                select(HandoffTicket).where(
                    HandoffTicket.conversation_id == conversation_id
                )
            )
            ticket_id = ticket.id
            self.assertEqual(ticket.reason, HandoffReason.USER_REQUEST)

        with patch(
            "app.api.conversations.DeepSeekLLMClient",
            side_effect=AssertionError("Agent must not run after Handoff"),
        ):
            follow_up = self.client.post(
                f"/conversations/{conversation_id}/messages",
                headers={"X-User-Id": "1"},
                json={"content": "补充信息"},
            )
        self.assertEqual(follow_up.status_code, 201, follow_up.text)
        self.assertEqual(follow_up.json()["conversation_status"], "HANDOFF_PENDING")
        self.assertEqual(follow_up.json()["output_messages"], [])

        accepted = self.client.post(
            f"/support/handoffs/{ticket_id}/accept",
            headers={"X-Support-Agent-Id": "1"},
        )
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertEqual(accepted.json()["conversation_status"], "HUMAN_ACTIVE")

        human_message = self.client.post(
            f"/support/handoffs/{ticket_id}/messages",
            headers={"X-Support-Agent-Id": "1"},
            json={"content": "我来继续协助您处理。"},
        )
        self.assertEqual(human_message.status_code, 201, human_message.text)
        self.assertEqual(human_message.json()["sender_type"], "HUMAN")
        with patch(
            "app.api.conversations.DeepSeekLLMClient",
            side_effect=AssertionError("Agent must not reply after handoff"),
        ):
            user_follow_up = self.client.post(
                f"/conversations/{conversation_id}/messages",
                headers={"X-User-Id": "1"},
                json={"content": "这是补充说明。"},
            )
        self.assertEqual(user_follow_up.status_code, 201, user_follow_up.text)
        self.assertEqual(user_follow_up.json()["conversation_status"], "HUMAN_ACTIVE")
        self.assertEqual(user_follow_up.json()["output_messages"], [])

        closed = self.client.post(
            f"/support/handoffs/{ticket_id}/close",
            headers={"X-Support-Agent-Id": "1"},
            json={"resolution_summary": "已与用户沟通并说明后续处理步骤。"},
        )
        self.assertEqual(closed.status_code, 200, closed.text)
        self.assertEqual(closed.json()["status"], "CLOSED")
        self.assertEqual(closed.json()["conversation_status"], "CLOSED")


if __name__ == "__main__":
    import unittest

    unittest.main()
