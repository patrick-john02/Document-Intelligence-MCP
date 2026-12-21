from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from document_intelligence_mcp.config import Settings, load_settings
from tests.conftest import SettingsFactory


def test_defaults_are_safe_for_local_use(make_settings: SettingsFactory) -> None:
    settings = make_settings()
    assert settings.transport == "stdio"
    assert settings.http_host == "127.0.0.1"
    assert settings.http_stateless is True
    assert settings.http_json_response is False
    assert settings.enabled_domains == ["system"]
    assert settings.allowed_hosts == []


def test_reads_prefixed_environment_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DIMCP_ENVIRONMENT", "test")
    monkeypatch.setenv("DIMCP_LOG_LEVEL", "debug")
    monkeypatch.setenv("DIMCP_HTTP_PORT", "9000")
    monkeypatch.setenv("DIMCP_HTTP_STATELESS", "false")

    settings = load_settings()

    assert settings.log_level == "DEBUG"
    assert settings.http_port == 9000
    assert settings.http_stateless is False


def test_list_settings_are_comma_separated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DIMCP_ENVIRONMENT", "test")
    monkeypatch.setenv("DIMCP_ENABLED_DOMAINS", "system, documents,,")
    monkeypatch.setenv("DIMCP_DATABASE_URL", "postgresql://localhost/test")
    monkeypatch.setenv("DIMCP_ALLOWED_HOSTS", "mcp.internal:443,mcp.internal")

    settings = load_settings()

    assert settings.enabled_domains == ["system", "documents"]
    assert settings.allowed_hosts == ["mcp.internal:443", "mcp.internal"]


def test_overrides_win_over_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DIMCP_ENVIRONMENT", "test")
    monkeypatch.setenv("DIMCP_TRANSPORT", "stdio")

    assert load_settings(transport="http").transport == "http"


def test_dotenv_is_read_only_in_dev(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("DIMCP_SERVER_NAME=from-dotenv\n", encoding="utf-8")

    assert load_settings().server_name == "from-dotenv"  # environment defaults to dev

    monkeypatch.setenv("DIMCP_ENVIRONMENT", "test")
    assert load_settings().server_name == "document-intelligence-mcp"


def test_rejects_invalid_values(make_settings: SettingsFactory) -> None:
    with pytest.raises(ValidationError):
        make_settings(transport="sse")
    with pytest.raises(ValidationError):
        make_settings(http_port=0)
    with pytest.raises(ValidationError):
        make_settings(http_path="mcp")


def test_prod_http_requires_allowed_hosts(make_settings: SettingsFactory) -> None:
    with pytest.raises(ValidationError, match="DIMCP_ALLOWED_HOSTS"):
        make_settings(environment="prod", transport="http")

    settings = make_settings(environment="prod", transport="http", allowed_hosts=["mcp.internal"])
    assert settings.allowed_hosts == ["mcp.internal"]


def test_prod_stdio_does_not_need_allowed_hosts(make_settings: SettingsFactory) -> None:
    assert make_settings(environment="prod", transport="stdio").environment == "prod"


@pytest.mark.parametrize("host", ["0.0.0.0", "::"])  # noqa: S104
def test_wildcard_bind_requires_explicit_allowed_hosts(make_settings: SettingsFactory, host: str) -> None:
    with pytest.raises(ValidationError, match=f"Binding to {host}"):
        make_settings(transport="http", http_host=host)

    assert make_settings(transport="http", http_host=host, allowed_hosts=["mcp.internal"]).http_host == host


def test_settings_are_immutable(make_settings: SettingsFactory) -> None:
    settings: Settings = make_settings()
    with pytest.raises(ValidationError):
        settings.transport = "http"  # type: ignore[misc]


@pytest.mark.parametrize("key_file", [None, "", " "])
def test_prod_documents_require_jwt_public_key(
    make_settings: SettingsFactory,
    key_file: str | None,
) -> None:
    with pytest.raises(ValidationError, match="DIMCP_JWT_PUBLIC_KEY_FILE"):
        make_settings(
            environment="prod",
            transport="http",
            allowed_hosts=["mcp.internal"],
            enabled_domains=["documents"],
            database_url="postgresql://localhost/test",
            jwt_public_key_file=key_file,
        )


def test_prod_documents_accept_configured_public_key(
    make_settings: SettingsFactory,
) -> None:
    settings = make_settings(
        environment="prod",
        transport="http",
        allowed_hosts=["mcp.internal"],
        enabled_domains=["documents"],
        database_url="postgresql://localhost/test",
        jwt_public_key_file="public.pem",
    )

    assert settings.jwt_public_key_file == "public.pem"


@pytest.mark.parametrize("environment", ["dev", "test"])
def test_nonproduction_database_checks_allow_missing_public_key(
    make_settings: SettingsFactory,
    environment: str,
) -> None:
    settings = make_settings(
        environment=environment,
        enabled_domains=["documents"],
        database_url="postgresql://localhost/test",
    )

    assert settings.needs_database is True
    assert settings.jwt_public_key_file is None
