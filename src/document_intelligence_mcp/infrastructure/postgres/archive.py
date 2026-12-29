# ruff: noqa: S608 -- static SQL fragments only, all inputs bound by asyncpg.
"""All reads join current IDS authorization facts before candidate selection."""

import re
from typing import Any

from document_intelligence_mcp.domain.access import AccessScope
from document_intelligence_mcp.domain.ports import Row
from document_intelligence_mcp.infrastructure.postgres.pool import Database


def _readable(clearance: str, owner: str) -> str:
    """Clearance AND a grant, for one document. Mirrors IDS principal_sql_clause (ADR-0005)."""
    return f"""(
        {clearance} = ANY($1::text[])
        AND ($4::bool OR {owner} = $3::int OR ($5::bool AND {clearance} = 'public'))
    )"""


# $1-$5 are always the caller's scope, bound by _fetch. Query arguments start at $6.
_SCOPE = (
    _readable("v.clearance_level", "v.owner_id")
    + """
    AND ($2::int[] IS NULL OR v.document_id = ANY($2))
"""
)
_HITS = """
    v.*, c.chunk_id, c.page_number, c.parent_chunk_id, c.content, c.chunk_index,
    c.section_title, coalesce(c.chunk_type,'paragraph') AS chunk_type
"""


# Only constant projections and the shared access predicate are joined below.
# All runtime values use asyncpg bind parameters.
class PostgresArchive:
    def __init__(self, database: Database):
        self.database = database

    async def _fetch(self, scope: AccessScope, sql: str, *args: Any) -> list[Row]:
        async with self.database.acquire() as con:
            rows = await con.fetch(
                sql,
                scope.clearance_levels,
                scope.target_doc_ids,
                scope.user_id,
                scope.read_all,
                scope.read_public,
                *args,
            )
        return [dict(r) for r in rows]

    # retrieve the source document
    async def duplicate_input(
        self,
        scope: AccessScope,
    ) -> Row | None:
        rows = await self._fetch(
            scope,
            """
            SELECT
                v.document_id,
                v.document_version_id,
                v.has_checksum,
                left(v.full_text, 6001) AS full_text
            FROM mcp_contract.v1_duplicate_inputs v
            WHERE """
            + _SCOPE
            + """
              AND v.document_version_id = $6
            LIMIT 1
            """,
            scope.archive_version_id,
        )

        return rows[0] if rows else None

    # will do exact duplicate detection
    # Finds other authorized documents with the same stored file checksum.
    async def exact_duplicates(
        self,
        scope: AccessScope,
        limit: int,
    ) -> list[Row]:
        return await self._fetch(
            scope,
            """
            SELECT DISTINCT ON (p.candidate_document_id)
                p.candidate_document_id AS document_id,
                p.candidate_version_id AS document_version_id,
                p.title,
                p.file_name

            FROM mcp_contract.v1_exact_duplicate_pairs p

            WHERE p.source_version_id = $6

              AND """
            + _readable("p.source_clearance", "p.source_owner_id")
            + " AND "
            + _readable("p.candidate_clearance", "p.candidate_owner_id")
            + """
              AND $2::int[] IS NULL

            ORDER BY
                p.candidate_document_id,
                p.candidate_version_id DESC

            LIMIT $7
            """,
            scope.archive_version_id,
            limit,
        )

    # this uses vector databases
    async def near_candidates(
        self,
        scope: AccessScope,
        limit: int,
    ) -> list[Row]:
        return await self._fetch(
            scope,
            """
            SELECT
                candidate.document_id,
                candidate.document_version_id,
                candidate.title,
                candidate.file_name,
                left(candidate.full_text, 6001) AS full_text

            FROM mcp_contract.v1_duplicate_inputs source

            JOIN mcp_contract.v1_duplicate_inputs candidate
              ON candidate.document_id <> source.document_id

            WHERE source.document_version_id = $6

              AND """
            + _readable("source.clearance_level", "source.owner_id")
            + " AND "
            + _readable("candidate.clearance_level", "candidate.owner_id")
            + """
              AND candidate.is_current

              AND $2::int[] IS NULL

            ORDER BY candidate.document_version_id DESC

            LIMIT $7
            """,
            scope.archive_version_id,
            limit,
        )

    async def versions(
        self, scope: AccessScope, historical: bool, ids: list[int] | None, kind: str | None, year: int | None
    ) -> list[int]:
        rows = await self._fetch(
            scope,
            """
            SELECT v.document_version_id FROM mcp_contract.v1_document_versions v
            WHERE """
            + _SCOPE
            + """
              AND ($6::bool OR v.is_current)
              AND ($7::int[] IS NULL OR v.document_id=ANY($7))
              AND ($8::text IS NULL OR v.doc_type=$8)
              AND ($9::int IS NULL OR extract(year from v.series_years)=$9)
        """,
            historical,
            scope.restrict(ids),
            kind,
            year,
        )
        return [r["document_version_id"] for r in rows]

    async def pages(self, scope: AccessScope, start: int, end: int) -> list[Row]:
        # For an out-of-range request, return the count without returning page text.
        return await self._fetch(
            scope,
            """
            SELECT v.document_id, v.document_version_id, v.file_name, v.title,
                   p.page_number, p.page_count,
                   CASE WHEN p.page_number >= $7 THEN left(
                       regexp_replace(p.content, '^[[:space:]]+|[[:space:]]+$', '', 'g'), 6001
                   ) END AS content
            FROM mcp_contract.v1_archive_pages p
            JOIN mcp_contract.v1_document_versions v USING (document_version_id)
            WHERE """
            + _SCOPE
            + """
              AND v.document_version_id = $6
              AND (p.page_number BETWEEN $7 AND $8 OR ($7 > p.page_count AND p.page_number = 1))
            ORDER BY p.page_number LIMIT 3
        """,
            scope.archive_version_id,
            start,
            end,
        )

    async def parent(self, scope: AccessScope, version: int, parent_id: str) -> Row | None:
        rows = await self._fetch(
            scope,
            """
            SELECT v.*,p.parent_id,p.content,p.section_title,p.page_number,p.token_count
            FROM mcp_contract.v1_document_versions v
            JOIN mcp_contract.v1_parent_chunks p USING(document_version_id)
            WHERE """
            + _SCOPE
            + """
              AND v.document_version_id=$6 AND p.parent_id=$7 LIMIT 1
        """,
            version,
            parent_id,
        )
        return rows[0] if rows else None

    async def document(self, scope: AccessScope, reference: str) -> list[Row]:
        # Keep page order and fetch just enough text to detect truncation.
        return await self._fetch(
            scope,
            """
            WITH chosen AS (
                SELECT v.* FROM mcp_contract.v1_document_versions v
                WHERE """
            + _SCOPE
            + """
                  AND v.is_current
                  AND CASE WHEN $7::bool THEN v.document_id::text=$6
                       ELSE lower(v.title)=lower($6) OR lower(v.file_name)=lower($6) END
                ORDER BY v.document_id, v.version_number DESC LIMIT 1
            ), fragments AS (
                SELECT v.*, c.page_number, c.chunk_id,c.chunk_index,left(c.content,6001) AS content,
                       sum(length(c.content)+2) OVER (ORDER BY c.chunk_index)
                           - length(c.content)-2 AS start_at
                FROM chosen v JOIN mcp_contract.v1_chunks c USING(document_version_id)
                WHERE c.content <> ''
            ) SELECT * FROM fragments WHERE start_at<=6000 ORDER BY chunk_index
        """,
            reference.strip(),
            reference.strip().isdigit(),
        )

    async def dense(self, scope: AccessScope, ids: list[int], vector: list[float], limit: int) -> list[Row]:
        return await self._fetch(
            scope,
            "SELECT "
            + _HITS
            + """,
                c.embedding OPERATOR(public.<=>) $7::public.vector AS vector_score
            FROM mcp_contract.v1_chunk_embeddings c
            JOIN mcp_contract.v1_document_versions v USING(document_version_id)
            WHERE """
            + _SCOPE
            + """
              AND v.document_version_id=ANY($6::int[])
            ORDER BY vector_score LIMIT $8
        """,
            ids,
            vector,
            limit,
        )

    async def lexical(self, scope: AccessScope, ids: list[int], query: str, limit: int) -> list[Row]:
        code = bool(re.search(r"[A-Za-z0-9]+[-_/\s]?[0-9]+", query))
        return await self._fetch(
            scope,
            "SELECT "
            + _HITS
            + """,
                ts_rank(c.search_vector,q) AS lexical_score
            FROM mcp_contract.v1_chunks c
            JOIN mcp_contract.v1_document_versions v USING(document_version_id)
            CROSS JOIN plainto_tsquery('english',$7) q
            CROSS JOIN LATERAL to_tsvector('english',coalesce(v.title,'')||' '||
                coalesce(v.department_order,'')||' '||coalesce(v.file_name,'')) AS meta
            WHERE """
            + _SCOPE
            + """
              AND v.document_version_id=ANY($6::int[])
              AND (c.search_vector @@ q OR ($8::bool AND c.content ILIKE $9)
                   OR (c.chunk_index<3 AND meta @@ q))
            ORDER BY ts_rank(c.search_vector,q)+ts_rank(meta,q) DESC,c.chunk_index ASC LIMIT $10
        """,
            ids,
            query,
            code,
            f"%{query}%",
            limit,
        )

    async def references(self, scope: AccessScope, ids: list[int], pattern: str) -> list[Row]:
        return await self._fetch(
            scope,
            """
            WITH eligible AS (
                SELECT v.* FROM mcp_contract.v1_document_versions v
                WHERE """
            + _SCOPE
            + """ AND v.document_version_id=ANY($6::int[])
            ), hits AS (
                SELECT c.document_version_id,c.page_number,c.chunk_id,c.chunk_index,c.content
                FROM mcp_contract.v1_chunks c JOIN eligible USING(document_version_id)
                WHERE c.content ~* $7 ORDER BY c.document_version_id,c.chunk_index LIMIT 200
            )
            SELECT v.*, v.document_version_id AS version_id,
                   (v.title ~* $7 OR v.file_name ~* $7) AS title_hit,
                   h.content,h.chunk_id,h.page_number
            FROM eligible v LEFT JOIN hits h USING(document_version_id)
            WHERE h.chunk_id IS NOT NULL OR v.title ~* $7 OR v.file_name ~* $7
            ORDER BY v.document_version_id,h.chunk_index
        """,
            ids,
            pattern,
        )
