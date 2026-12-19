from __future__ import annotations

from collections.abc import Iterator

import pytest
from starlette.testclient import TestClient

from document_intelligence_mcp.app import create_server, http_options
from tests.conftest import SettingsFactory

pytestmark = pytest.mark.integration

MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
LIST_TOOLS = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}


@pytest.fixture
def client(make_settings: SettingsFactory) -> Iterator[TestClient]:
    settings = make_settings(transport="http")
    app = create_server(settings).streamable_http_app(**http_options(settings))
    # As a context manager so the ASGI lifespan (and our readiness) runs.
    with TestClient(app, base_url="http://127.0.0.1:8000") as test_client:
        yield test_client


def test_healthz(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readyz_after_startup(client: TestClient) -> None:
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_readyz_is_503_before_startup(make_settings: SettingsFactory) -> None:
    settings = make_settings(transport="http")
    app = create_server(settings).streamable_http_app(**http_options(settings))
    # Not entered as a context manager: the lifespan never runs.
    response = TestClient(app, base_url="http://127.0.0.1:8000").get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}


def test_mcp_endpoint_serves_allowed_host(client: TestClient) -> None:
    response = client.post("/mcp", json=LIST_TOOLS, headers=MCP_HEADERS)
    assert response.status_code == 200
    assert "get_server_info" in response.text


def test_mcp_endpoint_rejects_unlisted_host(client: TestClient) -> None:
    response = client.post("/mcp", json=LIST_TOOLS, headers={**MCP_HEADERS, "Host": "evil.example.com"})
    assert response.status_code == 421


def test_mcp_endpoint_honours_configured_allowlist(make_settings: SettingsFactory) -> None:
    settings = make_settings(transport="http", allowed_hosts=["mcp.internal"])
    app = create_server(settings).streamable_http_app(**http_options(settings))
    with TestClient(app, base_url="http://mcp.internal") as test_client:
        assert test_client.post("/mcp", json=LIST_TOOLS, headers=MCP_HEADERS).status_code == 200
        loopback = {**MCP_HEADERS, "Host": "127.0.0.1:8000"}
        assert test_client.post("/mcp", json=LIST_TOOLS, headers=loopback).status_code == 421
