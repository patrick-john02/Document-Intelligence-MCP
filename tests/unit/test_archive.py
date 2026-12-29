from dataclasses import replace
from unittest.mock import AsyncMock

import pytest

from document_intelligence_mcp.domain.access import AccessScope
from document_intelligence_mcp.domain.ranking import DOC_TYPES, normalize_doc_type, reciprocal_rank_fusion
from document_intelligence_mcp.domain.references import extract_reference_codes
from document_intelligence_mcp.domain.render import UNVERIFIED_NOTE
from document_intelligence_mcp.services.documents import Documents
from document_intelligence_mcp.services.retrieval import Retrieval, SearchUnavailableError

scope = AccessScope(
    user_id=1, clearance_levels=("public",), read_all=False, read_public=False, target_doc_ids=(10,)
)
hit = dict(
    document_id=10,
    document_version_id=1,
    chunk_id="C001",
    file_name="test.pdf",
    content="rules",
    page_number=1,
    needs_text_review=True,
    text_verified=False,
    vector_score=0.1,
    parent_chunk_id="P001",
)


def test_access_scope():
    assert scope.restrict([10, 30]) == [10]
    assert scope.restrict([30]) == [10]
    assert replace(scope, target_doc_ids=()).restrict(None) == []
    assert replace(scope, target_doc_ids=None).restrict(None) is None


def test_document_types_and_codes():
    assert DOC_TYPES == ["clearance", "communication", "leaves", "other"]
    assert normalize_doc_type(" Memo ") == "communication"
    assert normalize_doc_type("leave") == "leaves"
    assert normalize_doc_type("invalid") is None
    assert extract_reference_codes("Find DV-2026-00128") == ["DV-2026-00128"]


def test_fusion_uses_version_and_chunk():
    other = hit | {"document_version_id": 2}
    fused = reciprocal_rank_fusion([other, hit], [hit])
    assert len(fused) == 2
    assert fused[0]["relevance_score"] == pytest.approx(1 / 62 + 1 / 61)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("dense", "lexical", "count"),
    [
        ("ok", "ok", 1),
        ("failed", "ok", 1),
        ("ok", "failed", 1),
        ("empty", "empty", 0),
        ("failed", "empty", 0),
        ("empty", "failed", 0),
        ("failed", "failed", None),
    ],
)
async def test_search_failures(dense, lexical, count):
    db, models = AsyncMock(), AsyncMock()
    db.versions.return_value = [1]
    models.embed.return_value = [1.0, 0.0]
    models.rerank.side_effect = lambda query, rows, limit: rows[:limit]
    for method, state in ((db.dense, dense), (db.lexical, lexical)):
        if state == "failed":
            method.side_effect = ConnectionError()
        else:
            method.return_value = [hit.copy()] if state == "ok" else []
    call = Retrieval(db, models).hybrid(scope, "rules", 4, False, None, None, None, False)
    if count is None:
        with pytest.raises(SearchUnavailableError):
            await call
    else:
        assert len(await call) == count


@pytest.mark.anyio
async def test_scope_failure_stops_both_paths():
    db, models = AsyncMock(), AsyncMock()
    db.versions.side_effect = ConnectionError()
    with pytest.raises(ConnectionError):
        await Retrieval(db, models).hybrid(scope, "rules", 4, False, None, None, None, False)
    models.embed.assert_not_awaited()
    db.lexical.assert_not_awaited()


@pytest.mark.anyio
async def test_expansion_rechecks_parent_scope():
    db, models = AsyncMock(), AsyncMock()
    db.versions.return_value = [1]
    db.dense.return_value = [hit.copy()]
    db.lexical.return_value = []
    models.rerank.side_effect = lambda query, rows, limit: rows[:limit]
    db.parent.return_value = None
    rows = await Retrieval(db, models).hybrid(scope, "rules", 4, False, None, None, None, True)
    db.parent.assert_awaited_once_with(scope, 1, "P001")
    assert "parent_content" not in rows[0]


@pytest.mark.anyio
async def test_document_warning_limits_and_provenance():
    db = AsyncMock()
    db.document.return_value = [hit | {"title": "Title", "content": "x" * 6001, "start_at": 0}]
    body, sources, results = await Documents(db).fetch_document_content(scope, "10")
    assert UNVERIFIED_NOTE in body and "truncated" in body
    assert len(results[0]["content"]) == 6000 and sources[0]["chunk_id"] == "C001"
    db.parent.return_value = hit | {
        "content": "y" * 3001,
        "parent_id": "P001",
        "section_title": "Rules",
        "token_count": 7,
    }
    body, sources, _ = await Documents(db).fetch_parent_context(scope, 1, "P001")
    assert "y" * 3000 in body and "y" * 3001 not in body and sources[0]["chunk_id"] == "P001"
