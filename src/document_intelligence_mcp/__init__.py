"""Document-Intelligence-MCP: an MCP server exposing document-intelligence capabilities to AI agents."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("document-intelligence-mcp")
except PackageNotFoundError:  # pragma: no cover - only when running from an uninstalled checkout
    __version__ = "0.0.0"

__all__ = ["__version__"]
