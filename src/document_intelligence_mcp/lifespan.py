"""Opens and closes long-lived resources, and drives readiness."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from dataclasses import replace

from mcp.server.mcpserver import MCPServer

from document_intelligence_mcp.container import AppContainer
from document_intelligence_mcp.infrastructure.postgres.pool import open_database

logger = logging.getLogger(__name__)

Lifespan = Callable[[MCPServer[AppContainer]], AbstractAsyncContextManager[AppContainer]]


def make_lifespan(container: AppContainer) -> Lifespan:
    """Return the lifespan for ``MCPServer``.

    Runs once per process under stdio and once per HTTP app under streamable HTTP, not per
    request. Resources registered on the exit stack are closed in reverse order.
    """

    @asynccontextmanager
    async def lifespan(_server: MCPServer[AppContainer]) -> AsyncIterator[AppContainer]:
        async with AsyncExitStack() as resources:
            active = container
            if container.settings.needs_database:
                container.readiness.reason = "checking database"
                try:
                    database = await resources.enter_async_context(open_database(container.settings))
                except Exception:
                    container.readiness.reason = "database startup failed"
                    raise
                active = replace(container, database=database)
            container.readiness.ready = True
            container.readiness.reason = "ready"
            logger.info("server ready", extra={"enabled_domains": container.settings.enabled_domains})
            try:
                yield active
            finally:
                container.readiness.ready = False
                container.readiness.reason = "shutting down"
                logger.info("server shutting down")

    return lifespan
