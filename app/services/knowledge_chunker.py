from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterable

from markdown_it import MarkdownIt

from app.schemas.knowledge import KnowledgeScope, KnowledgeType
from app.services.knowledge_models import (
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeDocumentLoadError,
)


_EXPLICIT_CHUNK_ID = re.compile(r"\s+\{#([^{}\s]+)\}\s*$")
_VALID_EXPLICIT_ID = re.compile(r"[a-z0-9]+(?:[_-][a-z0-9]+)*\Z")


@dataclass(frozen=True)
class _Heading:
    level: int
    text: str
    start_line: int
    end_line: int
    chunk_id: str | None = None


@dataclass(frozen=True)
class _ChunkSpec:
    heading: str
    content: str
    explicit_id: str | None = None
    fixed_id: str | None = None


class KnowledgeChunker:
    """Create stable, heading-aware chunks without depending on section order."""

    def __init__(self, markdown_parser: MarkdownIt | None = None) -> None:
        self.markdown_parser = markdown_parser or MarkdownIt("commonmark")

    def chunk_document(self, document: KnowledgeDocument) -> list[KnowledgeChunk]:
        self._validate_document(document)
        if not document.content.strip():
            raise self._error(document, "Markdown content is empty")

        lines = document.content.splitlines()
        headings = self._read_headings(document)
        title_heading = next((item for item in headings if item.level == 1), None)
        section_headings = [item for item in headings if item.level == 2]
        specs: list[_ChunkSpec] = []

        if section_headings:
            first_section = section_headings[0]
            intro_lines = lines[:first_section.start_line]
            if title_heading is not None and title_heading.end_line <= first_section.start_line:
                intro_lines = self._without_line_range(
                    intro_lines, title_heading.start_line, title_heading.end_line
                )
            intro = "\n".join(intro_lines).strip()
            if intro:
                specs.append(_ChunkSpec(
                    heading=(title_heading.text if title_heading else document.title),
                    content=intro,
                    fixed_id="intro",
                ))

            for index, heading in enumerate(section_headings):
                next_start = (
                    section_headings[index + 1].start_line
                    if index + 1 < len(section_headings)
                    else len(lines)
                )
                section_content = "\n".join(lines[heading.end_line:next_start]).strip()
                if not section_content:
                    # Empty sections still delimit their neighbors, but emit no empty chunk.
                    continue
                specs.append(_ChunkSpec(
                    heading=heading.text or "Untitled section",
                    content=section_content,
                    explicit_id=heading.chunk_id,
                ))
        else:
            content_lines = list(lines)
            if title_heading is not None:
                content_lines = self._without_line_range(
                    content_lines, title_heading.start_line, title_heading.end_line
                )
            content = "\n".join(content_lines).strip()
            if content:
                specs.append(_ChunkSpec(
                    heading=(title_heading.text if title_heading else document.title),
                    content=content,
                    explicit_id=(title_heading.chunk_id if title_heading else None),
                ))

        return self._materialize(document, specs)

    def build_chunks(self, documents: Iterable[KnowledgeDocument]) -> list[KnowledgeChunk]:
        chunks: list[KnowledgeChunk] = []
        seen_document_paths: dict[str, str] = {}
        for document in documents:
            previous_path = seen_document_paths.get(document.document_id)
            if previous_path is not None:
                raise self._error(
                    document,
                    f"duplicate document_id; also found in {previous_path}",
                )
            seen_document_paths[document.document_id] = document.source_path
            chunks.extend(self.chunk_document(document))
        return chunks

    def _validate_document(self, document: KnowledgeDocument) -> None:
        if not isinstance(document.document_id, str) or not document.document_id.strip():
            raise self._error(document, "document_id must be a non-empty string")
        if not isinstance(document.knowledge_type, KnowledgeType):
            raise self._error(document, "knowledge_type must be a valid KnowledgeType")
        if not isinstance(document.scope, KnowledgeScope):
            raise self._error(document, "scope must be a valid KnowledgeScope")
        if not isinstance(document.scope_key, str) or not document.scope_key.strip():
            raise self._error(document, "scope_key must be a non-empty string")

    def _read_headings(self, document: KnowledgeDocument) -> list[_Heading]:
        tokens = self.markdown_parser.parse(document.content)
        headings: list[_Heading] = []
        for index, token in enumerate(tokens):
            if token.type != "heading_open" or token.map is None:
                continue
            level = int(token.tag[1:])
            inline = tokens[index + 1] if index + 1 < len(tokens) else None
            raw_heading = inline.content.strip() if inline and inline.type == "inline" else ""
            chunk_id = None
            match = _EXPLICIT_CHUNK_ID.search(raw_heading)
            if match:
                chunk_id = match.group(1)
                raw_heading = raw_heading[:match.start()].strip()
                if not _VALID_EXPLICIT_ID.fullmatch(chunk_id):
                    raise self._error(
                        document,
                        f"invalid explicit chunk id {chunk_id!r}; use lowercase letters, digits, '_' or '-'",
                    )
            elif "{#" in raw_heading:
                raise self._error(
                    document,
                    f"malformed explicit chunk id in heading {raw_heading!r}",
                )
            headings.append(_Heading(
                level=level,
                text=raw_heading,
                start_line=token.map[0],
                end_line=token.map[1],
                chunk_id=chunk_id,
            ))
        return headings

    def _materialize(
        self, document: KnowledgeDocument, specs: list[_ChunkSpec]
    ) -> list[KnowledgeChunk]:
        explicit_ids = [spec.explicit_id for spec in specs if spec.explicit_id is not None]
        if len(explicit_ids) != len(set(explicit_ids)):
            duplicate = next(key for key in explicit_ids if explicit_ids.count(key) > 1)
            raise self._error(document, f"duplicate explicit chunk_id {duplicate!r}")

        fixed_ids = [spec.fixed_id for spec in specs if spec.fixed_id is not None]
        reserved_ids = set(explicit_ids).union(fixed_ids)
        if len(fixed_ids) != len(set(fixed_ids)) or set(fixed_ids).intersection(explicit_ids):
            raise self._error(document, "chunk_id conflicts with a reserved section id")

        used_ids: set[str] = set()
        chunks: list[KnowledgeChunk] = []
        for spec in specs:
            if spec.fixed_id is not None:
                chunk_id = spec.fixed_id
            elif spec.explicit_id is not None:
                chunk_id = spec.explicit_id
            else:
                base_id = self._heading_slug(spec.heading)
                chunk_id = base_id
                suffix = 2
                while chunk_id in used_ids or chunk_id in reserved_ids:
                    chunk_id = f"{base_id}_{suffix}"
                    suffix += 1
            if chunk_id in used_ids:
                raise self._error(document, f"duplicate chunk_id {chunk_id!r}")
            used_ids.add(chunk_id)
            chunks.append(KnowledgeChunk(
                document_id=document.document_id,
                chunk_id=chunk_id,
                heading=spec.heading,
                content=spec.content,
                knowledge_type=document.knowledge_type,
                topic=document.topic,
                scope=document.scope,
                scope_key=document.scope_key,
                source_path=document.source_path,
            ))
        return chunks

    @staticmethod
    def _heading_slug(heading: str) -> str:
        slug = re.sub(r"[^\w]+", "_", heading.casefold(), flags=re.UNICODE).strip("_")
        return slug or "section"

    @staticmethod
    def _without_line_range(lines: list[str], start: int, end: int) -> list[str]:
        return lines[:start] + lines[end:]

    @staticmethod
    def _error(document: KnowledgeDocument, reason: str) -> KnowledgeDocumentLoadError:
        return KnowledgeDocumentLoadError(
            f"{document.source_path} [document_id={document.document_id!r}]: {reason}"
        )
