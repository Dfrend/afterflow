from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.db.session import get_db
from app.models import User
from app.repositories.confirmations import ConfirmationRepository
from app.repositories.conversations import ConversationRepository
from app.schemas.confirmations import ConfirmationAction, ConfirmationRead
from app.schemas.conversations import ConfirmationExecutionRead, MessageRead
from app.services.confirmation_executions import ConfirmationExecutionService
from app.services.confirmations import ConfirmationService


router = APIRouter(prefix="/confirmations", tags=["confirmations"])


def _service(db: Session) -> ConfirmationService:
    return ConfirmationService(ConfirmationRepository(db), ConversationRepository(db))


@router.get("/{request_id}", response_model=ConfirmationRead)
def get_confirmation(request_id: int, db: Annotated[Session, Depends(get_db)],
                     user: Annotated[User, Depends(get_current_user)]) -> ConfirmationRead:
    return ConfirmationRead.model_validate(_service(db).get_request(request_id, user.id))


@router.post("/{request_id}/confirm", response_model=ConfirmationExecutionRead)
def confirm_confirmation(request_id: int, user: Annotated[User, Depends(get_current_user)],
                         db: Annotated[Session, Depends(get_db)],
                         request: ConfirmationAction | None = None) -> ConfirmationExecutionRead:
    user_id = user.id
    bind = db.get_bind()
    engine = bind if isinstance(bind, Engine) else bind.engine
    db.rollback()  # End the authentication read transaction before taking execution locks.
    result = ConfirmationExecutionService(engine).confirm(request_id, user_id)
    return ConfirmationExecutionRead(
        confirmation=ConfirmationRead.model_validate(result.confirmation),
        output_messages=[MessageRead.model_validate(result.output_message)],
        tool_result=result.tool_result,
    )


@router.post("/{request_id}/cancel", response_model=ConfirmationRead)
def cancel_confirmation(request_id: int, user: Annotated[User, Depends(get_current_user)],
                        db: Annotated[Session, Depends(get_db)],
                        request: ConfirmationAction | None = None) -> ConfirmationRead:
    return ConfirmationRead.model_validate(_service(db).cancel(request_id, user.id))
