from dataclasses import dataclass

from document_intelligence_mcp.domain.access import AccessScope
from document_intelligence_mcp.domain.ports import Archive, Row
from document_intelligence_mcp.domain.render import MAX_FETCH_DOC_CHARS, MAX_PARENT_CHARS, UNVERIFIED_NOTE


def source(row: Row) -> Row:
    return {
        k: row.get(k) for k in ("document_id", "document_version_id", "file_name", "page_number", "chunk_id")
    } | {"score": None}


@dataclass
class Documents:
    archive: Archive

    async def fetch_document_content(
        self, scope: AccessScope, document_ref: str
    ) -> tuple[str, list[Row], list[Row]]:
        rows = await self.archive.document(scope, document_ref)
        content = "\n\n".join(row["content"] for row in rows)
        if not content.strip():
            return f"Document '{document_ref}' was not found or contains no readable text.", [], []
        doc = rows[0]
        warning = f"{UNVERIFIED_NOTE}\n\n" if doc["needs_text_review"] and not doc["text_verified"] else ""
        text = warning + content
        cap = MAX_FETCH_DOC_CHARS
        suffix = f"\n\n[Note: Document truncated to first {cap} characters.]" if len(text) > cap else ""
        sources = [source(r) for r in rows if r["start_at"] + len(warning) < cap]
        title = doc["title"] or f"Document #{doc['document_id']}"
        return (
            f"## Document Title: {title}\n\nContent:\n{text[:cap]}{suffix}",
            sources,
            [sources[0] | {"title": title, "content": text[:cap]}],
        )

    async def fetch_parent_context(
        self, scope: AccessScope, document_version_id: int, parent_chunk_id: str
    ) -> tuple[str, list[Row], list[Row]]:
        row = await self.archive.parent(scope, document_version_id, parent_chunk_id)
        if not row:
            return (
                f"No parent context found for document version {document_version_id}, "
                f"parent_id '{parent_chunk_id}'.",
                [],
                [],
            )
        content = row["content"]
        if len(content) > MAX_PARENT_CHARS:
            content = content[:MAX_PARENT_CHARS] + "\n[...parent section truncated]"
        text = (
            f"## Parent Section: {row.get('section_title', 'Untitled')} (ID: {row['parent_id']}, "
            f"Tokens: {row['token_count']})\n\n{content}"
        )
        citation = source(row) | {"chunk_id": row["parent_id"]}
        return text, [citation], [citation | {"title": row["section_title"], "content": content}]

    async def read_pages(
        self, scope: AccessScope, start_page: int, end_page: int | None
    ) -> tuple[str, list[Row], list[Row]]:
        if scope.archive_version_id is None or not scope.target_doc_ids or len(scope.target_doc_ids) != 1:
            raise ValueError("Missing archive target")
        end = min(start_page + 2, end_page if end_page is not None else start_page)
        if not 1 <= start_page <= end <= 2147483647:
            raise ValueError("Invalid page range")
        rows = await self.archive.pages(scope, start_page, end)
        if not rows:
            return "No extracted text is available for this document.", [], []
        if any(
            row["document_version_id"] != scope.archive_version_id
            or row["document_id"] != scope.target_doc_ids[0]
            for row in rows
        ):
            raise ValueError("Unexpected archive target")
        total = rows[0]["page_count"]
        if start_page > total:
            return f"The document only has {total} page(s).", [], []

        remaining = MAX_FETCH_DOC_CHARS
        parts: list[str] = []
        sources: list[Row] = []
        results: list[Row] = []
        for row in rows:
            if not remaining:
                break
            number = row["page_number"]
            if number != start_page + len(sources) or number > end:
                raise ValueError("Unexpected archive page")
            # SQL strips before taking a 6,001-character prefix. A space at
            # that boundary may be inside a word sequence on a longer page.
            text = row["content"] or ""
            body = text[:remaining]
            suffix = "\n[...page truncated]" if len(text) > remaining else ""
            remaining -= len(body)
            parts.append(f"--- Page {number} of {total} ---\n{body or '[no text on this page]'}{suffix}")
            citation = source(row)
            sources.append(citation)
            results.append(citation | {"title": row["title"], "content": body})
        return "\n\n".join(parts), sources, results
