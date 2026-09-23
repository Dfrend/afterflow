from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from markdown_it import MarkdownIt

from app.core.exceptions import ResourceNotFound
from app.schemas.knowledge import KnowledgeScope, KnowledgeType


DEFAULT_KNOWLEDGE_ROOT = Path(__file__).resolve().parents[2] / "knowledge"
ALLOWED_METADATA_FIELDS = frozenset(
    {"id", "title", "type", "scope", "category", "brand", "product_id"}
)
REQUIRED_METADATA_FIELDS = frozenset({"id", "title", "type", "scope"})
RELATED_SCOPE_PRIORITY = {
    KnowledgeScope.GENERAL: 0,
    KnowledgeScope.CATEGORY: 1,
    KnowledgeScope.BRAND: 2,
    KnowledgeScope.PRODUCT: 3,
}


@dataclass(frozen=True)
class KnowledgeDocument:
    id: str
    title: str
    type: KnowledgeType
    scope: KnowledgeScope
    category: str | None
    brand: str | None
    product_id: int | None
    content: str
    source_path: str


class KnowledgeDocumentLoadError(Exception):
    """The knowledge directory contains a document that cannot be loaded."""


class KnowledgeService:
    """Load, validate and query Markdown knowledge documents."""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else DEFAULT_KNOWLEDGE_ROOT
        self._markdown_parser = MarkdownIt("commonmark")
        self._documents = self._load_documents()
        self._documents_by_id = {document.id: document for document in self._documents}

    def get_document(self, document_id: str) -> KnowledgeDocument:
        document = self._documents_by_id.get(document_id)
        if document is None:
            raise ResourceNotFound(
                "知识文档不存在",
                code="KNOWLEDGE_DOCUMENT_NOT_FOUND",
                details={"document_id": document_id},
            )
        return document

    def list_documents(
        self,
        *,
        type: KnowledgeType | None = None,
        scope: KnowledgeScope | None = None,
        category: str | None = None,
        brand: str | None = None,
        product_id: int | None = None,
    ) -> list[KnowledgeDocument]:
        documents = self._documents
        if type is not None:
            documents = tuple(document for document in documents if document.type == type)
        if scope is not None:
            documents = tuple(document for document in documents if document.scope == scope)
        if category is not None:
            documents = tuple(
                document for document in documents if document.category == category
            )
        if brand is not None:
            documents = tuple(document for document in documents if document.brand == brand)
        if product_id is not None:
            documents = tuple(
                document for document in documents if document.product_id == product_id
            )
        return list(documents)

    def get_related_knowledge(
        self,
        *,
        category: str | None = None,
        brand: str | None = None,
        product_id: int | None = None,
        type: KnowledgeType | None = None,
    ) -> list[KnowledgeDocument]:
        """Return general docs plus matching category, brand and product docs."""
        matching = []
        for document in self._documents:
            if type is not None and document.type != type:
                continue
            if document.scope == KnowledgeScope.GENERAL:
                matching.append(document)
            elif (
                document.scope == KnowledgeScope.CATEGORY
                and category is not None
                and document.category == category
            ):
                matching.append(document)
            elif (
                document.scope == KnowledgeScope.BRAND
                and brand is not None
                and document.brand == brand
            ):
                matching.append(document)
            elif (
                document.scope == KnowledgeScope.PRODUCT
                and product_id is not None
                and document.product_id == product_id
            ):
                matching.append(document)

        return sorted(
            matching,
            key=lambda document: (RELATED_SCOPE_PRIORITY[document.scope], document.id),
        )

    def _load_documents(self) -> tuple[KnowledgeDocument, ...]:
        if not self.root.is_dir():
            raise KnowledgeDocumentLoadError(
                f"Knowledge directory does not exist: {self.root}"
            )

        documents: list[KnowledgeDocument] = []
        seen_ids: dict[str, str] = {}
        for path in sorted(self.root.rglob("*.md")):
            document = self._parse_document(path)
            previous_path = seen_ids.get(document.id)
            if previous_path is not None:
                raise KnowledgeDocumentLoadError(
                    f"Duplicate knowledge id {document.id!r}: "
                    f"{previous_path} and {document.source_path}"
                )
            seen_ids[document.id] = document.source_path
            documents.append(document)
        return tuple(documents)

    def _parse_document(self, path: Path) -> KnowledgeDocument:
        try:
            markdown = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise KnowledgeDocumentLoadError(
                f"Cannot read knowledge document {path}: {exc}"
            ) from exc

        lines = markdown.splitlines()
        if not lines or lines[0].strip() != "---":
            raise KnowledgeDocumentLoadError(
                f"{path}: YAML front matter must start with '---' on the first line"
            )

        closing_line = next(
            (index for index in range(1, len(lines)) if lines[index].strip() == "---"),
            None,
        )
        if closing_line is None:
            raise KnowledgeDocumentLoadError(
                f"{path}: YAML front matter has no closing '---' delimiter"
            )

        try:
            metadata = yaml.safe_load("\n".join(lines[1:closing_line]))
        except yaml.YAMLError as exc:
            raise KnowledgeDocumentLoadError(
                f"{path}: invalid YAML front matter: {exc}"
            ) from exc

        if not isinstance(metadata, dict):
            raise KnowledgeDocumentLoadError(
                f"{path}: YAML front matter must be a mapping"
            )
        missing = REQUIRED_METADATA_FIELDS.difference(metadata)
        if missing:
            raise KnowledgeDocumentLoadError(
                f"{path}: missing required metadata: {', '.join(sorted(missing))}"
            )
        extra = set(metadata).difference(ALLOWED_METADATA_FIELDS)
        if extra:
            raise KnowledgeDocumentLoadError(
                f"{path}: unsupported metadata fields: {', '.join(sorted(extra))}"
            )

        document_id = self._required_text(metadata, "id", path)
        title = self._required_text(metadata, "title", path)
        knowledge_type = self._enum_value(KnowledgeType, metadata["type"], "type", path)
        scope = self._enum_value(KnowledgeScope, metadata["scope"], "scope", path)
        category = self._optional_text(metadata, "category", path)
        brand = self._optional_text(metadata, "brand", path)
        product_id = self._optional_product_id(metadata, path)

        if scope == KnowledgeScope.GENERAL and any(
            value is not None for value in (category, brand, product_id)
        ):
            raise KnowledgeDocumentLoadError(
                f"{path}: GENERAL scope must not set category, brand or product_id"
            )
        if scope == KnowledgeScope.CATEGORY and category is None:
            raise KnowledgeDocumentLoadError(
                f"{path}: CATEGORY scope requires category"
            )
        if scope == KnowledgeScope.BRAND and brand is None:
            raise KnowledgeDocumentLoadError(f"{path}: BRAND scope requires brand")
        if scope == KnowledgeScope.PRODUCT and product_id is None:
            raise KnowledgeDocumentLoadError(
                f"{path}: PRODUCT scope requires a positive integer product_id"
            )

        body = "\n".join(lines[closing_line + 1 :]).lstrip("\n")
        if not body.strip():
            raise KnowledgeDocumentLoadError(f"{path}: Markdown content is empty")
        try:
            self._markdown_parser.render(body)
        except (TypeError, ValueError) as exc:
            raise KnowledgeDocumentLoadError(
                f"{path}: invalid Markdown content: {exc}"
            ) from exc

        return KnowledgeDocument(
            id=document_id,
            title=title,
            type=knowledge_type,
            scope=scope,
            category=category,
            brand=brand,
            product_id=product_id,
            content=body,
            source_path=path.relative_to(self.root).as_posix(),
        )

    @staticmethod
    def _required_text(metadata: dict[str, Any], key: str, path: Path) -> str:
        value = metadata.get(key)
        if not isinstance(value, str) or not value.strip():
            raise KnowledgeDocumentLoadError(
                f"{path}: metadata {key!r} must be a non-empty string"
            )
        return value.strip()

    @staticmethod
    def _optional_text(metadata: dict[str, Any], key: str, path: Path) -> str | None:
        value = metadata.get(key)
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise KnowledgeDocumentLoadError(
                f"{path}: metadata {key!r} must be a non-empty string when provided"
            )
        return value.strip()

    @staticmethod
    def _optional_product_id(metadata: dict[str, Any], path: Path) -> int | None:
        value = metadata.get("product_id")
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise KnowledgeDocumentLoadError(
                f"{path}: metadata 'product_id' must be a positive integer"
            )
        return value

    @staticmethod
    def _enum_value(enum_type, value: Any, field: str, path: Path):
        if not isinstance(value, str):
            raise KnowledgeDocumentLoadError(
                f"{path}: metadata {field!r} must be a string"
            )
        try:
            return enum_type(value)
        except ValueError as exc:
            allowed = ", ".join(member.value for member in enum_type)
            raise KnowledgeDocumentLoadError(
                f"{path}: invalid {field} {value!r}; expected one of: {allowed}"
            ) from exc
