"""The agent-facing API contract.

Tool names, descriptions, input/output JSON Schemas and annotations are what deployed agents
(and their prompts) depend on. Any diff to the snapshot must be deliberate and called out in
the pull request. Regenerate with ``UPDATE_SNAPSHOTS=1 uv run pytest tests/contract``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer

from document_intelligence_mcp import __version__
from document_intelligence_mcp.container import AppContainer
from document_intelligence_mcp.mcp_api.registry import register_domains

pytestmark = [pytest.mark.contract, pytest.mark.anyio]

SNAPSHOT = Path(__file__).parent / "snapshots" / "tools.json"
CONTRACT_KEYS = ("name", "title", "description", "inputSchema", "outputSchema", "annotations")


def _normalise(tools: list[Any]) -> list[dict[str, Any]]:
    dumped = [tool.model_dump(by_alias=True, exclude_none=True, mode="json") for tool in tools]
    return sorted(
        ({key: tool[key] for key in CONTRACT_KEYS if key in tool} for tool in dumped),
        key=lambda tool: tool["name"],
    )


async def test_tool_list_matches_snapshot(server: MCPServer[AppContainer]) -> None:
    # Inspect the full published contract without credentials or opening a database.
    register_domains(server, ["documents", "retrieval", "archive_pages"], protected=True)
    async with Client(server) as client:
        actual = _normalise((await client.list_tools()).tools)

    rendered = json.dumps(actual, indent=2, sort_keys=True) + "\n"
    if os.environ.get("UPDATE_SNAPSHOTS") == "1":
        SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        SNAPSHOT.write_text(rendered, encoding="utf-8", newline="\n")

    assert SNAPSHOT.exists(), f"Missing {SNAPSHOT.name}; run with UPDATE_SNAPSHOTS=1 to create it"
    assert json.loads(SNAPSHOT.read_text(encoding="utf-8")) == actual, (
        "Tool contract changed. If intended, regenerate with UPDATE_SNAPSHOTS=1 and note it in the PR."
    )


async def test_get_server_info_returns_structured_content(server: MCPServer[AppContainer]) -> None:
    async with Client(server) as client:
        result = await client.call_tool("get_server_info", {})

    assert result.is_error is False
    assert result.structured_content == {
        "name": "document-intelligence-mcp",
        "version": __version__,
        "enabled_domains": ["system"],
    }
