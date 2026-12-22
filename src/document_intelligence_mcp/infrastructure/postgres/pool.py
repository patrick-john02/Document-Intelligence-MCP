"""One bounded, validated asyncpg pool per database-enabled MCP lifespan."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import asyncpg
from asyncpg.pool import PoolAcquireContext
from pgvector.asyncpg import register_vector

from document_intelligence_mcp.config import Settings
from document_intelligence_mcp.infrastructure.postgres.contract import ContractError, verify_contract


@dataclass(frozen=True)
class Database:
    _pool: asyncpg.Pool[asyncpg.Record]
    timeout: float

    def acquire(self) -> PoolAcquireContext[asyncpg.Record]:
        """Use as an async context manager to return the connection on failure too."""
        return self._pool.acquire(timeout=self.timeout)


@asynccontextmanager
async def open_database(settings: Settings) -> AsyncIterator[Database]:
    if not settings.database_url:
        raise ContractError("Missing DIMCP_DATABASE_URL")
    timeout = settings.database_timeout_seconds
    uses_embeddings = bool(
        {"retrieval", "duplicates"}.intersection(
            settings.enabled_domains
        )
    )

    expected = (
        settings.embedding_model
        if uses_embeddings
        else None
    )

    async def initialize(connection: asyncpg.Connection[asyncpg.Record]) -> None:
        # Runs for every physical connection, including replacements after a disconnect.
        await verify_contract(connection, expected, archive_pages="archive_pages" in settings.enabled_domains)
        if expected is not None:
            await register_vector(connection, schema="public")

    # Open lazily so even a failed first connection is inside our cleanup boundary.
    pool = await asyncpg.create_pool(
        settings.database_url.get_secret_value(),
        min_size=0,
        max_size=settings.database_pool_size,
        timeout=timeout,
        command_timeout=timeout,
        init=initialize,
        server_settings={"application_name": "document-intelligence-mcp"},
    )
    database = Database(pool, timeout)
    try:
        try:
            async with database.acquire():
                pass  # Force initialization before reporting readiness.
        except ContractError:
            raise
        except Exception as error:
            # Driver errors can contain credentials, hostnames or fragments of a DSN.
            raise ContractError(f"IDS database startup failed ({type(error).__name__})") from None
        yield database
    finally:
        async with asyncio.timeout(timeout):
            await pool.close()
