from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import Conversation, ConversationStatus, Message


class ConversationRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, conversation_id: int) -> Conversation | None:
        return self.db.get(Conversation, conversation_id)

    def get_fresh(self, conversation_id: int) -> Conversation | None:
        return self.db.scalar(
            select(Conversation).where(Conversation.id == conversation_id)
            .execution_options(populate_existing=True)
        )

    def lock(self, conversation_id: int) -> Conversation | None:
        if self.db.bind.dialect.name == "sqlite":
            # SQLite ignores FOR UPDATE. Acquire its write lock before reading
            # status and the next sequence number in this transaction.
            self.db.execute(update(Conversation).where(Conversation.id == conversation_id)
                            .values(updated_at=Conversation.updated_at))
        return self.db.scalar(select(Conversation).where(Conversation.id == conversation_id)
                              .with_for_update().execution_options(populate_existing=True))

    def get_active_for_user(self, user_id: int) -> Conversation | None:
        return self.db.scalar(select(Conversation).where(
            Conversation.user_id == user_id, Conversation.status != ConversationStatus.CLOSED))

    def list_for_user(self, user_id: int) -> list[Conversation]:
        return list(self.db.scalars(select(Conversation).where(Conversation.user_id == user_id)
                                    .order_by(Conversation.created_at.desc(), Conversation.id.desc())))

    def add(self, conversation: Conversation) -> None:
        self.db.add(conversation)


class MessageRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def next_sequence(self, conversation_id: int) -> int:
        return (self.db.scalar(select(func.max(Message.sequence_no)).where(
            Message.conversation_id == conversation_id)) or 0) + 1

    def get_by_id(self, message_id: int) -> Message | None:
        return self.db.get(Message, message_id)

    def list_for_conversation(self, conversation_id: int) -> list[Message]:
        return list(self.db.scalars(select(Message).where(Message.conversation_id == conversation_id)
                                    .order_by(Message.sequence_no)))

    def add(self, message: Message) -> None:
        self.db.add(message)
