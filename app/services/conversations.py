from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError

from app.core.exceptions import BusinessRuleViolation, DuplicateRequest, PermissionDenied, ResourceNotFound
from app.models import Conversation, ConversationStatus, Message, MessageSenderType
from app.repositories.conversations import ConversationRepository, MessageRepository


ALLOWED_SENDERS = {
    ConversationStatus.AGENT_ACTIVE: {MessageSenderType.USER, MessageSenderType.AGENT, MessageSenderType.SYSTEM},
    ConversationStatus.HANDOFF_PENDING: {MessageSenderType.USER, MessageSenderType.SYSTEM},
    ConversationStatus.HUMAN_ACTIVE: {MessageSenderType.USER, MessageSenderType.HUMAN, MessageSenderType.SYSTEM},
    ConversationStatus.CLOSED: set(),
}


class ConversationService:
    def __init__(self, repository: ConversationRepository, messages: MessageRepository) -> None:
        self.repository = repository
        self.messages = messages
        self.db = repository.db

    def create_conversation(self, user_id: int) -> Conversation:
        try:
            if self.repository.get_active_for_user(user_id):
                raise DuplicateRequest("当前已有活跃会话", code="ACTIVE_CONVERSATION_EXISTS")
            conversation = Conversation(user_id=user_id, status=ConversationStatus.AGENT_ACTIVE)
            self.repository.add(conversation)
            self.db.commit()
            self.db.refresh(conversation)
            return conversation
        except IntegrityError as exc:
            self.db.rollback()
            if "uq_conversations_user_active" in str(exc.orig) or "conversations.user_id" in str(exc.orig):
                raise DuplicateRequest("当前已有活跃会话", code="ACTIVE_CONVERSATION_EXISTS") from exc
            raise
        except Exception:
            self.db.rollback()
            raise

    def get_conversation(self, conversation_id: int, user_id: int) -> Conversation:
        conversation = self.repository.get(conversation_id)
        if conversation is None:
            raise ResourceNotFound("会话不存在", code="CONVERSATION_NOT_FOUND")
        if conversation.user_id != user_id:
            raise PermissionDenied("无权访问该会话", code="CONVERSATION_ACCESS_DENIED")
        return conversation

    def get_conversation_for_runtime(self, conversation_id: int) -> Conversation:
        """Trusted internal read; refresh state before an Agent turn begins."""
        conversation = self.repository.get_fresh(conversation_id)
        if conversation is None:
            raise ResourceNotFound("会话不存在", code="CONVERSATION_NOT_FOUND")
        return conversation

    def release_runtime_read_transaction(self) -> None:
        """End a dedicated Runtime read phase before external LLM work."""
        if self.db.new or self.db.dirty or self.db.deleted:
            raise RuntimeError("Runtime read phase has uncommitted writes")
        self.db.rollback()

    def get_active_conversation(self, user_id: int) -> Conversation | None:
        return self.repository.get_active_for_user(user_id)

    def list_user_conversations(self, user_id: int) -> list[Conversation]:
        return self.repository.list_for_user(user_id)

    def list_messages(self, conversation_id: int, user_id: int) -> list[Message]:
        self.get_conversation(conversation_id, user_id)
        return self.messages.list_for_conversation(conversation_id)

    def get_message_for_conversation(
        self, message_id: int, conversation_id: int, user_id: int
    ) -> Message:
        self.get_conversation(conversation_id, user_id)
        message = self.messages.get_by_id(message_id)
        if message is None or message.conversation_id != conversation_id:
            raise ResourceNotFound("会话消息不存在", code="MESSAGE_NOT_FOUND")
        return message

    def add_user_message(self, conversation_id: int, user_id: int, content: str) -> Message:
        return self._add_message(conversation_id, MessageSenderType.USER, content, user_id)

    def add_agent_message(self, conversation_id: int, content: str) -> Message:
        return self._add_message(conversation_id, MessageSenderType.AGENT, content)

    def add_system_message(
        self, conversation_id: int, content: str, *, commit: bool = True
    ) -> Message:
        """Append a system message, optionally joining an outer workflow transaction."""
        return self._add_message(
            conversation_id, MessageSenderType.SYSTEM, content, commit=commit
        )

    def add_human_message(self, conversation_id: int, content: str) -> Message:
        return self._add_message(conversation_id, MessageSenderType.HUMAN, content)

    def _add_message(self, conversation_id: int, sender: MessageSenderType,
                     content: str, user_id: int | None = None, *,
                     commit: bool = True) -> Message:
        content = content.strip()
        if not content:
            raise BusinessRuleViolation("消息内容不能为空", code="MESSAGE_CONTENT_EMPTY")
        try:
            conversation = self.repository.lock(conversation_id)
            if conversation is None:
                raise ResourceNotFound("会话不存在", code="CONVERSATION_NOT_FOUND")
            if user_id is not None and conversation.user_id != user_id:
                raise PermissionDenied("无权访问该会话", code="CONVERSATION_ACCESS_DENIED")
            if conversation.status == ConversationStatus.CLOSED:
                raise BusinessRuleViolation("会话已关闭", code="CONVERSATION_CLOSED")
            if sender not in ALLOWED_SENDERS[conversation.status]:
                raise BusinessRuleViolation("当前会话状态不允许该发送者", code="MESSAGE_SENDER_NOT_ALLOWED")
            message = Message(conversation_id=conversation_id, sender_type=sender,
                              content=content, sequence_no=self.messages.next_sequence(conversation_id))
            self.messages.add(message)
            conversation.updated_at = datetime.now(timezone.utc)
            if commit:
                self.db.commit()
            else:
                self.db.flush()
            self.db.refresh(message)
            return message
        except Exception:
            self.db.rollback()
            raise

    def close_conversation(self, conversation_id: int, user_id: int) -> Conversation:
        try:
            conversation = self.repository.lock(conversation_id)
            if conversation is None:
                raise ResourceNotFound("会话不存在", code="CONVERSATION_NOT_FOUND")
            if conversation.user_id != user_id:
                raise PermissionDenied("无权访问该会话", code="CONVERSATION_ACCESS_DENIED")
            if conversation.status == ConversationStatus.CLOSED:
                raise BusinessRuleViolation("会话已关闭", code="CONVERSATION_CLOSED")
            if conversation.status != ConversationStatus.AGENT_ACTIVE:
                raise BusinessRuleViolation("当前会话须通过转人工流程关闭", code="CONVERSATION_STATE_INVALID")
            now = datetime.now(timezone.utc)
            conversation.status = ConversationStatus.CLOSED
            conversation.closed_at = now
            conversation.updated_at = now
            self.db.commit()
            return conversation
        except Exception:
            self.db.rollback()
            raise
