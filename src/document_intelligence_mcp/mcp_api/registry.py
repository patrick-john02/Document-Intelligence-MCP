"""Explicit map of tool domains. No auto-discovery: adding a domain is a one-line, reviewable change."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from mcp.server.mcpserver import MCPServer

from document_intelligence_mcp.config import DATABASE_DOMAINS
from document_intelligence_mcp.mcp_api.tools import documents, retrieval, system

Registrar = Callable[[MCPServer], None]

DOMAINS: dict[str, Registrar] = {
    "system": system.register,
    "documents": documents.register,
    "archive_pages": documents.register_pages,
    "retrieval": retrieval.register,
}


def register_domains(server: MCPServer, enabled: Iterable[str], *, protected: bool = False) -> None:
    """Register the tools of each enabled domain. Unknown names fail at startup, not at call time."""
    enabled = list(dict.fromkeys(enabled))  # de-duplicate, keep order
    known = DOMAINS.keys()
    unknown = [name for name in enabled if name not in known]
    if unknown:
        raise ValueError(
            f"Unknown tool domain(s): {', '.join(sorted(unknown))}. Valid domains: {', '.join(sorted(known))}"
        )
    for name in enabled:
        if protected or name not in DATABASE_DOMAINS:
            DOMAINS[name](server)
