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
