from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Sequence

from app.constants import KNOWLEDGE_EMBEDDING_DIMENSIONS
from app.repositories.knowledge_index import (
    KnowledgeIndexPersistenceError,
    KnowledgeIndexRepository,
)
from app.schemas.knowledge import KnowledgeScope, KnowledgeType
from app.schemas.knowledge_index import KnowledgeIndexEntry
from app.services.knowledge import KnowledgeService
from app.services.knowledge_embeddings import EmbeddingProvider, EmbeddingProviderError
from app.services.knowledge_models import KnowledgeChunk


_TOKEN = re.compile(r"[\u3400-\u9fff]+|[A-Za-z0-9]+")
_CJK = re.compile(r"[\u3400-\u9fff]")


class KnowledgeIndexBuildError(RuntimeError):
    """Parsing, embedding, validation, or persistence failed during a rebuild."""


@dataclass(frozen=True)
class KnowledgeIndexRebuildResult:
    document_count: int
    chunk_count: int
    embedding_dimensions: int


class KnowledgeIndexPipeline:
    """Rebuild an exact Markdown-derived lexical and vector index."""

    def __init__(
        self,
        knowledge_service: KnowledgeService,
        repository: KnowledgeIndexRepository,
        embedding_provider: EmbeddingProvider,
        *,
        batch_size: int = 32,
    ) -> None:
        if batch_size <= 0:
            raise ValueError("embedding batch_size must be positive")
        self.knowledge_service = knowledge_service
        self.repository = repository
        self.embedding_provider = embedding_provider
        self.batch_size = batch_size

    def rebuild_all(self) -> KnowledgeIndexRebuildResult:
        # Reload at rebuild time so file additions, edits, and deletions are reflected.
        documents = self.knowledge_service.load_documents()
        chunks = self.knowledge_service.build_chunks(documents)
        titles = {document.document_id: document.title for document in documents}
        self._validate_chunks(chunks)
        if chunks and self.embedding_provider.dimensions != KNOWLEDGE_EMBEDDING_DIMENSIONS:
            raise KnowledgeIndexBuildError(
                "embedding provider dimension mismatch: expected "
                f"{KNOWLEDGE_EMBEDDING_DIMENSIONS}, got {self.embedding_provider.dimensions}"
            )

        vectors = self._embed_chunks(chunks)
        entries = [
            KnowledgeIndexEntry(
                document_id=chunk.document_id,
                chunk_id=chunk.chunk_id,
                title=titles[chunk.document_id],
                heading=chunk.heading,
                content=chunk.content,
                knowledge_type=chunk.knowledge_type,
                topic=chunk.topic,
                scope=chunk.scope,
                scope_key=chunk.scope_key,
                source_path=chunk.source_path,
                lexical_text=lexicalize_text(f"{chunk.heading}\n{chunk.content}"),
                embedding=tuple(vector),
            )
            for chunk, vector in zip(chunks, vectors, strict=True)
        ]
        try:
            self.repository.replace_all(entries)
        except KnowledgeIndexPersistenceError as exc:
            raise KnowledgeIndexBuildError(
                "database write failed; the previous Knowledge index was retained"
            ) from exc
        return KnowledgeIndexRebuildResult(
            document_count=len(documents),
            chunk_count=len(entries),
            embedding_dimensions=KNOWLEDGE_EMBEDDING_DIMENSIONS,
        )

    def list_indexed_chunks(self) -> list[KnowledgeIndexEntry]:
        return self.repository.list_all()

    def get_indexed_chunk(
        self, document_id: str, chunk_id: str
    ) -> KnowledgeIndexEntry | None:
        return self.repository.get(document_id, chunk_id)

    def _embed_chunks(self, chunks: Sequence[KnowledgeChunk]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for batch_start in range(0, len(chunks), self.batch_size):
            batch = chunks[batch_start:batch_start + self.batch_size]
            texts = [f"{chunk.heading}\n{chunk.content}" for chunk in batch]
            try:
                batch_vectors = self.embedding_provider.embed_batch(texts)
            except EmbeddingProviderError as exc:
                item_index = exc.item_index
                if item_index is not None and 0 <= item_index < len(batch):
                    chunk = batch[item_index]
                    context = self._chunk_identity(chunk)
                else:
                    context = ", ".join(self._chunk_identity(chunk) for chunk in batch)
                raise KnowledgeIndexBuildError(
                    f"embedding failed for {context}: {exc}"
                ) from exc
            except Exception as exc:
                context = ", ".join(self._chunk_identity(chunk) for chunk in batch)
                raise KnowledgeIndexBuildError(
                    f"embedding batch failed for {context}: {exc}"
                ) from exc

            if len(batch_vectors) != len(batch):
                context = ", ".join(self._chunk_identity(chunk) for chunk in batch)
                raise KnowledgeIndexBuildError(
                    f"embedding provider returned {len(batch_vectors)} vectors for "
                    f"{len(batch)} chunks ({context})"
                )
            for chunk, vector in zip(batch, batch_vectors, strict=True):
                vectors.append(self._validate_vector(chunk, vector))
        return vectors

    @staticmethod
    def _validate_chunks(chunks: Sequence[KnowledgeChunk]) -> None:
        seen: set[tuple[str, str]] = set()
        for chunk in chunks:
            identity = (chunk.document_id, chunk.chunk_id)
            if not isinstance(chunk.document_id, str) or not chunk.document_id.strip():
                raise KnowledgeIndexBuildError(
                    f"{chunk.source_path} [document_id={chunk.document_id!r}, "
                    f"chunk_id={chunk.chunk_id!r}]: document_id must not be empty"
                )
            if not isinstance(chunk.chunk_id, str) or not chunk.chunk_id.strip():
                raise KnowledgeIndexBuildError(
                    f"{chunk.source_path} [document_id={chunk.document_id!r}, "
                    "chunk_id='']: chunk_id must not be empty"
                )
            if identity in seen:
                raise KnowledgeIndexBuildError(
                    f"{chunk.source_path} [document_id={chunk.document_id!r}, "
                    f"chunk_id={chunk.chunk_id!r}]: duplicate chunk identity"
                )
            seen.add(identity)
            if not isinstance(chunk.knowledge_type, KnowledgeType):
                raise KnowledgeIndexBuildError(
                    f"{chunk.source_path} [document_id={chunk.document_id!r}, "
                    f"chunk_id={chunk.chunk_id!r}]: invalid knowledge_type"
                )
            if not isinstance(chunk.scope, KnowledgeScope):
                raise KnowledgeIndexBuildError(
                    f"{chunk.source_path} [document_id={chunk.document_id!r}, "
                    f"chunk_id={chunk.chunk_id!r}]: invalid scope"
                )
            if not isinstance(chunk.scope_key, str) or not chunk.scope_key.strip():
                raise KnowledgeIndexBuildError(
                    f"{chunk.source_path} [document_id={chunk.document_id!r}, "
                    f"chunk_id={chunk.chunk_id!r}]: scope_key must not be empty"
                )
            if not isinstance(chunk.heading, str) or not chunk.heading.strip():
                raise KnowledgeIndexBuildError(
                    f"{chunk.source_path} [document_id={chunk.document_id!r}, "
                    f"chunk_id={chunk.chunk_id!r}]: heading must not be empty"
                )
            if not isinstance(chunk.source_path, str) or not chunk.source_path.strip():
                raise KnowledgeIndexBuildError(
                    f"{chunk.source_path!r} [document_id={chunk.document_id!r}, "
                    f"chunk_id={chunk.chunk_id!r}]: source_path must not be empty"
                )
            if not isinstance(chunk.content, str) or not chunk.content.strip():
                raise KnowledgeIndexBuildError(
                    f"{chunk.source_path} [document_id={chunk.document_id!r}, "
                    f"chunk_id={chunk.chunk_id!r}]: content must not be empty"
                )

    @staticmethod
    def _validate_vector(chunk: KnowledgeChunk, vector: object) -> list[float]:
        context = KnowledgeIndexPipeline._chunk_identity(chunk)
        if not isinstance(vector, (list, tuple)) or len(vector) != KNOWLEDGE_EMBEDDING_DIMENSIONS:
            raise KnowledgeIndexBuildError(
                f"embedding for {context} must contain "
                f"{KNOWLEDGE_EMBEDDING_DIMENSIONS} values"
            )
        values: list[float] = []
        for item in vector:
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                raise KnowledgeIndexBuildError(
                    f"embedding for {context} contains a non-numeric value"
                )
            value = float(item)
            if not math.isfinite(value):
                raise KnowledgeIndexBuildError(
                    f"embedding for {context} contains a non-finite value"
                )
            values.append(value)
        return values

    @staticmethod
    def _chunk_identity(chunk: KnowledgeChunk) -> str:
        return (
            f"{chunk.source_path} [document_id={chunk.document_id!r}, "
            f"chunk_id={chunk.chunk_id!r}, evidence_id={chunk.evidence_id!r}]"
        )


def lexicalize_text(text: str) -> str:
    """Create simple-config FTS terms, including CJK bigrams for Chinese queries."""
    terms: list[str] = []
    for token in _TOKEN.findall(text):
        normalized = token.casefold()
        terms.append(normalized)
        if _CJK.fullmatch(normalized[0]):
            terms.extend(normalized[index:index + 1] for index in range(len(normalized)))
            terms.extend(
                normalized[index:index + 2]
                for index in range(max(0, len(normalized) - 1))
            )
    return " ".join(terms)
