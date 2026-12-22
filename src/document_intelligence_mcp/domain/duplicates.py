"""Pure duplicate detection rules.

    This module handles:

    - Similarity conversion.
    - Comparison input validation.
    - Near-duplicate scoring.
    - Evidence prioritization.
    - Removal of repeated document matches.
"""
import math
from dataclasses import dataclass
from typing import Literal

from document_intelligence_mcp.domain.dedup import (
    default_duplicate_detector,
    tokenize_words,
)

NEAR_THRESHOLD = 0.85
SEMANTIC_THRESHOLD = 0.90

MAX_MATCHES = 10
MAX_NEAR_CANDIDATES = 20
MAX_COMPARISON_CHARS = 6000
MAX_COMPARISON_TOKENS = 1200
MAX_SEMANTIC_QUERY_CHARS = 1500

MatchType = Literal[
    "EXACT_HASH",
    "MINHASH_JACCARD",
    "TOKEN_DISTANCE",
    "SEMANTIC_SIMILARITY",
]


@dataclass(frozen=True, slots=True)
class DuplicateMatch:
    document_id: int
    document_version_id: int
    title: str
    file_name: str
    match_type: MatchType
    similarity: float
    reason: str


def cosine_similarity(distance: float) -> float:
    if not math.isfinite(distance):
        raise ValueError("Invalid cosine distance")

    if distance < -1e-6 or distance > 2.000001:
        raise ValueError("Cosine distance outside expected range")

    return max(0.0, min(1.0, 1.0 - distance))


def usable_comparison_text(text: str) -> bool:
    if len(text) > MAX_COMPARISON_CHARS:
        return False

    tokens = tokenize_words(text)

    return 0 < len(tokens) <= MAX_COMPARISON_TOKENS


def compare_near_duplicate(
    source: str,
    candidate: str,
) -> tuple[MatchType, float] | None:
    if not usable_comparison_text(source):
        raise ValueError("Source text outside comparison limits")

    if not usable_comparison_text(candidate):
        raise ValueError("Candidate text outside comparison limits")

    report = default_duplicate_detector.compare_documents(
        text_a=source,
        text_b=candidate,
        near_duplicate_threshold=NEAR_THRESHOLD,
    )

    if not report.is_near_duplicate:
        return None

    match_type: MatchType = (
        "MINHASH_JACCARD"
        if report.minhash_jaccard_similarity >= NEAR_THRESHOLD
        else "TOKEN_DISTANCE"
    )

    return match_type, report.composite_similarity_score


PRIORITY = {
    "EXACT_HASH": 0,
    "MINHASH_JACCARD": 1,
    "TOKEN_DISTANCE": 1,
    "SEMANTIC_SIMILARITY": 2,
}


def merge_matches(
    matches: list[DuplicateMatch],
) -> list[DuplicateMatch]:
    ordered = sorted(
        matches,
        key=lambda match: (
            PRIORITY[match.match_type],
            -match.similarity,
            match.document_id,
            match.document_version_id,
        ),
    )

    unique: dict[int, DuplicateMatch] = {}

    for match in ordered:
        unique.setdefault(match.document_id, match)

    return list(unique.values())