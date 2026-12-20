"""Optional, read-only integration checks against the IDS B1 disposable database."""

from __future__ import annotations

import os

import asyncpg
import pytest
from pgvector import Vector
from starlette.testclient import TestClient

from document_intelligence_mcp.app import create_server, http_options
from document_intelligence_mcp.config import EmbeddingModel
from document_intelligence_mcp.container import AppContainer
from document_intelligence_mcp.infrastructure.postgres.contract import ContractError
from document_intelligence_mcp.lifespan import make_lifespan
from tests.conftest import SettingsFactory

pytestmark = pytest.mark.integration


@pytest.fixture
def reader_url() -> str:
    url = os.getenv("TEST_MCP_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_MCP_DATABASE_URL to an IDS B1 disposable reader URL")
    return url


@pytest.fixture
def registration() -> EmbeddingModel:
    value = os.getenv("TEST_MCP_EMBEDDING_MODEL")
    if not value:
        pytest.skip("Set TEST_MCP_EMBEDDING_MODEL to the disposable registration JSON")
    return EmbeddingModel.model_validate_json(value)


def test_documents_http_lifespan(make_settings: SettingsFactory, reader_url: str) -> None:
    settings = make_settings(
        transport="http", database_url=reader_url, enabled_domains=["system", "documents"]
    )
    app = create_server(settings).streamable_http_app(**http_options(settings))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.get("/readyz").json() == {"status": "ready"}
    assert TestClient(app, base_url="http://127.0.0.1:8000").get("/readyz").status_code == 503


@pytest.mark.anyio
async def test_retrieval_pool(
    make_settings: SettingsFactory, reader_url: str, registration: EmbeddingModel
) -> None:
    settings = make_settings(
        enabled_domains=["system", "documents", "retrieval"],
        database_url=reader_url,
        embedding_model=registration,
        database_pool_size=2,
    )
    container = AppContainer(settings)
    async with make_lifespan(container)(create_server(settings)) as active:
        database = active.database
        assert database is not None and active.readiness.ready
        async with database.acquire() as first, database.acquire() as second:
            assert first.get_server_pid() != second.get_server_pid()
            for connection in (first, second):
                assert await connection.fetchval("SHOW transaction_read_only") == "on"
                vector = await connection.fetchval("SELECT $1::public.vector", [1.0, 0.0])
                assert isinstance(vector, Vector)
                assert vector.to_list() == [1.0, 0.0]
                with pytest.raises(asyncpg.InsufficientPrivilegeError):
                    await connection.fetchval("SELECT 1 FROM public.documents LIMIT 0")
    assert not container.readiness.ready
    with pytest.raises(asyncpg.InterfaceError):
        async with database.acquire():
            pytest.fail("pool left open after shutdown")


@pytest.mark.anyio
async def test_mismatch_blocks_readiness(
    make_settings: SettingsFactory, reader_url: str, registration: EmbeddingModel
) -> None:
    settings = make_settings(
        enabled_domains=["retrieval"],
        database_url=reader_url,
        embedding_model=registration.model_copy(update={"model_revision": registration.model_revision + "x"}),
    )
    container = AppContainer(settings)
    with pytest.raises(ContractError, match="model_revision"):
        async with make_lifespan(container)(create_server(settings)):
            pytest.fail("unverified embedding revision was accepted")
    assert not container.readiness.ready
