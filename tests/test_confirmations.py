import unittest

from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent.tools import Tool, ToolContext, ToolRegistry, ToolResult, ToolSideEffect
from app.core.exceptions import BusinessRuleViolation, DuplicateRequest, PermissionDenied
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import ConfirmationRequest, ConfirmationStatus, HandoffReason, SupportAgent, User
from app.repositories.confirmations import ConfirmationRepository
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.repositories.handoffs import HandoffRepository
from app.services.confirmations import ConfirmationService
from app.services.conversations import ConversationService
from app.services.handoffs import HandoffService


class SyntheticArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reference: str

    @field_validator("reference")
    @classmethod
    def normalize_reference(cls, value: str) -> str:
        return value.strip().upper()


class SyntheticWriteTool(Tool):
    name = "synthetic_write"
    description = "Test-only write; never executes a business action"
    input_model = SyntheticArguments
    side_effect = ToolSideEffect.WRITE
    requires_confirmation = True

    def execute(self, context: ToolContext, arguments: SyntheticArguments) -> ToolResult:
        raise AssertionError("T8 must not execute a write Tool")


class ConfirmationCoreTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(self.engine, expire_on_commit=False)
        with self.factory() as db:
            db.add_all([User(name="owner"), User(name="stranger"), SupportAgent(name="Agent One")])
            db.commit()
        self.tools = ToolRegistry()
        self.tools.register(SyntheticWriteTool())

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
        return (
            ConversationService(conversations, MessageRepository(db)),
            ConfirmationService(ConfirmationRepository(db), conversations, self.tools),
        )

    def create_pending(self, db):
        conversations, confirmations = self.services(db)
        conversation = conversations.create_conversation(1)
        request = confirmations.create_request(
            conversation.id, 1, "synthetic_write", {"reference": "  a-7 "}, "  Apply action  ",
        )
        return conversation, request

    def test_create_freezes_normalized_arguments_and_enforces_one_pending(self):
        with self.factory() as db:
            conversation, request = self.create_pending(db)
            _, confirmations = self.services(db)
            self.assertEqual(request.status, ConfirmationStatus.PENDING)
            self.assertEqual(request.arguments, {"reference": "A-7"})
            self.assertEqual(request.summary, "Apply action")
            self.assertIsNone(request.resolved_at)
            self.assertEqual(confirmations.get_pending(conversation.id, 1).id, request.id)
            with self.assertRaises(DuplicateRequest):
                confirmations.create_request(conversation.id, 1, "synthetic_write", {"reference": "B"}, "Again")
            self.assertEqual(db.scalar(select(ConfirmationRequest).where(
                ConfirmationRequest.conversation_id == conversation.id)).id, request.id)

    def test_database_partial_unique_and_status_constraints(self):
        with self.factory() as db:
            conversation, _ = self.create_pending(db)
            db.add(ConfirmationRequest(
                conversation_id=conversation.id, tool_name="synthetic_write",
                arguments={"reference": "B"}, summary="duplicate", status=ConfirmationStatus.PENDING,
            ))
            with self.assertRaises(IntegrityError):
                db.commit()
            db.rollback()
            db.add(ConfirmationRequest(
                conversation_id=conversation.id, tool_name="synthetic_write",
                arguments={"reference": "C"}, summary="invalid resolution",
                status=ConfirmationStatus.EXECUTED,
            ))
            with self.assertRaises(IntegrityError):
                db.commit()
            db.rollback()

    def test_invalid_arguments_and_tool_metadata_are_rejected(self):
        with self.factory() as db:
            conversations, confirmations = self.services(db)
            conversation = conversations.create_conversation(1)
            for arguments in ({"reference": 3}, {"reference": "X", "user_id": 2}, {}):
                with self.subTest(arguments=arguments), self.assertRaises(BusinessRuleViolation) as caught:
                    confirmations.create_request(conversation.id, 1, "synthetic_write", arguments, "Summary")
                self.assertEqual(caught.exception.code, "CONFIRMATION_ARGUMENTS_INVALID")
            with self.assertRaises(BusinessRuleViolation):
                confirmations.create_request(conversation.id, 1, "missing", {}, "Summary")
            self.assertIsNone(confirmations.get_pending(conversation.id, 1))

    def test_create_rejects_closed_conversation(self):
        with self.factory() as db:
            conversations, confirmations = self.services(db)
            conversation = conversations.create_conversation(1)
            with self.assertRaises(PermissionDenied):
                confirmations.create_request(conversation.id, 2, "synthetic_write",
                                             {"reference": "A"}, "Not yours")
            conversations.close_conversation(conversation.id, 1)
            with self.assertRaises(BusinessRuleViolation) as caught:
                confirmations.create_request(conversation.id, 1, "synthetic_write",
                                             {"reference": "A"}, "Too late")
            self.assertEqual(caught.exception.code, "CONFIRMATION_CONVERSATION_INACTIVE")

    def test_ownership_cancel_and_resolved_state(self):
        with self.factory() as db:
            conversation, request = self.create_pending(db)
            _, confirmations = self.services(db)
            with self.assertRaises(PermissionDenied):
                confirmations.get_request(request.id, 2)
            with self.assertRaises(PermissionDenied):
                confirmations.get_pending(conversation.id, 2)
            with self.assertRaises(PermissionDenied):
                confirmations.cancel(request.id, 2)
            cancelled = confirmations.cancel(request.id, 1)
            self.assertEqual(cancelled.status, ConfirmationStatus.CANCELLED)
            self.assertIsNotNone(cancelled.resolved_at)
            self.assertIsNone(confirmations.get_pending(conversation.id, 1))
            for operation in (lambda: confirmations.cancel(request.id, 1),
                              lambda: confirmations.confirm(request.id, 1),
                              lambda: confirmations.mark_executed(request.id)):
                with self.assertRaises(BusinessRuleViolation) as caught:
                    operation()
                self.assertEqual(caught.exception.code, "CONFIRMATION_STATE_INVALID")
            replacement = confirmations.create_request(
                conversation.id, 1, "synthetic_write", {"reference": "B"}, "Replacement",
            )
            self.assertNotEqual(request.id, replacement.id)

    def test_internal_resolution_and_inactive_conversation_guard(self):
        with self.factory() as db:
            conversation, request = self.create_pending(db)
            conversations, confirmations = self.services(db)
            with self.assertRaises(BusinessRuleViolation) as caught:
                confirmations.confirm(request.id, 1)
            self.assertEqual(caught.exception.code, "CONFIRMATION_EXECUTION_UNAVAILABLE")
            self.assertEqual(request.status, ConfirmationStatus.PENDING)
            conversations.close_conversation(conversation.id, 1)
            with self.assertRaises(BusinessRuleViolation) as caught:
                confirmations.confirm(request.id, 1)
            self.assertEqual(caught.exception.code, "CONFIRMATION_CONVERSATION_INACTIVE")
            with self.assertRaises(BusinessRuleViolation):
                confirmations.mark_executed(request.id)
            failed = confirmations.mark_failed(request.id)
            self.assertEqual(failed.status, ConfirmationStatus.FAILED)
            self.assertIsNotNone(failed.resolved_at)
            with self.assertRaises(BusinessRuleViolation):
                confirmations.mark_failed(request.id)

        with self.factory() as db:
            conversations, confirmations = self.services(db)
            active = conversations.create_conversation(1)
            request = confirmations.create_request(active.id, 1, "synthetic_write", {"reference": "C"}, "Action")
            executed = confirmations.mark_executed(request.id)
            self.assertEqual(executed.status, ConfirmationStatus.EXECUTED)
            self.assertIsNotNone(executed.resolved_at)
            with self.assertRaises(BusinessRuleViolation):
                confirmations.mark_executed(request.id)

    def test_handoff_states_never_allow_confirmation_execution(self):
        with self.factory() as db:
            conversation, request = self.create_pending(db)
            conversations = ConversationRepository(db)
            handoffs = HandoffService(HandoffRepository(db), conversations)
            confirmations = ConfirmationService(ConfirmationRepository(db), conversations, self.tools)
            ticket = handoffs.request_handoff(conversation.id, HandoffReason.USER_REQUEST, "Need a human")
            for advance in (None, lambda: handoffs.accept_handoff(ticket.id, 1),
                            lambda: handoffs.close_handoff(ticket.id, "人工处理完成")):
                if advance:
                    advance()
                with self.assertRaises(BusinessRuleViolation) as caught:
                    confirmations.confirm(request.id, 1)
                self.assertEqual(caught.exception.code, "CONFIRMATION_CONVERSATION_INACTIVE")
                with self.assertRaises(BusinessRuleViolation):
                    confirmations.mark_executed(request.id)
            self.assertEqual(confirmations.cancel(request.id, 1).status, ConfirmationStatus.CANCELLED)

    def test_api_get_cancel_confirm_and_rejects_business_parameters(self):
        with self.factory() as db:
            _, request = self.create_pending(db)
            request_id = request.id
        owner = {"X-User-Id": "1"}
        stranger = {"X-User-Id": "2"}
        url = f"/confirmations/{request_id}"
        self.assertEqual(self.client.get(url, headers=stranger).status_code, 403)
        read = self.client.get(url, headers=owner)
        self.assertEqual(read.status_code, 200)
        self.assertEqual(read.json()["arguments"], {"reference": "A-7"})
        for endpoint in ("confirm", "cancel"):
            for payload in ({"tool_name": "synthetic_write", "arguments": {}},
                            {"order_item_id": 9, "after_sales_type": "WARRANTY_SERVICE"}):
                with self.subTest(endpoint=endpoint, payload=payload):
                    response = self.client.post(f"{url}/{endpoint}", headers=owner, json=payload)
                    self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.post(f"{url}/confirm", headers=stranger, json={}).status_code, 403)
        unavailable = self.client.post(f"{url}/confirm", headers=owner, json={})
        self.assertEqual(unavailable.status_code, 422)
        self.assertEqual(unavailable.json()["error"]["code"], "CONFIRMATION_EXECUTION_UNAVAILABLE")
        cancelled = self.client.post(f"{url}/cancel", headers=owner, json={})
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(cancelled.json()["status"], "CANCELLED")
        self.assertIsNotNone(cancelled.json()["resolved_at"])
        self.assertEqual(self.client.post(f"{url}/confirm", headers=owner, json={}).json()["error"]["code"],
                         "CONFIRMATION_STATE_INVALID")


    def test_api_pending_confirmation_query_returns_wrapped_request_and_is_read_only(self):
        with self.factory() as db:
            conversation, request = self.create_pending(db)
            conversation_id = conversation.id
            request_id = request.id

        response = self.client.get(
            f"/conversations/{conversation_id}/pending-confirmation",
            headers={"X-User-Id": "1"},
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["confirmation"]["id"], request_id)
        self.assertEqual(response.json()["confirmation"]["status"], "PENDING")
        with self.factory() as db:
            self.assertEqual(db.get(ConfirmationRequest, request_id).status, ConfirmationStatus.PENDING)

    def test_api_pending_confirmation_query_returns_null_for_absent_or_resolved_requests(self):
        with self.factory() as db:
            conversations, confirmations = self.services(db)
            conversation = conversations.create_conversation(1)
            conversation_id = conversation.id
            self.assertIsNone(confirmations.get_pending(conversation_id, 1))

            resolved = {}
            for status in (ConfirmationStatus.CANCELLED, ConfirmationStatus.EXECUTED,
                           ConfirmationStatus.FAILED):
                request = confirmations.create_request(
                    conversation_id, 1, "synthetic_write", {"reference": status.value}, "Summary",
                )
                if status == ConfirmationStatus.CANCELLED:
                    confirmations.cancel(request.id, 1)
                elif status == ConfirmationStatus.EXECUTED:
                    confirmations.mark_executed(request.id)
                else:
                    confirmations.mark_failed(request.id)
                resolved[request.id] = status
                response = self.client.get(
                    f"/conversations/{conversation_id}/pending-confirmation",
                    headers={"X-User-Id": "1"},
                )
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json(), {"confirmation": None})
                self.assertEqual(db.get(ConfirmationRequest, request.id).status, status)

        empty = self.client.get(
            f"/conversations/{conversation_id}/pending-confirmation",
            headers={"X-User-Id": "1"},
        )
        self.assertEqual(empty.status_code, 200, empty.text)
        self.assertEqual(empty.json(), {"confirmation": None})
        self.assertEqual(len(resolved), 3)

    def test_api_pending_confirmation_query_enforces_conversation_owner_and_existence(self):
        with self.factory() as db:
            conversation, _ = self.create_pending(db)
            conversation_id = conversation.id

        stranger = self.client.get(
            f"/conversations/{conversation_id}/pending-confirmation",
            headers={"X-User-Id": "2"},
        )
        self.assertEqual(stranger.status_code, 403, stranger.text)
        self.assertEqual(stranger.json()["error"]["code"], "CONFIRMATION_ACCESS_DENIED")

        missing = self.client.get(
            "/conversations/999999/pending-confirmation",
            headers={"X-User-Id": "1"},
        )
        self.assertEqual(missing.status_code, 404, missing.text)
        self.assertEqual(missing.json()["error"]["code"], "CONVERSATION_NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
