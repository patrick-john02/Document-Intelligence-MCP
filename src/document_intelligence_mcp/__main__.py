"""Command-line entry point: ``docintel-mcp`` or ``python -m document_intelligence_mcp``."""

from __future__ import annotations

import argparse
import logging
from collections.abc import Sequence
from typing import Any

from document_intelligence_mcp.app import create_server, http_options
from document_intelligence_mcp.config import load_settings
from document_intelligence_mcp.observability.logging import configure_logging

logger = logging.getLogger("document_intelligence_mcp")


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="docintel-mcp", description="Run the Document-Intelligence MCP server."
    )
    parser.add_argument("--transport", choices=["stdio", "http"], help="override DIMCP_TRANSPORT")
    parser.add_argument("--host", help="override DIMCP_HTTP_HOST (http transport only)")
    parser.add_argument("--port", type=int, help="override DIMCP_HTTP_PORT (http transport only)")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = _parse_args(argv)
    overrides: dict[str, Any] = {}
    if args.transport is not None:
        overrides["transport"] = args.transport
    if args.host is not None:
        overrides["http_host"] = args.host
    if args.port is not None:
        overrides["http_port"] = args.port

    settings = load_settings(**overrides)
    configure_logging(settings)
    server = create_server(settings)

    startup: dict[str, Any] = {"transport": settings.transport, "enabled_domains": settings.enabled_domains}
    if settings.transport == "http" and settings.environment != "prod":
        startup["address"] = f"http://{settings.http_host}:{settings.http_port}{settings.http_path}"
    logger.info("starting server", extra=startup)

    if settings.transport == "stdio":
        server.run()
    else:
        server.run("streamable-http", port=settings.http_port, **http_options(settings))


if __name__ == "__main__":
    main()
