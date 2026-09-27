from app.models import SupportAgent, User
from app.repositories.support_agents import SupportAgentRepository
from app.repositories.users import UserRepository


class DevIdentityService:
    """Read the minimal development identities used by local demos."""

    def __init__(
        self,
        users: UserRepository,
        support_agents: SupportAgentRepository,
    ) -> None:
        self.users = users
        self.support_agents = support_agents

    def list_identities(self) -> tuple[list[User], list[SupportAgent]]:
        return (
            self.users.list_all_for_dev(),
            self.support_agents.list_all_for_dev(),
        )
