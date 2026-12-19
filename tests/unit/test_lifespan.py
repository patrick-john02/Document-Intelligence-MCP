from __future__ import annotations

import pytest
from mcp.server.mcpserver import MCPServer

from document_intelligence_mcp.config import Settings
from document_intelligence_mcp.container import AppContainer
from document_intelligence_mcp.lifespan import make_lifespan


@pytest.mark.anyio
async def test_lifespan_drives_readiness(settings: Settings) -> None:
    container = AppContainer(settings=settings)
    lifespan = make_lifespan(container)
    assert container.readiness.ready is False
    assert container.readiness.reason == "starting"

    async with lifespan(MCPServer(name="t", log_level=None)) as yielded:
        assert yielded is container
        assert container.readiness.ready is True

    assert container.readiness.ready is False
    assert container.readiness.reason == "shutting down"


@pytest.mark.anyio
async def test_lifespan_marks_not_ready_when_body_fails(settings: Settings) -> None:
    container = AppContainer(settings=settings)

    with pytest.raises(RuntimeError):
        async with make_lifespan(container)(MCPServer(name="t", log_level=None)):
            raise RuntimeError("boom")

    assert container.readiness.ready is False
