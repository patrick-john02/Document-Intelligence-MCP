"""MCP contracts for duplicate detection.

"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from document_intelligence_mcp.domain.duplicates import MatchType


class DuplicateResult(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
    )

    document_id: int = Field(gt=0)
    document_version_id: int = Field(gt=0)

    title: str
    file_name: str

    match_type: MatchType

    similarity: float = Field(
        ge=0.0,
        le=1.0,
        allow_inf_nan=False,
    )

    reason: str


class DuplicateReport(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
    )

    document_id: int = Field(gt=0)

    document_version_id: int = Field(gt=0)

    matches: list[DuplicateResult] = Field(
        max_length=10,
    )

    skipped_checks: list[
        Literal[
            "exact",
            "near",
            "semantic",
            "near_coverage",
            "result_limit",
        ]
    ]