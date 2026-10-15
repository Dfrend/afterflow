from app.core.config import get_settings
from app.db.init_db import init_db
from app.db.session import SessionLocal
from app.repositories.knowledge_index import KnowledgeIndexRepository
from app.services.knowledge import KnowledgeService
from app.services.knowledge_embeddings import create_embedding_provider
from app.services.knowledge_index import KnowledgeIndexPipeline


def main() -> None:
    init_db()
    pipeline = KnowledgeIndexPipeline(
        KnowledgeService(),
        KnowledgeIndexRepository(SessionLocal),
        create_embedding_provider(get_settings()),
    )
    result = pipeline.rebuild_all()
    print(
        f"Knowledge index rebuilt: {result.document_count} documents, "
        f"{result.chunk_count} chunks, {result.embedding_dimensions} dimensions"
    )


if __name__ == "__main__":
    main()
