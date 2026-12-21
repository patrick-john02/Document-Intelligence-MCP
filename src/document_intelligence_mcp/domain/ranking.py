from typing import Any

DOC_TYPES = [
    "clearance",
    "communication",
    "leaves",
    "other",
]

DOC_TYPE_ALIASES = {
    "leave": "leaves",
    "memo": "communication",
    "memorandum": "communication",
    "letter": "communication",
}


def normalize_doc_type(value: str | None) -> str | None:
    if not value:
        return None
    key = value.strip().lower().replace("-", " ").replace(" ", "_")
    key = DOC_TYPE_ALIASES.get(key, key)
    if key not in DOC_TYPES:
        return None  # unknown type: search without the filter instead of returning nothing
    return key


def reciprocal_rank_fusion(
    vector_results: list[dict[str, Any]],
    lexical_results: list[dict[str, Any]],
    k: int = 60,
    top_k: int = 5,
) -> list[dict[str, Any]]:
    """
    Standard Reciprocal Rank Fusion (RRF) algorithm:
    RRF_score(d) = sum(1 / (k + rank_i))
    Fuses dense vector results and sparse lexical results without requiring score calibration.
    Operates strictly over pre-authorized candidate sets.
    """
    rrf_scores: dict[str, float] = {}
    doc_lookup: dict[str, dict[str, Any]] = {}

    # Rank 1: Dense Vector Results
    for rank, doc in enumerate(vector_results, start=1):
        doc_key = f"{doc.get('document_version_id')}_{doc.get('chunk_id')}"
        doc_lookup[doc_key] = doc
        rrf_scores[doc_key] = rrf_scores.get(doc_key, 0.0) + (1.0 / (k + rank))

    # Rank 2: Lexical Results
    for rank, doc in enumerate(lexical_results, start=1):
        doc_key = f"{doc.get('document_version_id')}_{doc.get('chunk_id')}"
        if doc_key not in doc_lookup:
            doc_lookup[doc_key] = doc
        rrf_scores[doc_key] = rrf_scores.get(doc_key, 0.0) + (1.0 / (k + rank))

    # Sort merged documents by fused RRF score
    sorted_keys = sorted(rrf_scores.keys(), key=lambda x: rrf_scores[x], reverse=True)

    fused_results = []
    for key in sorted_keys[:top_k]:
        item = doc_lookup[key].copy()
        item["relevance_score"] = float(rrf_scores[key])
        fused_results.append(item)

    return fused_results
