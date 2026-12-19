from __future__ import annotations

import pytest
from mcp.server.mcpserver import MCPServer

from document_intelligence_mcp.app import create_server
from document_intelligence_mcp.mcp_api.registry import DOMAINS, register_domains
from tests.conftest import SettingsFactory


@pytest.mark.anyio
async def test_registers_enabled_domains() -> None:
    server: MCPServer = MCPServer(name="t", log_level=None)
    register_domains(server, ["system", "system"])  # duplicates are ignored

    names = [tool.name for tool in await server.list_tools()]
    assert names == ["get_server_info"]


def test_unknown_domain_fails_with_valid_names() -> None:
    server: MCPServer = MCPServer(name="t", log_level=None)
    with pytest.raises(ValueError, match="Unknown tool domain") as excinfo:
        register_domains(server, ["system", "retreival"])

    message = str(excinfo.value)
    assert "retreival" in message
    for name in DOMAINS:
        assert name in message


def test_unknown_domain_fails_at_server_creation(make_settings: SettingsFactory) -> None:
    with pytest.raises(ValueError, match="Unknown tool domain"):
        create_server(make_settings(enabled_domains=["nope"]))
