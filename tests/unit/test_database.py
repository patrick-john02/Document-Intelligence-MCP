from __future__ import annotations

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from document_intelligence_mcp import lifespan
from document_intelligence_mcp.app import create_server
from document_intelligence_mcp.config import EmbeddingModel, Settings, load_settings
from document_intelligence_mcp.container import AppContainer
from document_intelligence_mcp.infrastructure.postgres.contract import (
    DOCUMENT_VIEWS,
    DUPLICATE_VIEWS,
    PAGE_VIEWS,
    RETRIEVAL_VIEWS,
    ContractError,
    verify_contract,
)
from tests.conftest import SettingsFactory

URL = "postgresql://localhost/test"
MODEL = EmbeddingModel(
    collection_name="sample",
    provider="test",
    model_id="fixture",
    model_revision="r1",
    embedding_dimension=2,
    normalization="unit",
    query_prefix="query: ",
    document_prefix="",
    distance_metric="cosine",
)


def test_database_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DIMCP_ENABLED_DOMAINS", "system,retrieval,documents")
    with pytest.raises(ValidationError, match="DIMCP_DATABASE_URL"):
        load_settings()
    monkeypatch.setenv("DIMCP_DATABASE_URL", URL)
    with pytest.raises(ValidationError, match="DIMCP_EMBEDDING_MODEL") as error:
        load_settings()
    assert URL not in str(error.value)
    monkeypatch.setenv("DIMCP_EMBEDDING_MODEL", MODEL.model_dump_json())
    settings = load_settings()
    assert settings.embedding_model == MODEL
    assert URL not in repr(settings)
    assert URL not in settings.model_dump_json()


@pytest.mark.parametrize("size", [0, 11])
def test_pool_bounds(make_settings: SettingsFactory, size: int) -> None:
    with pytest.raises(ValidationError):
        make_settings(database_pool_size=size)


def _connection() -> AsyncMock:
    connection = AsyncMock()
    connection.fetchval.return_value = True
    columns = [
        (name, *field.split(":"))
        for name, fields in (DOCUMENT_VIEWS | RETRIEVAL_VIEWS).items()
        for field in fields.split()
    ]
    connection.fetch.return_value = columns
    return connection


@pytest.mark.anyio
async def test_documents_skip_model_query() -> None:
    connection = _connection()
    await verify_contract(connection, None)
    allowed = DOCUMENT_VIEWS | RETRIEVAL_VIEWS | PAGE_VIEWS | DUPLICATE_VIEWS
    assert set(connection.fetchval.await_args.args[1]) == set(allowed)
    connection.fetch.assert_awaited_once()
    assert set(connection.fetch.await_args.args[1]) == set(DOCUMENT_VIEWS)


@pytest.mark.anyio
async def test_duplicate_views_required_when_enabled() -> None:
    connection = _connection()
    with pytest.raises(ContractError, match="v1_duplicate_inputs"):
        await verify_contract(connection, None, duplicates=True)
    assert set(connection.fetch.await_args.args[1]) == set(DOCUMENT_VIEWS | DUPLICATE_VIEWS)


@pytest.mark.anyio
async def test_rejects_unrestricted_reader_or_incompatible_view() -> None:
    connection = _connection()
    connection.fetchval.return_value = False
    with pytest.raises(ContractError, match="docintel_mcp_ro"):
        await verify_contract(connection, None)
    connection.fetch.assert_not_awaited()
    connection.fetchval.return_value = True
    connection.fetch.return_value[0] = ("v1_document_versions", "document_id", "text")
    with pytest.raises(ContractError, match=r"v1_document_versions\.document_id"):
        await verify_contract(connection, None)


@pytest.mark.anyio
@pytest.mark.parametrize("field", list(EmbeddingModel.model_fields))
async def test_rejects_each_model_mismatch(field: str) -> None:
    connection = _connection()
    registration = {**MODEL.model_dump(), "verified_at": object(), field: "different"}
    connection.fetch.side_effect = [connection.fetch.return_value, [registration]]
    with pytest.raises(ContractError, match=field):
        await verify_contract(connection, MODEL)


@pytest.mark.anyio
@pytest.mark.parametrize("rows", [[], [{"verified_at": None}], [{}, {}]])
async def test_requires_one_verified_registration(rows: list[dict]) -> None:
    connection = _connection()
    connection.fetch.side_effect = [connection.fetch.return_value, rows]
    with pytest.raises(ContractError, match="exactly one"):
        await verify_contract(connection, MODEL)


@pytest.mark.anyio
async def test_system_does_not_open_a_database(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected(*args: object) -> None:
        pytest.fail("unexpected database initialization")

    monkeypatch.setattr(lifespan, "open_database", unexpected)
    async with lifespan.make_lifespan(AppContainer(settings))(create_server(settings)) as container:
        assert container.database is None


@pytest.mark.anyio
async def test_domains_share_resource_until_shutdown(
    make_settings: SettingsFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = make_settings(
        enabled_domains=["system", "documents", "retrieval"], database_url=URL, embedding_model=MODEL
    )
    container = AppContainer(settings)
    resource = object()
    events = []

    @asynccontextmanager
    async def open_fake(_settings: Settings):
        events.append("open")
        try:
            yield resource
        finally:
            assert not container.readiness.ready
            events.append("closed")

    monkeypatch.setattr(lifespan, "open_database", open_fake)
    server = create_server(settings)
    assert [tool.name for tool in await server.list_tools()] == ["get_server_info"]
    with pytest.raises(RuntimeError, match="boom"):
        async with lifespan.make_lifespan(container)(server) as active:
            assert active.database is resource
            assert container.readiness.ready
            raise RuntimeError("boom")
    assert events == ["open", "closed"]


@pytest.mark.anyio
async def test_failed_connection_never_ready(make_settings: SettingsFactory) -> None:
    settings = make_settings(enabled_domains=["documents"], database_url="postgresql://host:invalid/test")
    container = AppContainer(settings)
    with pytest.raises(ContractError, match="startup failed") as error:
        async with lifespan.make_lifespan(container)(create_server(settings)):
            pytest.fail("should not start")
    assert "host:invalid" not in str(error.value)
    assert not container.readiness.ready
    assert container.readiness.reason == "database startup failed"


@pytest.mark.anyio
async def test_page_view_required_only_when_enabled() -> None:
    connection = _connection()
    await verify_contract(connection, None)
    with pytest.raises(ContractError, match="v1_archive_pages"):
        await verify_contract(connection, None, archive_pages=True)
    connection.fetch.return_value.extend(
        ("v1_archive_pages", column, "text" if column == "content" else "int4")
        for column in ("document_version_id", "page_number", "page_count", "content")
    )
    await verify_contract(connection, None, archive_pages=True)
