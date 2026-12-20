# Document-Intelligence-MCP

A modular MCP server for AI agents, providing document processing, OCR, classification, metadata extraction, hybrid retrieval, and knowledge discovery tools through standardized Model Context Protocol interfaces.

> **Status: B2 (database infrastructure).** The server runs over stdio and streamable HTTP. Only `get_server_info` is exposed. The optional database domains initialize resources for future tools. See [`docs/architecture.md`](docs/architecture.md) and [`docs/tools.md`](docs/tools.md).

## Requirements

- Python 3.13
- [uv](https://docs.astral.sh/uv/)
- Node.js, only if you want to use MCP Inspector

## Install

```sh
uv sync --all-groups
cp .env.example .env   # optional, read only when DIMCP_ENVIRONMENT=dev
```

## Run over stdio

stdio is for local development and agents that launch the server as a child process. It has no authentication.

```sh
uv run docintel-mcp
```

Inspect it interactively with [MCP Inspector](https://github.com/modelcontextprotocol/inspector):

```sh
npx @modelcontextprotocol/inspector uv run docintel-mcp
```

## Run over HTTP

```sh
uv run docintel-mcp --transport http --port 8000
curl http://127.0.0.1:8000/healthz   # {"status":"ok"}
curl http://127.0.0.1:8000/readyz    # {"status":"ready"}
```

The MCP endpoint is `http://127.0.0.1:8000/mcp`, using stateless streamable HTTP. Requests with an unexpected `Host` header are rejected. When you bind to `0.0.0.0` or run with `DIMCP_ENVIRONMENT=prod`, you must set `DIMCP_ALLOWED_HOSTS`. All settings are listed in [`.env.example`](.env.example).

## IDS database startup

The default `DIMCP_ENABLED_DOMAINS=system` opens no database connections.
For database domains, provision the IDS B1 views and dedicated `docintel_mcp_ro`
login in IDS first. This server never creates tables, applies migrations or
changes grants. Use an isolated synthetic database until caller authorization
is available.

| Enabled domains | Required settings and startup checks |
| --- | --- |
| `system,documents` | `DIMCP_DATABASE_URL` and the v1 document versions, chunks and parent chunks views |
| `system,retrieval` or `system,retrieval,documents` | Same plus the embedding views and an exact match between `DIMCP_EMBEDDING_MODEL` and one verified registration |

Inject the reader URL as a secret using `postgresql://` or `postgres://`.
For remote deployments configure verified TLS. The example in [`.env.example`](.env.example)
shows the single JSON setting for a synthetic model. Supply the intended query
model's verified configuration independently. The check includes the collection
name, provider, model ID, revision, dimension, normalization, both prefixes
(including whitespace) and cosine distance. It compares declarations only.
No query embeddings or network calls to model providers are made. If provenance
is unresolved, omit `retrieval` and use `system,documents`.

The lifespan opens one shared pool. `DIMCP_DATABASE_POOL_SIZE` defaults to 4.
Budget across replicas for the IDS role's ten connections. Connection, checkout,
command and shutdown waits use `DIMCP_DATABASE_TIMEOUT_SECONDS` (default 10).
Each new physical connection checks the reader role, read-only setting, effective
privileges, required views and column types. Retrieval also registers pgvector
codecs. A startup failure prevents readiness and closes the pool. Readiness
tracks successful startup and shutdown, without a database probe on each
health request. Restart after model or grant changes.

## Develop

```sh
uv run ruff check && uv run ruff format --check
uv run mypy
uv run lint-imports        # architecture layer contracts
uv run pytest              # unit + contract + integration
```

For live database tests, set `TEST_MCP_DATABASE_URL` to a disposable B1 reader
URL in native PostgreSQL format. For the vector and mismatch tests, set
`TEST_MCP_EMBEDDING_MODEL` to the JSON for its verified synthetic registration.
Run `uv run pytest tests/integration/test_database.py`. These tests use no
administrator credentials and skip when their settings are absent.

The tool contract is snapshot-tested in `tests/contract/snapshots/tools.json`. If you change a tool's name, description, schema or annotations on purpose, regenerate the snapshot and say so in the PR:

```sh
UPDATE_SNAPSHOTS=1 uv run pytest tests/contract
```

## Project layout

```
src/document_intelligence_mcp/
  app.py            composition root: create_server(settings)
  config.py         DIMCP_* settings
  lifespan.py       resource lifecycle and readiness
  container.py      typed AppContainer
  mcp_api/          MCP interface layer (registry, tools)
  schemas/          agent-facing Pydantic contracts
  services/         application use cases
  domain/           pure domain logic
  infrastructure/   DB, model and parsing adapters
  observability/    logging (stderr only)
tests/{unit,contract,integration}/
docs/{architecture.md,tools.md,adr/}
```

## Security

See [SECURITY.md](SECURITY.md). Never commit real documents or secrets.

## License

MIT. See [LICENSE](LICENSE).
