from __future__ import annotations

import errno
import json
import logging
from collections.abc import Iterator

import pytest

from document_intelligence_mcp.observability.logging import configure_logging
from tests.conftest import SettingsFactory


@pytest.fixture(autouse=True)
def _restore_root_logger() -> Iterator[None]:
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


def test_json_lines_go_to_stderr_only(
    make_settings: SettingsFactory, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(make_settings(log_format="json", log_level="INFO"))

    logging.getLogger("dimcp.test").info("hello %s", "world", extra={"tool": "get_server_info"})
    logging.getLogger("dimcp.test").debug("filtered out")

    out, err = capsys.readouterr()
    assert out == ""
    lines = err.strip().splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["level"] == "INFO"
    assert record["logger"] == "dimcp.test"
    assert record["msg"] == "hello world"
    assert record["tool"] == "get_server_info"
    assert "ts" in record


def test_exceptions_are_serialised(
    make_settings: SettingsFactory, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(make_settings())
    try:
        raise ValueError("bad")
    except ValueError:
        logging.getLogger("dimcp.test").exception("failed")

    record = json.loads(capsys.readouterr().err.strip())
    assert "ValueError: bad" in record["exc_info"]


def test_text_format(make_settings: SettingsFactory, capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(make_settings(log_format="text"))
    logging.getLogger("dimcp.test").warning("plain")

    out, err = capsys.readouterr()
    assert out == ""
    assert "WARNING" in err
    assert "dimcp.test: plain" in err


@pytest.mark.parametrize("code", [10048, errno.EADDRINUSE, errno.EACCES])
def test_http_port_hint_only_for_address_conflicts(
    make_settings: SettingsFactory, capsys: pytest.CaptureFixture[str], code: int
) -> None:
    configure_logging(make_settings(transport="http"))
    error = OSError(code, "bind failed")
    logging.getLogger("uvicorn.error").error(error)

    message = json.loads(capsys.readouterr().err)["msg"]
    assert str(error) in message
    assert ("--port" in message) == (code != errno.EACCES)


def test_configure_is_idempotent(make_settings: SettingsFactory) -> None:
    configure_logging(make_settings())
    configure_logging(make_settings())

    ours = [h for h in logging.getLogger().handlers if getattr(h, "_dimcp_handler", False)]
    assert len(ours) == 1
