from __future__ import annotations

from sqlalchemy import CheckConstraint, Enum as SAEnum, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.constants import KNOWLEDGE_EMBEDDING_DIMENSIONS
from app.db.base import Base
from app.db.vector_type import VectorType
from app.schemas.knowledge import KnowledgeScope, KnowledgeType


class KnowledgeChunkIndex(Base):
    """Rebuildable PostgreSQL index row for one stable Markdown chunk identity."""

    __tablename__ = "knowledge_chunk_indexes"
    __table_args__ = (
        CheckConstraint("length(trim(document_id)) > 0", name="ck_kci_document_id_non_blank"),
        CheckConstraint("length(trim(chunk_id)) > 0", name="ck_kci_chunk_id_non_blank"),
        CheckConstraint("length(trim(content)) > 0", name="ck_kci_content_non_blank"),
        CheckConstraint("length(trim(scope_key)) > 0", name="ck_kci_scope_key_non_blank"),
        Index("ix_kci_knowledge_scope", "knowledge_type", "scope", "scope_key"),
        Index(
            "ix_kci_lexical_gin",
            text("to_tsvector('simple', lexical_text)"),
            postgresql_using="gin",
        ).ddl_if(dialect="postgresql"),
        Index(
            "ix_kci_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ).ddl_if(dialect="postgresql"),
    )

    document_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    chunk_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    heading: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    knowledge_type: Mapped[KnowledgeType] = mapped_column(
        SAEnum(
            KnowledgeType,
            name="knowledge_chunk_type",
            native_enum=False,
            create_constraint=True,
            values_callable=lambda enum_type: [item.value for item in enum_type],
        ),
        nullable=False,
    )
    topic: Mapped[str | None] = mapped_column(String(100), nullable=True)
    scope: Mapped[KnowledgeScope] = mapped_column(
        SAEnum(
            KnowledgeScope,
            name="knowledge_chunk_scope",
            native_enum=False,
            create_constraint=True,
            values_callable=lambda enum_type: [item.value for item in enum_type],
        ),
        nullable=False,
    )
    scope_key: Mapped[str] = mapped_column(String(128), nullable=False)
    source_path: Mapped[str] = mapped_column(Text, nullable=False)
    lexical_text: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list[float]] = mapped_column(
        VectorType(KNOWLEDGE_EMBEDDING_DIMENSIONS), nullable=False
    )
