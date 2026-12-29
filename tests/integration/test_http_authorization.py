"""Exercise the actual stateless SDK transport and signature checks with synthetic data."""

import time
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.testclient import TestClient

from document_intelligence_mcp import lifespan
from document_intelligence_mcp.app import create_server, http_options
from document_intelligence_mcp.domain.access import AccessScope
from tests.integration.test_http_health import MCP_HEADERS

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def signer():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def archive():
    db = AsyncMock()

    async def parent(scope: AccessScope, version: int, parent_id: str):
        if "internal" not in scope.clearance_levels or (
            scope.target_doc_ids is not None and 10 not in scope.target_doc_ids
        ):
            return None
        return dict(
            document_id=10,
            document_version_id=version,
            parent_id=parent_id,
            file_name="test.pdf",
            content="Internal fixture",
            token_count=2,
            section_title="Section",
            page_number=1,
        )

    db.parent.side_effect = parent
    return db


@pytest.fixture
def call(make_settings, signer, archive, tmp_path, monkeypatch):
    key = tmp_path / "public.pem"
    key.write_bytes(
        signer.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    settings = make_settings(
        transport="http",
        http_json_response=True,
        enabled_domains=["documents", "archive_pages"],
        database_url="postgresql://localhost/test",
        jwt_public_key_file=str(key),
    )

    @asynccontextmanager
    async def fake_database(_):
        yield object()

    monkeypatch.setattr(lifespan, "open_database", fake_database)
    monkeypatch.setattr(lifespan, "PostgresArchive", lambda _: archive)
    app = create_server(settings).streamable_http_app(**http_options(settings))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:

        def invoke(*, extra=None, wrong_key=False, pages=None, omit=None, **claims):
            now = int(time.time())
            payload = (
                dict(
                    iss="ids",
                    aud="docintel-mcp",
                    sub="1",
                    iat=now,
                    exp=now + 300,
                    scope="documents:read:v2",
                    document_grants=[],
                    clearance_levels=["internal"],
                )
                | claims
            )
            payload.pop(omit, None)
            signing_key = (
                rsa.generate_private_key(public_exponent=65537, key_size=2048) if wrong_key else signer
            )
            token = jwt.encode(payload, signing_key, algorithm="RS256")
            response = client.post(
                "/mcp",
                headers={**MCP_HEADERS, "Authorization": f"Bearer {token}"},
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": "fetch_parent_context" if pages is None else "read_pages",
                        "arguments": pages
                        if pages is not None
                        else {"document_version_id": 1, "parent_chunk_id": "P001", **(extra or {})},
                    },
                },
            )
            assert response.status_code == 200, response.text
            return response.json()["result"]

        yield invoke


@pytest.mark.parametrize(
    "claims",
    [
        {"exp": 1},
        {"wrong_key": True},
        {"aud": "other"},
        {"iss": "unknown"},
        {"scope": "wrong"},
        {"exp": 4102444800},
        {"target_doc_ids": None},
        {"target_doc_ids": [True]},
        {"clearance_levels": ["admin"]},
        {"extra": {"clearance_levels": ["secret"]}},
        {"extra": {"document_grants": ["read_all"]}},
        {"scope": "documents:read"},  # issued by an IDS that predates ownership
        {"document_grants": None},
        {"document_grants": "read_all"},
        {"document_grants": ["read_everything"]},
        {"document_grants": [True]},
        {"omit": "document_grants"},
        {"sub": "one"},
        {"sub": ""},
        {"sub": "0"},
        {"sub": "-1"},
        {"sub": "1 OR 1=1"},
        {"sub": "1\n"},
        {"sub": "\u0661"},
        {"sub": "2147483648"},
    ],
)
def test_invalid_identity_stops_before_database(call, archive, claims):
    assert call(**claims)["isError"]
    archive.parent.assert_not_awaited()


@pytest.mark.parametrize(
    ("grants", "read_all", "read_public"),
    [
        ([], False, False),
        (["read_public"], False, True),
        (["read_all"], True, False),
        (["read_all", "read_public"], True, True),
    ],
)
def test_signed_identity_and_grants_reach_the_query(call, archive, grants, read_all, read_public):
    assert not call(sub="42", document_grants=grants, target_doc_ids=[10])["isError"]
    assert archive.parent.await_args.args[0] == AccessScope(
        user_id=42,
        clearance_levels=("internal",),
        read_all=read_all,
        read_public=read_public,
        target_doc_ids=(10,),
    )


def test_parent_context_access_is_per_call(call):
    allowed = call(target_doc_ids=[10])
    assert allowed["structuredContent"]["sources"][0]["document_id"] == 10
    assert "Internal fixture" in allowed["content"][0]["text"]
    denied = call(clearance_levels=["public"], target_doc_ids=[10])
    assert denied == call(target_doc_ids=[20]) == call(target_doc_ids=[])
    assert "No parent context found" in denied["content"][0]["text"]
    assert denied["structuredContent"] == {"results": [], "sources": []}


def test_backend_failure_is_not_not_found(call, archive):
    archive.parent.side_effect = ConnectionError("private query")
    result = call()
    assert result["isError"]
    assert "unavailable" in result["content"][0]["text"]
    assert "private query" not in str(result)


PAGE_CLAIMS = dict(scope="archive:pages", target_doc_ids=[10], archive_version_id=42)


@pytest.mark.parametrize(
    "change",
    [
        {"scope": "documents:read:v2"},
        {"scope": "documents:read:v2 archive:pages"},
        {"omit": "document_grants"},
        {"archive_version_id": None},
        {"archive_version_id": True},
        {"archive_version_id": 0},
        {"target_doc_ids": []},
        {"target_doc_ids": [10, 11]},
        {"target_doc_ids": None},
    ],
)
def test_invalid_page_token(call, archive, change):
    assert call(pages={}, **(PAGE_CLAIMS | change))["isError"]
    archive.pages.assert_not_awaited()


@pytest.mark.parametrize(
    "args",
    [
        {"document_version_id": 5},
        {"archive_version_id": 5},
        {"start_page": 0},
        {"start_page": 3, "end_page": 2},
        {"end_page": 2**31},
    ],
)
def test_invalid_page_arguments(call, archive, args):
    assert call(pages=args, **PAGE_CLAIMS)["isError"]
    archive.pages.assert_not_awaited()


def test_tokens_cannot_cross_operations(call, archive):
    assert call(**PAGE_CLAIMS)["isError"]
    assert call(pages={})["isError"]
    archive.parent.assert_not_awaited()
    archive.pages.assert_not_awaited()


def test_signed_page_range_and_budget(call, archive):
    scope = AccessScope(
        user_id=1,
        clearance_levels=("internal",),
        read_all=False,
        read_public=False,
        target_doc_ids=(10,),
        archive_version_id=42,
    )
    archive.pages.return_value = [
        dict(
            document_id=10,
            document_version_id=42,
            title="Example",
            file_name="test.pdf",
            page_number=i,
            page_count=8,
            content=body,
        )
        for i, body in enumerate(["abc", "", "Z" * 6000], 2)
    ]
    result = call(pages={"start_page": 2, "end_page": 8}, **PAGE_CLAIMS)
    archive.pages.assert_awaited_once_with(scope, 2, 4)
    text = result["content"][0]["text"]
    assert "--- Page 2 of 8 ---\nabc" in text
    assert "[no text on this page]" in text
    assert text.endswith("[...page truncated]")
    data = result["structuredContent"]
    assert [s["page_number"] for s in data["sources"]] == [2, 3, 4]
    assert sum(len(r["content"]) for r in data["results"]) == 6000


def test_page_miss_and_backend_error(call, archive):
    archive.pages.return_value = []
    missing = call(pages={"start_page": 4}, **PAGE_CLAIMS)
    assert archive.pages.await_args.args[1:] == (4, 4)
    assert missing["structuredContent"] == {"results": [], "sources": []}
    archive.pages.return_value = [{"page_count": 3, "document_id": 10, "document_version_id": 42}]
    beyond = call(pages={"start_page": 4}, **PAGE_CLAIMS)
    assert beyond["content"][0]["text"] == "The document only has 3 page(s)."
    archive.pages.side_effect = ConnectionError("sensitive detail")
    error = call(pages={}, **PAGE_CLAIMS)
    assert error["isError"] and "sensitive detail" not in str(error)


def test_page_prefix_can_end_in_whitespace(call, archive):
    archive.pages.return_value = [
        dict(
            document_id=10,
            document_version_id=42,
            title="Example",
            file_name="test.pdf",
            page_number=1,
            page_count=1,
            content="z" * 5999 + "  ",
        )
    ]
    result = call(pages={}, **PAGE_CLAIMS)
    assert result["content"][0]["text"].endswith("z \n[...page truncated]")
    assert result["structuredContent"]["results"][0]["content"].endswith("z ")


@pytest.mark.parametrize("change", [{"document_id": 11}, {"document_version_id": 43}, {"page_number": 2}])
def test_unexpected_page_rows_are_rejected(call, archive, change):
    archive.pages.return_value = [
        dict(
            document_id=10,
            document_version_id=42,
            title="Example",
            file_name="test.pdf",
            page_number=1,
            page_count=2,
            content="unrelated page",
        )
        | change
    ]
    result = call(pages={}, **PAGE_CLAIMS)
    assert result["isError"]
    assert "unrelated page" not in str(result)
