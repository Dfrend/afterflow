import logging

from app.constants import KNOWLEDGE_EMBEDDING_DIMENSIONS
from app.db.base import Base
from app.db.migrations import (
    ensure_knowledge_index_dimension,
    ensure_knowledge_index_support,
    ensure_pgvector_extension,
    upgrade_legacy_schema,
)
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
    KnowledgeChunkIndex,
    Order,
    OrderItem,
    Product,
    SupportAgent,
    User,
)


logger = logging.getLogger(__name__)


def init_db() -> None:
    """Create the registered schema, pgvector support, and legacy upgrades."""
    with engine.begin() as connection:
        ensure_pgvector_extension(connection)
        if ensure_knowledge_index_dimension(
            connection, KNOWLEDGE_EMBEDDING_DIMENSIONS
        ):
            logger.warning(
                "Dropped stale Knowledge index with a different embedding dimension; "
                "rebuild from Markdown to restore it"
            )
        Base.metadata.create_all(bind=connection)
        upgrade_legacy_schema(connection)
        ensure_knowledge_index_support(connection)


if __name__ == "__main__":
    init_db()
    print("Database schema and Knowledge index support are ready.")
