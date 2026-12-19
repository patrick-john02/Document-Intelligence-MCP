"""The typed container of long-lived resources that tools receive through the lifespan."""

from __future__ import annotations

from dataclasses import dataclass, field

from document_intelligence_mcp.config import Settings


@dataclass
class Readiness:
    """Shared between the lifespan (writer) and the ``/readyz`` route (reader)."""

    ready: bool = False
    reason: str = "starting"


@dataclass(frozen=True)
class AppContainer:
    settings: Settings
    readiness: Readiness = field(default_factory=Readiness)
    # Phase 1+: services (retrieval, documents, ...) are added here as typed fields.
