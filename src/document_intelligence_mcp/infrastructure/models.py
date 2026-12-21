"""Query embeddings and bounded reranking. Hosted inference requires explicit credentials."""

import contextlib
import json
import logging
import math
import re

import httpx

from document_intelligence_mcp.config import Settings
from document_intelligence_mcp.domain.ports import Row

logger = logging.getLogger(__name__)


class Inference:
    def __init__(self, settings: Settings, client: httpx.AsyncClient):
        self.settings = settings
        self.client = client
        self.base = settings.ollama_url.rstrip("/")
        if settings.embedding_model is None or settings.embedding_model.provider not in {
            "ollama",
            "cloudflare",
        }:
            raise ValueError("Unsupported embedding provider")
        self.model = settings.embedding_model
        if "cloudflare" in (self.model.provider, settings.reranker_provider) and not (
            settings.cloudflare_api_token and settings.cloudflare_account_id
        ):
            raise ValueError("Cloudflare requires explicitly configured credentials")

    async def _cloudflare(self, model: str, body: Row) -> Row:
        token = self.settings.cloudflare_api_token
        if not token:
            raise ValueError("Cloudflare disabled")
        url = f"https://api.cloudflare.com/client/v4/accounts/{self.settings.cloudflare_account_id}/ai/run/{model}"
        for _ in range(3):
            res = await self.client.post(
                url, json=body, headers={"Authorization": f"Bearer {token.get_secret_value()}"}
            )
            if res.status_code not in {429, 500, 502, 503, 504}:
                break
        res.raise_for_status()
        payload = res.json()
        if not payload["success"] or not isinstance(payload["result"], dict):
            raise ValueError("Inference failed")
        return dict(payload["result"])

    async def embed(self, query: str) -> list[float]:
        if self.model.provider == "cloudflare":
            result = await self._cloudflare(
                self.model.model_id,
                {
                    "queries": [query],
                    "instruction": (
                        "Given a question about government accounting and archive documents, "
                        "retrieve the passages that answer the question"
                    ),
                },
            )
            raw = result["data"][0]
        else:
            res = await self.client.post(
                self.base + "/api/embed",
                json={"model": self.model.model_id, "input": [self.model.query_prefix + query]},
            )
            res.raise_for_status()
            raw = res.json()["embeddings"][0]
        vector = [float(x) for x in raw]
        if (
            len(vector) != self.model.embedding_dimension
            or not all(map(math.isfinite, vector))
            or not any(vector)
        ):
            raise ValueError("Invalid query embedding")
        return vector

    async def rerank(self, query: str, candidates: list[Row], top_k: int) -> list[Row]:
        provider = self.settings.reranker_provider
        if provider == "disabled" or len(candidates) <= 1:
            return candidates[:top_k]
        try:
            if provider == "cloudflare":
                data = await self._cloudflare(
                    self.settings.reranker_model,
                    {
                        "query": query,
                        "contexts": [
                            {"text": r["content"].replace("\n", " ").strip()[:1800] or " "}
                            for r in candidates
                        ],
                        "top_k": min(top_k, len(candidates)),
                    },
                )
                scores = {int(item["id"]): float(item["score"]) for item in data["response"]}
                if not scores or not all(
                    0 <= i < len(candidates) and math.isfinite(s) for i, s in scores.items()
                ):
                    raise ValueError("Invalid reranker output")
                if not all(0 <= s <= 1 for s in scores.values()):
                    scores = {i: 1 / (1 + math.exp(-s)) for i, s in scores.items()}
                ranked = [candidates[i] | {"rerank_score": s} for i, s in scores.items()]
            else:
                ranked = [r.copy() for r in candidates]
                for i in range(0, len(ranked), 10):
                    batch = ranked[i : i + 10]
                    for idx, score in (await self._evaluate_batch(query, batch, i)).items():
                        if i <= idx < i + len(batch) and math.isfinite(score):
                            ranked[idx]["rerank_score"] = score
            return sorted(
                ranked, key=lambda r: r.get("rerank_score", r.get("relevance_score", 0.0)), reverse=True
            )[:top_k]
        except (httpx.HTTPError, ValueError, TypeError, IndexError, KeyError, OverflowError):
            logger.warning("Reranking unavailable, preserving candidate order")
            return candidates[:top_k]

    async def _evaluate_batch(self, query: str, batch: list[Row], offset: int) -> dict[int, float]:
        doc_entries = []
        for local_idx, doc in enumerate(batch):
            global_idx = offset + local_idx

            snippet = doc.get("content", "").replace("\n", " ").strip()[:350]
            doc_entries.append(f"[{global_idx}] {snippet}")

        docs_text = "\n".join(doc_entries)
        prompt = (
            "You are an expert search reranker for a government and document archive.\n"
            "Score the relevance of each document to the search query on a scale from 0.00 to 1.00.\n"
            "- 0.90 to 1.00: Directly answers or contains the exact information.\n"
            "- 0.60 to 0.89: Highly relevant background or related provisions.\n"
            "- 0.20 to 0.59: Tangentially mentions topics or keywords.\n"
            "- 0.00 to 0.19: Irrelevant.\n\n"
            f"Query: {query}\n\n"
            f"Documents:\n{docs_text}\n\n"
            "Return JSON only mapping each document ID to its relevance score, for example:\n"
            '{"0": 0.95, "1": 0.10}'
        )

        resp = await self.client.post(
            self.base + "/api/generate",
            json={
                "model": self.settings.reranker_model,
                "prompt": prompt,
                "stream": False,
                "format": "json",
                "options": {"temperature": 0.0},
            },
        )
        resp.raise_for_status()
        return self._parse_scores(resp.json().get("response", "{}"))

    def _parse_scores(self, raw_text: str) -> dict[int, float]:

        scores: dict[int, float] = {}
        try:
            parsed = json.loads(raw_text)
            if isinstance(parsed, dict):
                for k, v in parsed.items():
                    clean_k = re.sub(r"\D", "", str(k))
                    if not clean_k:
                        continue
                    idx = int(clean_k)
                    if isinstance(v, (int, float)):
                        scores[idx] = float(v)
                    elif isinstance(v, dict) and "score" in v:
                        scores[idx] = float(v["score"])
            elif isinstance(parsed, list):
                for item in parsed:
                    if isinstance(item, dict) and "id" in item and "score" in item:
                        scores[int(item["id"])] = float(item["score"])
        except Exception:
            matches = re.findall(r"\[?(\d+)\]?\s*[:=]\s*([0-1]?\.\d+|\d+)", raw_text)
            for m_id, m_score in matches:
                with contextlib.suppress(ValueError):
                    scores[int(m_id)] = float(m_score)
        return scores
