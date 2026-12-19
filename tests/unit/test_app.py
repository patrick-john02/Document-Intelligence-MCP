from __future__ import annotations

import pytest
from pydantic import ValidationError

from document_intelligence_mcp.__main__ import main
from document_intelligence_mcp.app import create_server, http_options
from tests.conftest import SettingsFactory


@pytest.mark.anyio
async def test_servers_are_independent(make_settings: SettingsFactory) -> None:
    first = create_server(make_settings(server_name="first"))
    second = create_server(make_settings(server_name="second"))

    assert first is not second
    assert first.name == "first"
    assert second.name == "second"
    # Each registers its own tools; nothing is shared through module state.
    assert [t.name for t in await first.list_tools()] == ["get_server_info"]
    assert [t.name for t in await second.list_tools()] == ["get_server_info"]


def test_http_options_use_sdk_loopback_protection_by_default(make_settings: SettingsFactory) -> None:
    options = http_options(make_settings(transport="http"))
    assert options["transport_security"] is None  # SDK enables Host/Origin checks for loopback
    assert options["stateless_http"] is True
    assert options["streamable_http_path"] == "/mcp"


def test_http_options_apply_allowlists(make_settings: SettingsFactory) -> None:
    options = http_options(
        make_settings(
            transport="http", allowed_hosts=["mcp.internal"], allowed_origins=["https://ids.internal"]
        )
    )
    security = options["transport_security"]
    assert security.enable_dns_rebinding_protection is True
    assert security.allowed_hosts == ["mcp.internal"]
    assert security.allowed_origins == ["https://ids.internal"]


def test_cli_overrides_are_validated_before_the_server_starts() -> None:
    with pytest.raises(ValidationError, match="Binding to 0.0.0.0"):
        main(["--transport", "http", "--host", "0.0.0.0"])  # noqa: S104
