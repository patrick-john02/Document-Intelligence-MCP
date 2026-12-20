from typing import Annotated

from mcp.server.mcpserver import Context, MCPServer
from pydantic import Field

from document_intelligence_mcp.mcp_api.tools.archive import READ_ONLY, ArchiveResult, invoke


def register(server: MCPServer) -> None:
    @server.tool(
        name="search_documents",
        description=(
            "Two-stage hybrid search internal documents: dense + lexical candidate "
            "generation (~20), RRF, Qwen cross-encoder reranking (top ~5-8), and "
            "parent context expansion with pre-retrieval clearance and version "
            "filtering."
        ),
        annotations=READ_ONLY,
    )
    async def search_documents(
        ctx: Context,
        query: Annotated[
            str,
            Field(
                description=(
                    "Natural language search query, document code (e.g. DV-2026-00128, AO No. "
                    "14), or policy terms to find."
                ),
            ),
        ],
        top_k: Annotated[
            int,
            Field(
                description=(
                    "The maximum number of high-precision document excerpts to retrieve after "
                    "reranking. Default is 4 (range: 1-6)."
                ),
            ),
        ] = 4,
        include_historical: Annotated[
            bool,
            Field(
                description=(
                    "Whether to include previous/historical document versions. Defaults to "
                    "False (only searches current versions)."
                ),
            ),
        ] = False,
        expand_parents: Annotated[
            bool,
            Field(
                description=(
                    "Include enclosing parent section (~1,200 tokens each). Defaults to True. "
                    "Set False for concise excerpts."
                ),
            ),
        ] = True,
        document_ids: Annotated[
            list[int] | None,
            Field(description="Optional list of specific document IDs to restrict search to."),
        ] = None,
        doc_type: Annotated[
            str | None,
            Field(
                description=(
                    "Optional document type filter. One of: clearance, communication, leaves, "
                    "other. Use only when the user names a document type."
                ),
            ),
        ] = None,
        year: Annotated[
            int | None,
            Field(
                description="Optional 4-digit year filter (e.g. 2024). Use only when the user names a year."
            ),
        ] = None,
    ) -> ArchiveResult:
        return await invoke(
            ctx,
            "retrieval",
            "search_documents",
            query=query,
            top_k=top_k,
            include_historical=include_historical,
            expand_parents=expand_parents,
            document_ids=document_ids,
            doc_type=doc_type,
            year=year,
        )

    @server.tool(
        name="find_documents",
        description=(
            "Find WHICH documents match a topic, person, office or purpose. Returns "
            "one row per document (ID, title, type, year, version, pages that "
            "matched, best excerpt). Use this for 'find/list documents about...' "
            "requests. Use search_documents instead when you need the passages that "
            "answer a specific question, and lookup_reference for an exact reference "
            "number."
        ),
        annotations=READ_ONLY,
    )
    async def find_documents(
        ctx: Context,
        query: Annotated[
            str,
            Field(
                description=(
                    "What the documents are about, e.g. 'travel order of Juan Dela Cruz' or "
                    "'liquidation of cash advance for the 2025 seminar'."
                ),
            ),
        ],
        doc_type: Annotated[
            str | None,
            Field(
                description=(
                    "Optional document type filter. One of: clearance, communication, leaves, "
                    "other. Use only when the user names a type."
                ),
            ),
        ] = None,
        year: Annotated[
            int | None, Field(description="Optional 4-digit year. Use only when the user names a year.")
        ] = None,
        document_ids: Annotated[
            list[int] | None, Field(description="Optional list of document IDs to search within.")
        ] = None,
        include_historical: Annotated[
            bool, Field(description="Also include older versions. Default False.")
        ] = False,
        limit: Annotated[int, Field(description="Maximum documents to return (1-20). Default 10.")] = 10,
    ) -> ArchiveResult:
        return await invoke(
            ctx,
            "retrieval",
            "find_documents",
            query=query,
            doc_type=doc_type,
            year=year,
            document_ids=document_ids,
            include_historical=include_historical,
            limit=limit,
        )

    @server.tool(
        name="lookup_reference",
        description=(
            "Exact lookup of a reference number (voucher/OBR/PR/PO/JEV numbers, 'AO "
            "No. 14', account codes) in document titles, file names and text. "
            "Tolerates different separators, 'No.' and dropped leading zeros. Use "
            "this FIRST whenever the user gives a reference number."
        ),
        annotations=READ_ONLY,
    )
    async def lookup_reference(
        ctx: Context,
        reference: Annotated[
            str,
            Field(
                description=(
                    "The reference number exactly as the user gave it, e.g. 'DV-2026-00128', "
                    "'AO No. 14', 'OBR 2025-01-0045', '1011-02-03'. Extra words are ignored."
                ),
            ),
        ],
        doc_type: Annotated[
            str | None,
            Field(
                description=(
                    "Optional document type filter. One of: clearance, communication, leaves, "
                    "other. Use only when the user names a type."
                ),
            ),
        ] = None,
        include_historical: Annotated[
            bool, Field(description="Also include older versions. Default False.")
        ] = False,
        limit: Annotated[int, Field(description="Maximum documents to return (1-20). Default 10.")] = 10,
    ) -> ArchiveResult:
        return await invoke(
            ctx,
            "retrieval",
            "lookup_reference",
            reference=reference,
            doc_type=doc_type,
            include_historical=include_historical,
            limit=limit,
        )
