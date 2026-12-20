"""The typed container of long-lived resources that tools receive through the lifespan."""

from __future__ import annotations

from dataclasses import dataclass, field

from document_intelligence_mcp.config import Settings
from document_intelligence_mcp.infrastructure.postgres.pool import Database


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
