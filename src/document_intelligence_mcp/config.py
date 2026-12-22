"""Typed settings, read from ``DIMCP_*`` environment variables.

This is the only module that reads configuration from the environment. Build ``Settings``
once at the entry point (``__main__.main``) or in a test fixture and pass it down; there is
deliberately no module-level ``settings`` instance.
"""

from __future__ import annotations

import os
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

Environment = Literal["dev", "test", "prod"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

ENV_PREFIX = "DIMCP_"
DEV_ENV_FILE = ".env"
WILDCARD_HOSTS = frozenset({"0.0.0.0", "::"})  # noqa: S104 - listed so we can refuse them by default
DEFAULT_MAX_REQUEST_BODY_BYTES = 4 * 1024 * 1024

# Comma-separated in the environment (DIMCP_ENABLED_DOMAINS=system,retrieval) rather than JSON.
CsvList = Annotated[list[str], NoDecode]
DATABASE_DOMAINS = frozenset({"documents", "retrieval", "archive_pages"})


class EmbeddingModel(BaseModel):
    """Expected IDS registration. Prefix whitespace is significant."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    collection_name: str
    provider: str
    model_id: str
    model_revision: str
    embedding_dimension: int = Field(gt=0)
    normalization: str
    query_prefix: str
    document_prefix: str
    distance_metric: Literal["cosine"]

    @field_validator("collection_name", "provider", "model_id", "model_revision", "normalization")
    @classmethod
    def _nonempty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Embedding identifiers must not be blank")
        return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX,
        env_file=None,  # .env is opt-in, see load_settings()
        extra="ignore",
        frozen=True,
        hide_input_in_errors=True,
    )

    # Server
    server_name: str = "document-intelligence-mcp"
    environment: Environment = "dev"

    # Logging
    log_level: LogLevel = "INFO"
    log_format: Literal["json", "text"] = "json"

    # Transport
    transport: Literal["stdio", "http"] = "stdio"
    http_host: str = "127.0.0.1"
    http_port: int = Field(default=8000, ge=1, le=65535)
    http_path: str = "/mcp"
    http_stateless: bool = True
    # Keep streaming (SSE) responses so tools can report progress later (e.g. OCR).
    http_json_response: bool = False
    max_request_body_bytes: int = Field(default=DEFAULT_MAX_REQUEST_BODY_BYTES, gt=0)
    allowed_hosts: CsvList = Field(default_factory=list)
    allowed_origins: CsvList = Field(default_factory=list)

    # Tool domains
    enabled_domains: CsvList = Field(default_factory=lambda: ["system"])

    # The dedicated IDS reader is limited to ten connections across all replicas.
    database_url: SecretStr | None = Field(default=None, exclude=True, repr=False)
    database_pool_size: int = Field(default=4, ge=1, le=10)
    database_timeout_seconds: float = Field(default=10, gt=0, allow_inf_nan=False)
    embedding_model: EmbeddingModel | None = None
    jwt_public_key_file: str | None = None
    jwt_issuer: str = "ids"
    ollama_url: str = "http://127.0.0.1:11434"
    cloudflare_account_id: str | None = None
    cloudflare_api_token: SecretStr | None = Field(default=None, exclude=True, repr=False)
    reranker_provider: Literal["ollama", "cloudflare", "disabled"] = "ollama"
    reranker_model: str = "qwen2.5:1.5b-instruct"
    candidate_pool: int = Field(default=20, ge=1, le=200)

    @property
    def needs_database(self) -> bool:
        return not DATABASE_DOMAINS.isdisjoint(self.enabled_domains)

    @model_validator(mode="after")
    def _check_database(self) -> Self:
        if self.needs_database:
            if not self.database_url or not self.database_url.get_secret_value().startswith(
                ("postgresql://", "postgres://")
            ):
                raise ValueError("Set DIMCP_DATABASE_URL to a PostgreSQL reader URL")

            if "retrieval" in self.enabled_domains and self.embedding_model is None:
                raise ValueError("Retrieval requires DIMCP_EMBEDDING_MODEL")

            if self.environment == "prod" and not (self.jwt_public_key_file or "").strip():
                raise ValueError("Production database domains require DIMCP_JWT_PUBLIC_KEY_FILE")
        return self

    @field_validator("allowed_hosts", "allowed_origins", "enabled_domains", mode="before")
    @classmethod
    def _split_csv(cls, value: Any) -> Any:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_log_level(cls, value: Any) -> Any:
        return value.upper() if isinstance(value, str) else value

    @field_validator("http_path")
    @classmethod
    def _path_starts_with_slash(cls, value: str) -> str:
        if not value.startswith("/"):
            raise ValueError("http_path must start with '/'")
        return value

    @model_validator(mode="after")
    def _check_http_exposure(self) -> Self:
        if self.transport != "http":
            return self
        if self.environment == "prod" and not self.allowed_hosts:
            raise ValueError(
                "DIMCP_ALLOWED_HOSTS must list the Host header values this server answers to "
                "when DIMCP_ENVIRONMENT=prod and DIMCP_TRANSPORT=http"
            )
        if self.http_host in WILDCARD_HOSTS and not self.allowed_hosts:
            # The SDK only auto-enables Host/Origin checks for loopback binds, so a wildcard
            # bind without an allowlist would have no DNS-rebinding protection at all.
            raise ValueError(f"Binding to {self.http_host} requires DIMCP_ALLOWED_HOSTS to be set explicitly")
        return self


def load_settings(**overrides: Any) -> Settings:
    """Build settings from the environment; ``overrides`` (e.g. CLI flags) win over it.

    ``.env`` is read only in the ``dev`` environment, so a stray file can never change a
    test or production deployment.
    """
    environment = overrides.get("environment") or os.environ.get(f"{ENV_PREFIX}ENVIRONMENT", "dev")
    env_file = DEV_ENV_FILE if environment == "dev" else None
    return Settings(_env_file=env_file, **overrides)  # type: ignore[call-arg]
