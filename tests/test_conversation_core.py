import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent.llm.fake import FakeLLMClient
from app.agent.types import LLMResponse
from app.core.exceptions import BusinessRuleViolation, DuplicateRequest, PermissionDenied
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import Conversation, ConversationStatus, HandoffStatus, HandoffReason, HandoffTicket, Message, SupportAgent, User
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.repositories.handoffs import HandoffRepository
from app.services.conversations import ConversationService
from app.services.handoffs import HandoffService


class ConversationCoreTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(self.engine, expire_on_commit=False)
        with self.factory() as db:
            db.add_all([User(name="one"), User(name="two"), SupportAgent(name="Agent One")])
            db.commit()

        def override():
            with self.factory() as db:
                yield db

        app.dependency_overrides[get_db] = override
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.clear()
        self.engine.dispose()

    def services(self, db):
        conversations = ConversationRepository(db)
        return ConversationService(conversations, MessageRepository(db)), HandoffService(HandoffRepository(db), conversations)

    def test_conversation_lifecycle_and_ownership(self):
        with self.factory() as db:
            service, _ = self.services(db)
            one = service.create_conversation(1)
            self.assertEqual(one.status, ConversationStatus.AGENT_ACTIVE)
            self.assertEqual(service.get_active_conversation(1).id, one.id)
            with self.assertRaises(DuplicateRequest):
                service.create_conversation(1)
            two = service.create_conversation(2)
            self.assertNotEqual(one.id, two.id)
            with self.assertRaises(PermissionDenied):
                service.get_conversation(one.id, 2)
            service.close_conversation(one.id, 1)
            self.assertIsNotNone(one.closed_at)
            with self.assertRaises(BusinessRuleViolation):
                service.add_user_message(one.id, 1, "late")
            self.assertNotEqual(service.create_conversation(1).id, one.id)

    def test_messages_follow_state_table_and_sequence(self):
        with self.factory() as db:
            service, handoff = self.services(db)
            conversation = service.create_conversation(1)
            first = service.add_user_message(conversation.id, 1, " hello ")
            second = service.add_agent_message(conversation.id, "reply")
            self.assertEqual((first.sequence_no, second.sequence_no, first.content), (1, 2, "hello"))
            with self.assertRaises(BusinessRuleViolation):
                service.add_human_message(conversation.id, "early")
            with self.assertRaises(BusinessRuleViolation):
                service.add_user_message(conversation.id, 1, "   ")
            ticket = handoff.request_handoff(conversation.id, HandoffReason.USER_REQUEST, "wants help")
            with self.assertRaises(BusinessRuleViolation):
                service.add_agent_message(conversation.id, "late")
            self.assertEqual(service.add_user_message(conversation.id, 1, "waiting").sequence_no, 3)
            handoff.accept_handoff(ticket.id, 1)
            self.assertEqual(service.add_human_message(conversation.id, "human").sequence_no, 4)
            handoff.close_handoff(ticket.id, "人工处理完成")
            with self.assertRaises(BusinessRuleViolation):
                service.add_system_message(conversation.id, "closed")
            self.assertEqual([m.sequence_no for m in service.list_messages(conversation.id, 1)], [1, 2, 3, 4])

    def test_handoff_state_machine_and_atomic_failure(self):
        with self.factory() as db:
            service, handoff = self.services(db)
            conversation = service.create_conversation(1)
            with self.assertRaises(BusinessRuleViolation):
                handoff.request_handoff(conversation.id, HandoffReason.USER_REQUEST, " ")
            ticket = handoff.request_handoff(conversation.id, HandoffReason.USER_REQUEST, "summary")
            self.assertEqual((conversation.status, ticket.status), (ConversationStatus.HANDOFF_PENDING, HandoffStatus.PENDING))
            with self.assertRaises(DuplicateRequest):
                handoff.request_handoff(conversation.id, HandoffReason.USER_REQUEST, "again")
            with self.assertRaises(BusinessRuleViolation):
                handoff.close_handoff(ticket.id, "人工处理完成")
            handoff.accept_handoff(ticket.id, 1)
            self.assertEqual((conversation.status, ticket.status), (ConversationStatus.HUMAN_ACTIVE, HandoffStatus.PROCESSING))
            self.assertIsNotNone(ticket.accepted_at)
            with self.assertRaises(BusinessRuleViolation):
                handoff.close_handoff(ticket.id, "  ")
            with self.assertRaises(BusinessRuleViolation):
                handoff.accept_handoff(ticket.id, 1)
            handoff.close_handoff(ticket.id, "人工处理完成")
            self.assertEqual((conversation.status, ticket.status), (ConversationStatus.CLOSED, HandoffStatus.CLOSED))
            self.assertIsNotNone(ticket.closed_at)
            self.assertIsNotNone(conversation.closed_at)

        with self.factory() as db:
            service, handoff = self.services(db)
            conversation = service.create_conversation(1)
            with patch.object(db, "commit", side_effect=RuntimeError("storage failure")):
                with self.assertRaises(RuntimeError):
                    handoff.request_handoff(conversation.id, HandoffReason.USER_REQUEST, "summary")
            db.refresh(conversation)
            self.assertEqual(conversation.status, ConversationStatus.AGENT_ACTIVE)
            self.assertIsNone(handoff.repository.get_for_conversation(conversation.id))

    def test_database_constraints(self):
        with self.factory() as db:
            service, _ = self.services(db)
            conversation = service.create_conversation(1)
            db.add(Conversation(user_id=1, status=ConversationStatus.HUMAN_ACTIVE))
            with self.assertRaises(IntegrityError):
                db.commit()
            db.rollback()
            db.add(Message(conversation_id=conversation.id, sender_type="USER", content=" ", sequence_no=1))
            with self.assertRaises(IntegrityError):
                db.commit()
            db.rollback()

    def test_concurrent_messages_have_distinct_sequences(self):
        with TemporaryDirectory() as directory:
            engine = create_engine(f"sqlite+pysqlite:///{Path(directory) / 'concurrent.db'}",
                                   connect_args={"timeout": 10})
            Base.metadata.create_all(engine)
            factory = sessionmaker(engine, expire_on_commit=False)
            with factory() as db:
                db.add(User(name="concurrent"))
                db.commit()
                service = ConversationService(ConversationRepository(db), MessageRepository(db))
                conversation_id = service.create_conversation(1).id
            barrier = Barrier(2)

            def write(content):
                with factory() as db:
                    service = ConversationService(ConversationRepository(db), MessageRepository(db))
                    barrier.wait()
                    return service.add_user_message(conversation_id, 1, content).sequence_no

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(write, ["first", "second"]))
            self.assertEqual(sorted(results), [1, 2])
            engine.dispose()

    def test_api_routes_and_sender_spoofing(self):
        one = {"X-User-Id": "1"}
        two = {"X-User-Id": "2"}
        created = self.client.post("/conversations", headers=one, json={})
        self.assertEqual(created.status_code, 201)
        cid = created.json()["id"]
        self.assertEqual(created.json()["status"], "AGENT_ACTIVE")
        self.assertEqual(self.client.post("/conversations", headers=one, json={}).status_code, 409)
        self.assertEqual(len(self.client.get("/conversations", headers=one).json()), 1)
        self.assertEqual(self.client.get(f"/conversations/{cid}", headers=one).status_code, 200)
        self.assertEqual(self.client.get(f"/conversations/{cid}", headers=two).status_code, 403)
        self.assertEqual(self.client.get(f"/conversations/{cid}/messages", headers=one).json(), [])
        self.assertEqual(self.client.post(f"/conversations/{cid}/messages", headers=one,
                                          json={"content": "hi", "sender_type": "AGENT"}).status_code, 422)
        with patch("app.api.conversations.DeepSeekLLMClient", return_value=FakeLLMClient([LLMResponse(final_answer="hello")])):
            message = self.client.post(f"/conversations/{cid}/messages", headers=one, json={"content": "hi"})
        self.assertEqual((message.status_code, message.json()["user_message"]["sender_type"],
                          message.json()["user_message"]["sequence_no"]), (201, "USER", 1))
        self.assertEqual(message.json()["output_messages"][0]["sender_type"], "AGENT")
        self.assertEqual(len(self.client.get(f"/conversations/{cid}/messages", headers=one).json()), 2)
        self.assertEqual(self.client.post(f"/conversations/{cid}/close", headers=one).json()["status"], "CLOSED")
        self.assertEqual(self.client.post(f"/conversations/{cid}/messages", headers=one, json={"content": "late"}).status_code, 422)
