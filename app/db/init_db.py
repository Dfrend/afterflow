from app.db.base import Base
from app.db.migrations import upgrade_legacy_schema
from app.db.session import engine
from app.models import (  # noqa: F401
    AfterSalesCase,
    AgentRun,
    AgentStep,
    ProviderAttempt,
    ToolObservation,
    GuardEvent,
    ConfirmationExecution,
    Conversation,
    ConfirmationRequest,
    Message,
    HandoffTicket,
    Order,
    OrderItem,
    Product,
    SupportAgent,
    User,
)


def init_db() -> None:
    """Create all registered core business tables if they do not exist."""
    with engine.begin() as connection:
        Base.metadata.create_all(bind=connection)
        upgrade_legacy_schema(connection)


if __name__ == "__main__":
    init_db()
    print("Core business tables created or already exist.")
