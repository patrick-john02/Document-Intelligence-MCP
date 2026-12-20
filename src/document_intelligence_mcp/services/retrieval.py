import asyncio
import logging
from dataclasses import dataclass

from document_intelligence_mcp.domain.access import AccessScope
from document_intelligence_mcp.domain.ports import Archive, Models, Row
from document_intelligence_mcp.domain.ranking import normalize_doc_type, reciprocal_rank_fusion
from document_intelligence_mcp.domain.references import build_reference_patterns, extract_reference_codes
from document_intelligence_mcp.domain.render import (
    FIND_CANDIDATES,
    MAX_DOCS,
    find_text,
    reference_text,
    search_text,
)

logger = logging.getLogger(__name__)


class SearchUnavailableError(RuntimeError):
    """Both candidate sources failed."""


@dataclass
class Retrieval:
    archive: Archive
    models: Models
    candidate_pool: int = 20

    async def hybrid(
        self,
        scope: AccessScope,
        query: str,
        top_k: int,
        historical: bool,
        ids: list[int] | None,
        kind: str | None,
        year: int | None,
        expand: bool,
    ) -> list[Row]:
        query = query.strip()
        if not query:
            return []
        versions = await self.archive.versions(scope, historical, ids, normalize_doc_type(kind), year)
        if not versions:
            return []

        async def dense() -> list[Row]:
            vector = await self.models.embed(query)
            return await self.archive.dense(scope, versions, vector, self.candidate_pool)

        vectors, keywords = await asyncio.gather(
            dense(), self.archive.lexical(scope, versions, query, self.candidate_pool), return_exceptions=True
        )
        for result in (vectors, keywords):
            if isinstance(result, BaseException) and not isinstance(result, Exception):
                raise result
        if not isinstance(vectors, list) and not isinstance(keywords, list):
            raise SearchUnavailableError()
        if not isinstance(vectors, list):
            logger.warning("Dense search unavailable")
            vectors = []
        if not isinstance(keywords, list):
            logger.warning("Lexical search unavailable")
            keywords = []
        if keywords:
            fused = reciprocal_rank_fusion(vectors, keywords, k=60, top_k=self.candidate_pool)
        else:
            fused = [r | {"relevance_score": r["vector_score"]} for r in vectors[: self.candidate_pool]]
        hits = await self.models.rerank(query, fused, top_k)
        if expand:
            for hit in hits:
                if parent_id := hit.get("parent_chunk_id"):
                    parent = await self.archive.parent(scope, hit["document_version_id"], parent_id)
                    if parent:
                        hit.update(parent_content=parent["content"], parent_title=parent["section_title"])
        return hits

    async def search_documents(
        self,
        scope: AccessScope,
        query: str,
        top_k: int,
        include_historical: bool,
        expand_parents: bool,
        document_ids: list[int] | None,
        doc_type: str | None,
        year: int | None,
    ) -> tuple[str, list[Row], list[Row]]:
        hits = await self.hybrid(
            scope,
            query,
            max(1, min(top_k or 4, 6)),
            include_historical,
            document_ids,
            doc_type,
            year,
            expand_parents,
        )
        return search_text(query, hits, expand_parents)

    async def find_documents(
        self,
        scope: AccessScope,
        query: str,
        doc_type: str | None,
        year: int | None,
        document_ids: list[int] | None,
        include_historical: bool,
        limit: int,
    ) -> tuple[str, list[Row], list[Row]]:
        hits = await self.hybrid(
            scope, query, FIND_CANDIDATES, include_historical, document_ids, doc_type, year, False
        )
        return find_text(query, hits, max(1, min(limit or 10, MAX_DOCS)))

    async def lookup_reference(
        self, scope: AccessScope, reference: str, doc_type: str | None, include_historical: bool, limit: int
    ) -> tuple[str, list[Row], list[Row]]:
        codes = extract_reference_codes(reference)
        patterns = build_reference_patterns(codes)
        if not patterns:
            return (
                f"'{reference}' does not look like a reference number. "
                f"Use find_documents or search_documents instead.",
                [],
                [],
            )
        ids = await self.archive.versions(scope, include_historical, None, normalize_doc_type(doc_type), None)
        if not ids:
            return f"No documents found for reference {', '.join(codes)}.", [], []
        rows = await self.archive.references(scope, ids, patterns[0])
        return reference_text(codes, patterns[1], rows, max(1, min(limit or 10, MAX_DOCS)))
