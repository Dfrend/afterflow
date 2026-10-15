from __future__ import annotations

from dataclasses import dataclass

from app.schemas.knowledge import KnowledgeScope, KnowledgeType


class KnowledgeDocumentLoadError(Exception):
    """A Markdown document or chunk cannot be loaded into the Knowledge pipeline."""


@dataclass(frozen=True)
class KnowledgeDocument:
    document_id: str
    title: str
    knowledge_type: KnowledgeType
    topic: str | None
    scope: KnowledgeScope
    scope_key: str
    source_path: str
    content: str
    version: str | None = None

    @property
    def id(self) -> str:
        """Compatibility alias for pre-T43 API and fixture callers."""
        return self.document_id


@dataclass(frozen=True)
class KnowledgeChunk:
    document_id: str
    chunk_id: str
    heading: str
    content: str
    knowledge_type: KnowledgeType
    topic: str | None
    scope: KnowledgeScope
    scope_key: str
    source_path: str

    @property
    def evidence_id(self) -> str:
        return f"{self.document_id}:{self.chunk_id}"
