"""Contracts for the ``system`` tool domain.

Model docstrings and field descriptions are published to agents as JSON Schema, so write
them for the model, not for maintainers.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


# Deliberately minimal: no hostnames, paths, environment or runtime versions (fingerprinting).
class ServerInfo(BaseModel):
    """Basic information about this MCP server."""

    name: str = Field(description="The server's configured name.")
    version: str = Field(description="The server package version.")
    enabled_domains: list[str] = Field(description="Capability domains whose tools this server exposes.")
