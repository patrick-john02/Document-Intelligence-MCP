"""Request boundary. Only verified HTTP headers supply identity and access claims."""

import logging
from typing import Annotated, Any

from mcp.server.mcpserver import Context
from mcp.types import CallToolResult, TextContent, ToolAnnotations

from document_intelligence_mcp.domain.render import SEARCH_UNAVAILABLE_MESSAGE
from document_intelligence_mcp.mcp_api.context import get_container
from document_intelligence_mcp.schemas.archive import ArchiveOutput

logger = logging.getLogger(__name__)
ArchiveResult = Annotated[CallToolResult, ArchiveOutput]
READ_ONLY = ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=False)


def failure(message: str) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=message)],
        is_error=True,
        structured_content={"results": [], "sources": []},
    )


async def invoke(ctx: Context, domain: str, operation: str, **kwargs: Any) -> CallToolResult:
    container = get_container(ctx)
    raw = (ctx.request_context.params or {}).get("arguments") or {}
    if not isinstance(raw, dict) or raw.keys() - kwargs.keys():
        return failure("Invalid tool arguments.")
    if not container.verifier or not ctx.headers:
        return failure("Access denied.")
    try:
        scope = container.verifier.verify(
            ctx.headers.get("authorization", ""), archive_pages=operation == "read_pages"
        )
    except Exception:
        return failure("Access denied.")
    service = container.documents if domain == "documents" else container.retrieval
    try:
        # The handler supplies the operation as a constant, never from tool arguments.
        text, sources, results = await getattr(service, operation)(scope, **kwargs)
        output = ArchiveOutput.model_validate({"sources": sources, "results": results})
        return CallToolResult(
            content=[TextContent(type="text", text=text)], structured_content=output.model_dump(mode="json")
        )
    except Exception as exc:
        logger.warning("Archive operation %s failed (%s)", operation, type(exc).__name__)
        return failure(
            SEARCH_UNAVAILABLE_MESSAGE
            if domain == "retrieval"
            else "Document service temporarily unavailable."
        )
