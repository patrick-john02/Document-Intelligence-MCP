"""The typed container of long-lived resources that tools receive through the lifespan."""

from __future__ import annotations

from dataclasses import dataclass, field

from document_intelligence_mcp.config import Settings
from document_intelligence_mcp.infrastructure.auth import TokenVerifier
from document_intelligence_mcp.infrastructure.postgres.pool import Database
from document_intelligence_mcp.services.documents import Documents
from document_intelligence_mcp.services.retrieval import Retrieval


@dataclass
class Readiness:
    """Shared between the lifespan (writer) and the ``/readyz`` route (reader)."""

    ready: bool = False
    reason: str = "starting"


@dataclass(frozen=True)
class AppContainer:
    settings: Settings
    readiness: Readiness = field(default_factory=Readiness)
    database: Database | None = None
    verifier: TokenVerifier | None = None
    documents: Documents | None = None
    retrieval: Retrieval | None = None
