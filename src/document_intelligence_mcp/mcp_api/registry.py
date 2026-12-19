"""Explicit map of tool domains. No auto-discovery: adding a domain is a one-line, reviewable change."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from mcp.server.mcpserver import MCPServer

from document_intelligence_mcp.mcp_api.tools import system

Registrar = Callable[[MCPServer], None]

DOMAINS: dict[str, Registrar] = {
    "system": system.register,
}


def register_domains(server: MCPServer, enabled: Iterable[str]) -> None:
    """Register the tools of each enabled domain. Unknown names fail at startup, not at call time."""
    enabled = list(dict.fromkeys(enabled))  # de-duplicate, keep order
    unknown = [name for name in enabled if name not in DOMAINS]
    if unknown:
        raise ValueError(
            f"Unknown tool domain(s): {', '.join(sorted(unknown))}. "
            f"Valid domains: {', '.join(sorted(DOMAINS))}"
        )
    for name in enabled:
        DOMAINS[name](server)
