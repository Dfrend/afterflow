from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SupportAgent


class SupportAgentRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def list_all_for_dev(self) -> list[SupportAgent]:
        return list(self.db.scalars(select(SupportAgent).order_by(SupportAgent.id)).all())

    def get(self, support_agent_id: int) -> SupportAgent | None:
        return self.db.get(SupportAgent, support_agent_id)

    def get_by_name(self, name: str) -> SupportAgent | None:
        return self.db.scalar(select(SupportAgent).where(SupportAgent.name == name))

    def add(self, support_agent: SupportAgent) -> None:
        self.db.add(support_agent)
