"""The single place that reaches into the SDK request context for the lifespan value."""

from __future__ import annotations

from typing import cast

from mcp.server.mcpserver import Context

from document_intelligence_mcp.container import AppContainer


def get_container(ctx: Context) -> AppContainer:
    """Return the ``AppContainer`` yielded by the lifespan for this server."""
    container = ctx.request_context.lifespan_context
    if not isinstance(container, AppContainer):  # pragma: no cover - wiring bug, not a runtime condition
        raise TypeError(f"Expected AppContainer as lifespan context, got {type(container).__name__}")
    return cast(AppContainer, container)
