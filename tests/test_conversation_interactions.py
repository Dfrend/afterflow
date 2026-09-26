"""Conversation API orchestration tests; no external LLM or PostgreSQL needed."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.agent.exceptions import LLMError
from app.agent.llm.fake import FakeLLMClient
from app.agent.types import LLMResponse, ToolCall
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import HandoffReason, MessageSenderType, SupportAgent, User
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.repositories.handoffs import HandoffRepository
from app.services.conversations import ConversationService
from app.services.handoffs import HandoffService


class ConversationInteractionTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.engine = create_engine(
            f"sqlite+pysqlite:///{Path(self.directory.name) / 'interactions.db'}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(self.engine, expire_on_commit=False)
        with self.factory() as db:
            db.add_all([User(name="Alice"), User(name="Bob"), SupportAgent(name="Agent One")])
            db.commit()

        def override_db():
            with self.factory() as db:
                self.request_db = db
                yield db

        app.dependency_overrides[get_db] = override_db
        self.client = TestClient(app)
        self.headers = {"X-User-Id": "1"}
        self.conversation_id = self.client.post("/conversations", headers=self.headers, json={}).json()["id"]
        self.url = f"/conversations/{self.conversation_id}/messages"

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.clear()
        self.engine.dispose()
        self.directory.cleanup()

    @staticmethod
    def services(db):
        repository = ConversationRepository(db)
        return (
            ConversationService(repository, MessageRepository(db)),
            HandoffService(HandoffRepository(db), repository),
        )

    def test_active_user_tool_agent_and_committed_boundary(self):
        class CheckingLLM(FakeLLMClient):
            def generate(inner, messages, tools):
                assert not self.request_db.in_transaction()
                with self.factory() as check_db:
                    service, _ = self.services(check_db)
                    history = service.list_messages(self.conversation_id, 1)
                    assert len(history) >= 1 and history[0].sender_type == MessageSenderType.USER
                return super().generate(messages, tools)

        llm = CheckingLLM([
            LLMResponse(tool_call=ToolCall(id="c1", name="list_user_orders", arguments={})),
            LLMResponse(final_answer="目前没有订单。"),
        ])
        with patch("app.api.conversations.DeepSeekLLMClient", return_value=llm):
            response = self.client.post(self.url, headers=self.headers, json={"content": "我的订单？"})
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["conversation_status"], "AGENT_ACTIVE")
        self.assertEqual((body["user_message"]["sender_type"], body["user_message"]["sequence_no"]), ("USER", 1))
        self.assertEqual([(message["sender_type"], message["sequence_no"]) for message in body["output_messages"]],
                         [("AGENT", 2)])
        self.assertEqual(body["output_messages"][0]["content"], "目前没有订单。")
        self.assertEqual(len(llm.calls), 2)
        self.assertEqual(len(self.client.get(self.url, headers=self.headers).json()), 2)

    def test_handoff_pending_and_human_active_only_save_user(self):
        with self.factory() as db:
            _, handoff = self.services(db)
            ticket = handoff.request_handoff(self.conversation_id, HandoffReason.USER_REQUEST, "转人工")
            ticket_id = ticket.id
        with patch("app.api.conversations.DeepSeekLLMClient", side_effect=AssertionError("LLM must not run")):
            pending = self.client.post(self.url, headers=self.headers, json={"content": "还在吗"})
            self.assertEqual(pending.status_code, 201)
            self.assertEqual(pending.json()["conversation_status"], "HANDOFF_PENDING")
            self.assertEqual(pending.json()["output_messages"], [])
            with self.factory() as db:
                _, handoff = self.services(db)
                handoff.accept_handoff(ticket_id, 1)
            human = self.client.post(self.url, headers=self.headers, json={"content": "补充信息"})
            self.assertEqual(human.status_code, 201)
            self.assertEqual(human.json()["conversation_status"], "HUMAN_ACTIVE")
            self.assertEqual(human.json()["output_messages"], [])
        self.assertEqual(len(self.client.get(self.url, headers=self.headers).json()), 2)

    def test_closed_ownership_and_sender_rules_remain_in_service(self):
        other = self.client.post(self.url, headers={"X-User-Id": "2"}, json={"content": "越权"})
        self.assertEqual(other.status_code, 403)
        self.assertEqual(self.client.get(self.url, headers=self.headers).json(), [])
        spoof = self.client.post(self.url, headers=self.headers, json={"content": "伪造", "sender_type": "AGENT"})
        self.assertEqual(spoof.status_code, 422)
        self.client.post(f"/conversations/{self.conversation_id}/close", headers=self.headers)
        closed = self.client.post(self.url, headers=self.headers, json={"content": "已关闭"})
        self.assertEqual(closed.status_code, 422)
        self.assertEqual(closed.json()["error"]["code"], "CONVERSATION_CLOSED")
        self.assertEqual(self.client.get(self.url, headers=self.headers).json(), [])

    def test_agent_failure_keeps_user_message(self):
        llm = FakeLLMClient([LLMError("provider secret"), LLMError("provider secret")])
        with patch("app.api.conversations.DeepSeekLLMClient", return_value=llm):
            response = self.client.post(self.url, headers=self.headers, json={"content": "帮我查询"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "AGENT_TURN_FAILED")
        self.assertNotIn("provider secret", str(response.json()))
        history = self.client.get(self.url, headers=self.headers).json()
        self.assertEqual([(message["sender_type"], message["sequence_no"]) for message in history], [("USER", 1)])
        self.assertEqual(response.json()["error"]["details"]["user_message_id"], history[0]["id"])

    def test_state_change_during_llm_prevents_agent_message(self):
        class SwitchingLLM(FakeLLMClient):
            def generate(inner, messages, tools):
                with self.factory() as db:
                    _, handoff = self.services(db)
                    handoff.request_handoff(self.conversation_id, HandoffReason.USER_REQUEST, "同步切换")
                return super().generate(messages, tools)

        llm = SwitchingLLM([LLMResponse(final_answer="迟到的回复")])
        with patch("app.api.conversations.DeepSeekLLMClient", return_value=llm):
            response = self.client.post(self.url, headers=self.headers, json={"content": "转人工"})
        self.assertEqual(response.status_code, 503)
        history = self.client.get(self.url, headers=self.headers).json()
        self.assertEqual([message["sender_type"] for message in history], ["USER"])
        self.assertEqual(self.client.get(f"/conversations/{self.conversation_id}", headers=self.headers).json()["status"],
                         "HANDOFF_PENDING")
