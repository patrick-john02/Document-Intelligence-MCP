"""``system`` domain: diagnostics that are safe to expose on every deployment."""

from __future__ import annotations

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations

from document_intelligence_mcp import __version__
from document_intelligence_mcp.mcp_api.context import get_container
from document_intelligence_mcp.schemas.system import ServerInfo

READ_ONLY = ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=False)


def register(server: MCPServer) -> None:
    @server.tool(
        name="get_server_info",
        title="Get server info",
        description=(
            "Return this server's name, version and enabled capability domains. "
            "Use it to check which document-intelligence capabilities are available "
            "before planning tool calls."
        ),
        annotations=READ_ONLY,
    )
    async def get_server_info(ctx: Context) -> ServerInfo:
        container = get_container(ctx)
        settings = container.settings
        return ServerInfo(
            name=settings.server_name,
            version=__version__,
            enabled_domains=[d for d in settings.enabled_domains if d == "system" or container.verifier],
        )
