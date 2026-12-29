"""Process-wide logging setup.

All log output goes to **stderr**. Under the stdio transport, stdout carries the JSON-RPC
stream, so a single stray line there corrupts the protocol.
"""

from __future__ import annotations

import errno
import json
import logging
import sys
from copy import copy
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from document_intelligence_mcp.config import Settings

_HANDLER_MARKER = "_dimcp_handler"

# Attributes every LogRecord has; anything else on a record came from `extra=`.
# `color_message` is uvicorn's ANSI-coloured duplicate of `msg`.
_STANDARD_ATTRS = frozenset(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {
    "message",
    "asctime",
    "color_message",
}


class JsonFormatter(logging.Formatter):
    """One JSON object per line: ts, level, logger, msg, plus any ``extra=`` fields."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key, value in vars(record).items():
            if key not in _STANDARD_ATTRS and not key.startswith("_"):
                payload[key] = value
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


_TEXT_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"


def _http_bind_hint(record: logging.LogRecord) -> bool | logging.LogRecord:
    # Uvicorn logs the OSError directly and exits after lifespan shutdown.
    error = record.msg
    if record.name != "uvicorn.error" or not isinstance(error, OSError):
        return True
    if error.errno not in (errno.EADDRINUSE, 10048):  # Windows WSAEADDRINUSE
        return True
    hinted = copy(record)
    hinted.msg = f"{error}. Check for a running DocIntel instance or choose a different --port."
    return hinted


def configure_logging(settings: Settings) -> None:
    """Install a single stderr handler on the root logger. Safe to call more than once."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, _HANDLER_MARKER, False):
            root.removeHandler(handler)

    handler = logging.StreamHandler(sys.stderr)
    if settings.transport == "http":
        handler.addFilter(_http_bind_hint)
    setattr(handler, _HANDLER_MARKER, True)
    handler.setFormatter(
        JsonFormatter() if settings.log_format == "json" else logging.Formatter(_TEXT_FORMAT)
    )
    root.addHandler(handler)
    root.setLevel(settings.log_level)
