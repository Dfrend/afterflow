from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.models.knowledge_chunk_index import KnowledgeChunkIndex
from app.schemas.knowledge import KnowledgeScope, KnowledgeType
from app.schemas.knowledge_index import KnowledgeIndexEntry, KnowledgeIndexHit


class KnowledgeIndexPersistenceError(RuntimeError):
    """Database read or atomic replacement of the derived Knowledge index failed."""


class KnowledgeIndexRepository:
    """Read and atomically replace rebuildable Knowledge index records."""

    def __init__(self, session_factory: sessionmaker[Any]) -> None:
        self.session_factory = session_factory

    def replace_all(self, entries: Sequence[KnowledgeIndexEntry]) -> None:
        try:
            with self.session_factory() as session:
                with session.begin():
                    session.execute(delete(KnowledgeChunkIndex))
                    session.add_all(self._to_model(entry) for entry in entries)
        except SQLAlchemyError as exc:
            raise KnowledgeIndexPersistenceError(
                "could not atomically replace knowledge_chunk_indexes"
            ) from exc

    def list_all(self) -> list[KnowledgeIndexEntry]:
        try:
            with self.session_factory() as session:
                rows = session.scalars(
                    select(KnowledgeChunkIndex).order_by(
                        KnowledgeChunkIndex.document_id,
                        KnowledgeChunkIndex.chunk_id,
                    )
                ).all()
                return [self._to_entry(row) for row in rows]
        except SQLAlchemyError as exc:
            raise KnowledgeIndexPersistenceError(
                "could not read knowledge_chunk_indexes"
            ) from exc

    def get(self, document_id: str, chunk_id: str) -> KnowledgeIndexEntry | None:
        try:
            with self.session_factory() as session:
                row = session.get(KnowledgeChunkIndex, (document_id, chunk_id))
                return self._to_entry(row) if row is not None else None
        except SQLAlchemyError as exc:
            raise KnowledgeIndexPersistenceError(
                f"could not read knowledge index identity {document_id}:{chunk_id}"
            ) from exc

    def search_lexical(
        self,
        terms: Sequence[str],
        *,
        scope_filters: Sequence[tuple[KnowledgeScope, str]] = (),
        knowledge_type: KnowledgeType | None = None,
        topic: str | None = None,
        limit: int = 100,
    ) -> list[KnowledgeIndexHit]:
        if not terms or limit <= 0:
            return []
        try:
            with self.session_factory() as session:
                statement = self._with_filters(
                    select(KnowledgeChunkIndex), scope_filters, knowledge_type, topic
                )
                if session.bind is not None and session.bind.dialect.name == "postgresql":
                    tsquery = " | ".join(dict.fromkeys(terms))
                    vector = func.to_tsvector("simple", KnowledgeChunkIndex.lexical_text)
                    query = func.to_tsquery("simple", tsquery)
                    rank = func.ts_rank_cd(vector, query)
                    rows = session.execute(
                        statement.add_columns(rank.label("retrieval_score"))
                        .where(vector.op("@@")(query))
                        .order_by(
                            rank.desc(),
                            KnowledgeChunkIndex.document_id,
                            KnowledgeChunkIndex.chunk_id,
                        )
                        .limit(limit)
                    ).all()
                    return [
                        KnowledgeIndexHit(entry=self._to_entry(row[0]), score=float(row[1]))
                        for row in rows
                    ]

                rows = session.scalars(
                    statement.order_by(
                        KnowledgeChunkIndex.document_id, KnowledgeChunkIndex.chunk_id
                    )
                ).all()
                term_set = set(terms)
                hits = []
                for row in rows:
                    overlap = term_set.intersection(row.lexical_text.split())
                    if overlap:
                        hits.append(KnowledgeIndexHit(
                            entry=self._to_entry(row), score=len(overlap) / len(term_set)
                        ))
                return sorted(
                    hits, key=lambda hit: (-hit.score, hit.entry.document_id, hit.entry.chunk_id)
                )[:limit]
        except SQLAlchemyError as exc:
            raise KnowledgeIndexPersistenceError(
                "could not run lexical Knowledge index search"
            ) from exc

    def search_vector(
        self,
        embedding: Sequence[float],
        *,
        scope_filters: Sequence[tuple[KnowledgeScope, str]] = (),
        knowledge_type: KnowledgeType | None = None,
        topic: str | None = None,
        limit: int = 100,
    ) -> list[KnowledgeIndexHit]:
        if limit <= 0:
            return []
        try:
            with self.session_factory() as session:
                statement = self._with_filters(
                    select(KnowledgeChunkIndex), scope_filters, knowledge_type, topic
                )
                if session.bind is not None and session.bind.dialect.name == "postgresql":
                    distance = KnowledgeChunkIndex.embedding.cosine_distance(list(embedding))
                    rows = session.execute(
                        statement.add_columns(distance.label("cosine_distance"))
                        .order_by(
                            distance,
                            KnowledgeChunkIndex.document_id,
                            KnowledgeChunkIndex.chunk_id,
                        )
                        .limit(limit)
                    ).all()
                    return [
                        KnowledgeIndexHit(
                            entry=self._to_entry(row[0]), score=1.0 - float(row[1])
                        )
                        for row in rows
                    ]

                rows = session.scalars(
                    statement.order_by(
                        KnowledgeChunkIndex.document_id, KnowledgeChunkIndex.chunk_id
                    )
                ).all()
                hits = [
                    KnowledgeIndexHit(
                        entry=self._to_entry(row),
                        score=self._cosine_similarity(embedding, row.embedding),
                    )
                    for row in rows
                ]
                return sorted(
                    hits, key=lambda hit: (-hit.score, hit.entry.document_id, hit.entry.chunk_id)
                )[:limit]
        except SQLAlchemyError as exc:
            raise KnowledgeIndexPersistenceError(
                "could not run vector Knowledge index search"
            ) from exc

    @staticmethod
    def _with_filters(statement, scope_filters, knowledge_type, topic):
        if scope_filters:
            statement = statement.where(or_(*(
                and_(
                    KnowledgeChunkIndex.scope == scope,
                    KnowledgeChunkIndex.scope_key == scope_key,
                )
                for scope, scope_key in scope_filters
            )))
        if knowledge_type is not None:
            statement = statement.where(KnowledgeChunkIndex.knowledge_type == knowledge_type)
        if topic is not None:
            statement = statement.where(KnowledgeChunkIndex.topic == topic)
        return statement

    @staticmethod
    def _cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
        left_norm = sum(value * value for value in left) ** 0.5
        right_norm = sum(value * value for value in right) ** 0.5
        if left_norm == 0 or right_norm == 0:
            return 0.0
        return sum(a * b for a, b in zip(left, right, strict=True)) / (left_norm * right_norm)

    @staticmethod
    def _to_model(entry: KnowledgeIndexEntry) -> KnowledgeChunkIndex:
        return KnowledgeChunkIndex(
            document_id=entry.document_id,
            chunk_id=entry.chunk_id,
            title=entry.title,
            heading=entry.heading,
            content=entry.content,
            knowledge_type=entry.knowledge_type,
            topic=entry.topic,
            scope=entry.scope,
            scope_key=entry.scope_key,
            source_path=entry.source_path,
            lexical_text=entry.lexical_text,
            embedding=list(entry.embedding),
        )

    @staticmethod
    def _to_entry(row: KnowledgeChunkIndex) -> KnowledgeIndexEntry:
        return KnowledgeIndexEntry(
            document_id=row.document_id,
            chunk_id=row.chunk_id,
            title=row.title,
            heading=row.heading,
            content=row.content,
            knowledge_type=row.knowledge_type,
            topic=row.topic,
            scope=row.scope,
            scope_key=row.scope_key,
            source_path=row.source_path,
            lexical_text=row.lexical_text,
            embedding=tuple(row.embedding),
        )
