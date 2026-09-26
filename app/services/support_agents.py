from app.core.exceptions import ResourceNotFound
from app.models import SupportAgent
from app.repositories.support_agents import SupportAgentRepository


class SupportAgentService:
    """Read the minimal development-time support identity records."""

    def __init__(self, repository: SupportAgentRepository) -> None:
        self.repository = repository

    def get_support_agent(self, support_agent_id: int) -> SupportAgent:
        support_agent = self.repository.get(support_agent_id)
        if support_agent is None:
            raise ResourceNotFound("客服身份不存在", code="SUPPORT_AGENT_NOT_FOUND")
        return support_agent
