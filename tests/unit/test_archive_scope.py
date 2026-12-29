"""Every archive query must apply clearance and ownership together, for each document it touches."""

import inspect
import re
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import pytest

from document_intelligence_mcp.domain.access import AccessScope
from document_intelligence_mcp.infrastructure.postgres.archive import PostgresArchive

SCOPE = AccessScope(
    user_id=7,
    clearance_levels=("public", "internal"),
    read_all=False,
    read_public=True,
    target_doc_ids=(10,),
    archive_version_id=42,
)
# Arguments after the scope, and how many documents the query authorizes.
QUERIES = {
    "duplicate_input": ((), 1),
    "exact_duplicates": ((5,), 2),
    "near_candidates": ((5,), 2),
    "versions": ((False, None, None, None), 1),
    "pages": ((1, 3), 1),
    "parent": ((1, "P001"), 1),
    "document": (("10",), 1),
    "dense": (([1], [1.0], 5), 1),
    "lexical": (([1], "rules", 5), 1),
    "references": (([1], "x"), 1),
}


def test_every_query_is_covered():
    public = {
        name for name, _ in inspect.getmembers(PostgresArchive, inspect.iscoroutinefunction) if name[0] != "_"
    }
    assert public == set(QUERIES)


@pytest.mark.anyio
@pytest.mark.parametrize("name", QUERIES)
async def test_query_binds_identity_and_checks_ownership(name):
    connection = AsyncMock()
    connection.fetch.return_value = []

    class FakeDatabase:
        @asynccontextmanager
        async def acquire(self):
            yield connection

    args, documents = QUERIES[name]
    await getattr(PostgresArchive(FakeDatabase()), name)(SCOPE, *args)
    sql, *bound = connection.fetch.await_args.args
    assert bound[:5] == [("public", "internal"), (10,), 7, False, True]
    rule = (
        r"(\S+) = ANY\(\$1::text\[\]\)\s+"
        r"AND \(\$4::bool OR \S+ = \$3::int OR \(\$5::bool AND \1 = 'public'\)\)"
    )
    assert len(re.findall(rule, sql)) == sql.count("$1::") == documents
    assert "$2::int[] IS NULL" in sql
    # PostgreSQL rejects a bound value that the query never mentions.
    assert {int(n) for n in re.findall(r"\$(\d+)", sql)} == set(range(1, len(bound) + 1))
