"""Validated archive output, shared by document and retrieval tools."""

from pydantic import BaseModel, FiniteFloat


class Source(BaseModel):
    document_id: int
    document_version_id: int
    file_name: str
    page_number: int | None
    chunk_id: str | None
    score: FiniteFloat | None


class Passage(Source):
    title: str | None
    content: str


class ArchiveOutput(BaseModel):
    results: list[Passage]
    sources: list[Source]
