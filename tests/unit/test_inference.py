"""Only synthetic queries and mocked inference transports."""

import json
import secrets

import httpx
import pytest

from document_intelligence_mcp.infrastructure.models import Inference
from tests.unit.test_database import MODEL

CANDIDATES = [{"content": "first"}, {"content": "second"}]


@pytest.mark.anyio
@pytest.mark.parametrize("provider", ["ollama", "cloudflare"])
async def test_embedding_and_reranking(make_settings, provider):
    token = secrets.token_hex()
    settings = make_settings(
        embedding_model=MODEL.model_copy(update={"provider": provider}),
        reranker_provider=provider,
        cloudflare_account_id="synthetic",
        cloudflare_api_token=token,
    )

    def respond(request):
        body = json.loads(request.content)
        if provider == "cloudflare":
            assert request.headers["Authorization"] == f"Bearer {token}"
            if "queries" in body:
                assert body["queries"] == ["test"]
                result = {"data": [[0, 1]]}
            else:
                assert body["contexts"] == [{"text": "first"}, {"text": "second"}]
                result = {"response": [{"id": 1, "score": 0.9}]}
            return httpx.Response(200, json={"success": True, "result": result})
        if request.url.path == "/api/embed":
            assert body["input"] == ["query: test"]
            return httpx.Response(200, json={"embeddings": [[0, 1]]})
        assert request.url.path == "/api/generate"
        return httpx.Response(200, json={"response": '{"0":0.1, "1":0.9}'})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        models = Inference(settings, client)
        assert await models.embed("test") == [0, 1]
        assert await models.rerank("test", CANDIDATES, 1) == [{"content": "second", "rerank_score": 0.9}]


@pytest.mark.anyio
async def test_invalid_embedding_and_failed_reranker(make_settings):
    settings = make_settings(embedding_model=MODEL.model_copy(update={"provider": "ollama"}))

    def respond(request):
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [[1]]})
        return httpx.Response(503)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        models = Inference(settings, client)
        with pytest.raises(ValueError, match="Invalid query embedding"):
            await models.embed("test")
        assert await models.rerank("test", CANDIDATES, 1) == CANDIDATES[:1]


def test_hosted_provider_requires_credentials(make_settings):
    settings = make_settings(embedding_model=MODEL.model_copy(update={"provider": "cloudflare"}))
    with pytest.raises(ValueError, match="credentials"):
        Inference(settings, None)
