from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Iterable, Mapping

import yaml
from markdown_it import MarkdownIt

from app.core.exceptions import ResourceNotFound
from app.schemas.knowledge import KnowledgeScope, KnowledgeType
from app.services.knowledge_chunker import KnowledgeChunker
from app.services.knowledge_models import (
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeDocumentLoadError,
)


DEFAULT_KNOWLEDGE_ROOT = Path(__file__).resolve().parents[2] / "knowledge"
ALLOWED_METADATA_FIELDS = frozenset(
    {"id", "title", "knowledge_type", "topic", "scope", "scope_key", "version"}
)
REQUIRED_METADATA_FIELDS = frozenset(
    {"id", "title", "knowledge_type", "scope", "scope_key"}
)
RELATED_SCOPE_PRIORITY = {
    KnowledgeScope.PLATFORM: 0,
    KnowledgeScope.CATEGORY: 1,
    KnowledgeScope.BRAND: 2,
    KnowledgeScope.STORE: 3,
    KnowledgeScope.PRODUCT: 4,
}


class KnowledgeService:
    """Parse Markdown documents and build stable heading-aware chunks."""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else DEFAULT_KNOWLEDGE_ROOT
        self._markdown_parser = MarkdownIt("commonmark")
        self._chunker = KnowledgeChunker(self._markdown_parser)
        self._documents = self.load_documents()
        self._documents_by_id = {
            document.document_id: document for document in self._documents
        }
        self._chunks = tuple(self.build_chunks(self._documents))
        self._chunks_by_document: dict[str, tuple[KnowledgeChunk, ...]] = {}
        for chunk in self._chunks:
            self._chunks_by_document.setdefault(chunk.document_id, ())
            self._chunks_by_document[chunk.document_id] += (chunk,)

    def get_document(self, document_id: str) -> KnowledgeDocument:
        document = self._documents_by_id.get(document_id)
        if document is None:
            raise ResourceNotFound(
                "\u77e5\u8bc6\u6587\u6863\u4e0d\u5b58\u5728",
                code="KNOWLEDGE_DOCUMENT_NOT_FOUND",
                details={"document_id": document_id},
            )
        return document

    def load_documents(self) -> tuple[KnowledgeDocument, ...]:
        if not self.root.is_dir():
            raise KnowledgeDocumentLoadError(
                f". [document_id='<unknown>']: Knowledge directory does not exist: {self.root}"
            )

        documents: list[KnowledgeDocument] = []
        seen_ids: dict[str, str] = {}
        for path in sorted(self.root.rglob("*.md")):
            document = self.parse_document(path)
            previous_path = seen_ids.get(document.document_id)
            if previous_path is not None:
                raise KnowledgeDocumentLoadError(
                    f"{document.source_path} [document_id={document.document_id!r}]: "
                    f"duplicate document_id; also found in {previous_path}"
                )
            seen_ids[document.document_id] = document.source_path
            documents.append(document)
        return tuple(documents)

    def parse_document(self, path: Path | str) -> KnowledgeDocument:
        source = Path(path)
        if not source.is_absolute():
            source = self.root / source
        source_path = self._relative_source_path(source)
        try:
            markdown = source.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise self._error(source_path, None, f"cannot read Markdown document: {exc}") from exc

        lines = markdown.splitlines()
        if not lines or lines[0].strip() != "---":
            raise self._error(
                source_path, None,
                "YAML front matter must start with '---' on the first line",
            )

        closing_line = next(
            (index for index in range(1, len(lines)) if lines[index].strip() == "---"),
            None,
        )
        if closing_line is None:
            raise self._error(source_path, None, "YAML front matter has no closing '---' delimiter")

        try:
            metadata = yaml.safe_load("\n".join(lines[1:closing_line]))
        except yaml.YAMLError as exc:
            raise self._error(source_path, None, f"invalid YAML front matter: {exc}") from exc

        if not isinstance(metadata, dict):
            raise self._error(source_path, None, "YAML front matter must be a mapping")
        id_hint = metadata.get("id")
        if not isinstance(id_hint, str) or not id_hint.strip():
            id_hint = None
        else:
            id_hint = id_hint.strip()

        missing = REQUIRED_METADATA_FIELDS.difference(metadata)
        if missing:
            raise self._error(
                source_path, id_hint,
                f"missing required metadata: {', '.join(sorted(missing))}",
            )
        extra = set(metadata).difference(ALLOWED_METADATA_FIELDS)
        if extra:
            raise self._error(
                source_path, id_hint,
                f"unsupported metadata fields: {', '.join(sorted(extra))}",
            )

        document_id = self._required_text(metadata, "id", source_path, id_hint)
        title = self._required_text(metadata, "title", source_path, document_id)
        knowledge_type = self._enum_value(
            KnowledgeType, metadata["knowledge_type"], "knowledge_type",
            source_path, document_id,
        )
        topic = self._optional_text(metadata, "topic", source_path, document_id)
        scope = self._enum_value(
            KnowledgeScope, metadata["scope"], "scope", source_path, document_id
        )
        scope_key = self._required_text(metadata, "scope_key", source_path, document_id)
        version = self._optional_text(metadata, "version", source_path, document_id)

        body = "\n".join(lines[closing_line + 1:]).lstrip("\n")
        if not body.strip():
            raise self._error(source_path, document_id, "Markdown content is empty")
        try:
            self._markdown_parser.render(body)
        except (TypeError, ValueError) as exc:
            raise self._error(
                source_path, document_id, f"invalid Markdown content: {exc}"
            ) from exc

        return KnowledgeDocument(
            document_id=document_id,
            title=title,
            knowledge_type=knowledge_type,
            topic=topic,
            scope=scope,
            scope_key=scope_key,
            version=version,
            source_path=source_path,
            content=body,
        )

    def chunk_document(self, document: KnowledgeDocument) -> list[KnowledgeChunk]:
        return self._chunker.chunk_document(document)

    def build_chunks(
        self, documents: Iterable[KnowledgeDocument] | None = None
    ) -> list[KnowledgeChunk]:
        source_documents = self._documents if documents is None else documents
        return self._chunker.build_chunks(source_documents)

    def list_chunks(self, *, document_id: str | None = None) -> list[KnowledgeChunk]:
        if document_id is None:
            return list(self._chunks)
        self.get_document(document_id)
        return list(self._chunks_by_document.get(document_id, ()))

    def get_chunks_for_document(self, document_id: str) -> list[KnowledgeChunk]:
        return self.list_chunks(document_id=document_id)

    def list_documents(
        self,
        *,
        knowledge_type: KnowledgeType | None = None,
        topic: str | None = None,
        scope: KnowledgeScope | None = None,
        scope_key: str | None = None,
    ) -> list[KnowledgeDocument]:
        documents = self._documents
        if knowledge_type is not None:
            documents = tuple(
                document for document in documents
                if document.knowledge_type == knowledge_type
            )
        if topic is not None:
            documents = tuple(document for document in documents if document.topic == topic)
        if scope is not None:
            documents = tuple(document for document in documents if document.scope == scope)
        if scope_key is not None:
            documents = tuple(document for document in documents if document.scope_key == scope_key)
        return list(documents)

    def get_related_knowledge(
        self,
        *,
        scope_keys: Mapping[KnowledgeScope, str],
        knowledge_type: KnowledgeType | None = None,
        topic: str | None = None,
    ) -> list[KnowledgeDocument]:
        """Return exact matches for trusted stable scope keys and metadata."""
        matching = []
        for document in self._documents:
            if knowledge_type is not None and document.knowledge_type != knowledge_type:
                continue
            if topic is not None and document.topic != topic:
                continue
            if scope_keys.get(document.scope) == document.scope_key:
                matching.append(document)
        return sorted(
            matching,
            key=lambda document: (RELATED_SCOPE_PRIORITY[document.scope], document.document_id),
        )

    def _required_text(
        self,
        metadata: dict[str, Any],
        key: str,
        source_path: str,
        document_id: str | None,
    ) -> str:
        value = metadata.get(key)
        if not isinstance(value, str) or not value.strip():
            raise self._error(source_path, document_id, f"metadata {key!r} must be a non-empty string")
        return value.strip()

    def _optional_text(
        self,
        metadata: dict[str, Any],
        key: str,
        source_path: str,
        document_id: str,
    ) -> str | None:
        value = metadata.get(key)
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise self._error(
                source_path, document_id,
                f"metadata {key!r} must be a non-empty string when provided",
            )
        return value.strip()

    def _enum_value(
        self,
        enum_type: type,
        value: Any,
        field: str,
        source_path: str,
        document_id: str,
    ):
        if not isinstance(value, str):
            raise self._error(source_path, document_id, f"metadata {field!r} must be a string")
        try:
            return enum_type(value)
        except ValueError as exc:
            allowed = ", ".join(member.value for member in enum_type)
            raise self._error(
                source_path, document_id,
                f"invalid {field} {value!r}; expected one of: {allowed}",
            ) from exc

    def _relative_source_path(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.root.resolve()).as_posix()
        except ValueError:
            return path.as_posix()

    @staticmethod
    def _error(
        source_path: str, document_id: str | None, reason: str
    ) -> KnowledgeDocumentLoadError:
        identity = repr(document_id) if document_id is not None else "'<unknown>'"
        return KnowledgeDocumentLoadError(
            f"{source_path} [document_id={identity}]: {reason}"
        )


def stable_scope_key(label: str) -> str:
    """Map a category or brand display value to the current stable-key convention."""
    return re.sub(r"[^a-z0-9]+", "_", label.casefold()).strip("_")
