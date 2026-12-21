from typing import Annotated

from mcp.server.mcpserver import Context, MCPServer
from pydantic import Field

from document_intelligence_mcp.mcp_api.tools.archive import READ_ONLY, ArchiveResult, invoke


def register(server: MCPServer) -> None:
    @server.tool(
        name="fetch_parent_context",
        description=(
            "Retrieve the full enclosing parent section for a child chunk to obtain surrounding context."
        ),
        annotations=READ_ONLY,
    )
    async def fetch_parent_context(
        ctx: Context,
        document_version_id: Annotated[
            int, Field(description="The document version ID the child chunk belongs to.")
        ],
        parent_chunk_id: Annotated[
            str, Field(description="The parent chunk ID (e.g. 'P001') to retrieve full section context for.")
        ],
    ) -> ArchiveResult:
        return await invoke(
            ctx,
            "documents",
            "fetch_parent_context",
            document_version_id=document_version_id,
            parent_chunk_id=parent_chunk_id,
        )

    @server.tool(
        name="fetch_document_content",
        description="Retrieve the full text content and metadata of a specific document by its ID or title.",
        annotations=READ_ONLY,
    )
    async def fetch_document_content(
        ctx: Context,
        document_ref: Annotated[
            str,
            Field(
                description="The document ID (e.g '5') or title/file name to fetch full readable text for."
            ),
        ],
    ) -> ArchiveResult:
        return await invoke(ctx, "documents", "fetch_document_content", document_ref=document_ref)
