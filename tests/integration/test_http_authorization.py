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
        enabled_domains=["documents"],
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

        def invoke(*, extra=None, wrong_key=False, **claims):
            now = int(time.time())
            payload = (
                dict(
                    iss="ids",
                    aud="docintel-mcp",
                    sub="one",
                    iat=now,
                    exp=now + 300,
                    scope="documents:read",
                    clearance_levels=["internal"],
                )
                | claims
            )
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
                        "name": "fetch_parent_context",
                        "arguments": {"document_version_id": 1, "parent_chunk_id": "P001", **(extra or {})},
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
    ],
)
def test_invalid_identity_stops_before_database(call, archive, claims):
    assert call(**claims)["isError"]
    archive.parent.assert_not_awaited()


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
