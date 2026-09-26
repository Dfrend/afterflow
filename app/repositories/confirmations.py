from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ConfirmationRequest, ConfirmationStatus


class ConfirmationRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, request_id: int) -> ConfirmationRequest | None:
        return self.db.get(ConfirmationRequest, request_id)

    def get_pending(self, conversation_id: int) -> ConfirmationRequest | None:
        return self.db.scalar(select(ConfirmationRequest).where(
            ConfirmationRequest.conversation_id == conversation_id,
            ConfirmationRequest.status == ConfirmationStatus.PENDING,
        ))

    def add(self, request: ConfirmationRequest) -> None:
        self.db.add(request)
