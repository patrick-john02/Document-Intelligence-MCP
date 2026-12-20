"""Composition root: the only place that wires settings, resources and tool domains together."""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from document_intelligence_mcp import __version__
from document_intelligence_mcp.config import Settings
from document_intelligence_mcp.container import AppContainer, Readiness
from document_intelligence_mcp.infrastructure.auth import TokenVerifier
from document_intelligence_mcp.lifespan import make_lifespan
from document_intelligence_mcp.mcp_api.registry import register_domains

INSTRUCTIONS = (
    "Document-Intelligence-MCP provides document-intelligence capabilities for an archive of documents: "
    "retrieval, document access, classification, metadata extraction, OCR and topic discovery. "
    "Only the capability domains enabled on this deployment are exposed; call get_server_info to see them."
)


def create_server(settings: Settings) -> MCPServer[AppContainer]:
    """Build an independent, fully wired server. Call it once per process (or per test)."""
    verifier = None
    if settings.needs_database and settings.jwt_public_key_file:
        if settings.transport != "http" or not settings.http_stateless:
            raise ValueError("Protected tools require stateless HTTP")
        verifier = TokenVerifier(settings.jwt_public_key_file, settings.jwt_issuer)
    container = AppContainer(settings=settings, verifier=verifier)
    server: MCPServer[AppContainer] = MCPServer(
        name=settings.server_name,
        version=__version__,
        instructions=INSTRUCTIONS,
        lifespan=make_lifespan(container),
        log_level=None,  # we configure logging ourselves (observability.logging)
    )
    register_domains(server, settings.enabled_domains, protected=verifier is not None)
    _add_health_routes(server, container.readiness)
    return server


def _add_health_routes(server: MCPServer[AppContainer], readiness: Readiness) -> None:
    # Custom routes skip MCP authorization, so they must never return anything sensitive.

    async def healthz(_request: Request) -> Response:
        return JSONResponse({"status": "ok"})

    async def readyz(_request: Request) -> Response:
        if readiness.ready:
            return JSONResponse({"status": "ready"})
        return JSONResponse({"status": "not_ready"}, status_code=503)

    # Called directly rather than as decorators: the SDK decorator is untyped (mypy strict).
    server.custom_route("/healthz", methods=["GET"], include_in_schema=False)(healthz)
    server.custom_route("/readyz", methods=["GET"], include_in_schema=False)(readyz)


def http_options(settings: Settings) -> dict[str, Any]:
    """Streamable-HTTP options shared by ``__main__`` and the HTTP tests."""
    security = None  # SDK default: Host/Origin checks for loopback binds
    if settings.allowed_hosts or settings.allowed_origins:
        security = TransportSecuritySettings(
            allowed_hosts=list(settings.allowed_hosts),
            allowed_origins=list(settings.allowed_origins),
        )
    return {
        "streamable_http_path": settings.http_path,
        "stateless_http": settings.http_stateless,
        "json_response": settings.http_json_response,
        "max_request_body_size": settings.max_request_body_bytes,
        "transport_security": security,
        "host": settings.http_host,
    }
