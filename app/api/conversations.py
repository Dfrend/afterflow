from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.db.session import get_db
from app.models import User
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.schemas.conversations import ConversationCreate, ConversationRead, MessageCreate, MessageRead
from app.services.conversations import ConversationService


router = APIRouter(prefix="/conversations", tags=["conversations"])


def _service(db: Session) -> ConversationService:
    return ConversationService(ConversationRepository(db), MessageRepository(db))


@router.post("", response_model=ConversationRead, status_code=status.HTTP_201_CREATED)
def create_conversation(db: Annotated[Session, Depends(get_db)],
                        user: Annotated[User, Depends(get_current_user)],
                        request: ConversationCreate | None = None) -> ConversationRead:
    return ConversationRead.model_validate(_service(db).create_conversation(user.id))


@router.get("", response_model=list[ConversationRead])
def list_conversations(db: Annotated[Session, Depends(get_db)],
                       user: Annotated[User, Depends(get_current_user)]) -> list[ConversationRead]:
    return [ConversationRead.model_validate(c) for c in _service(db).list_user_conversations(user.id)]


@router.get("/{conversation_id}", response_model=ConversationRead)
def get_conversation(conversation_id: int, db: Annotated[Session, Depends(get_db)],
                     user: Annotated[User, Depends(get_current_user)]) -> ConversationRead:
    return ConversationRead.model_validate(_service(db).get_conversation(conversation_id, user.id))


@router.get("/{conversation_id}/messages", response_model=list[MessageRead])
def list_messages(conversation_id: int, db: Annotated[Session, Depends(get_db)],
                  user: Annotated[User, Depends(get_current_user)]) -> list[MessageRead]:
    return [MessageRead.model_validate(m) for m in _service(db).list_messages(conversation_id, user.id)]


@router.post("/{conversation_id}/messages", response_model=MessageRead, status_code=status.HTTP_201_CREATED)
def create_message(conversation_id: int, request: MessageCreate,
                   db: Annotated[Session, Depends(get_db)],
                   user: Annotated[User, Depends(get_current_user)]) -> MessageRead:
    return MessageRead.model_validate(_service(db).add_user_message(conversation_id, user.id, request.content))


@router.post("/{conversation_id}/close", response_model=ConversationRead)
def close_conversation(conversation_id: int, db: Annotated[Session, Depends(get_db)],
                       user: Annotated[User, Depends(get_current_user)]) -> ConversationRead:
    return ConversationRead.model_validate(_service(db).close_conversation(conversation_id, user.id))
