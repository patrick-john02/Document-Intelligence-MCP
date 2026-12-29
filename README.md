# Document-Intelligence-MCP

A modular MCP server for AI agents, providing document processing, OCR, classification, metadata extraction, hybrid retrieval, and knowledge discovery tools through standardized Model Context Protocol interfaces.

The default server exposes `get_server_info`. Five optional [document and search tools](docs/tools.md) and an opt-in [archive page reader](docs/archive-pages.md) run over authenticated stateless HTTP.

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
npx @modelcontextprotocol/inspector
npx @modelcontextprotocol/inspector uv run docintel-mcp
http://localhost:6274
```


## Run over HTTP

```sh
uv run docintel-mcp --transport http --port 8001
# Run these checks in a second terminal
curl http://127.0.0.1:8001/healthz   # {"status":"ok"}
curl http://127.0.0.1:8001/readyz    # {"status":"ready"}
```

The MCP endpoint is `http://127.0.0.1:8001/mcp`, using stateless streamable HTTP. Requests with an unexpected `Host` header are rejected. When you bind to `0.0.0.0` or run with `DIMCP_ENVIRONMENT=prod`, you must set `DIMCP_ALLOWED_HOSTS`. All settings are listed in [`.env.example`](.env.example).

### Port already in use (WinError 10048)

Uvicorn opens the listening socket after application startup. If binding fails,
check which process owns the port. In PowerShell, run `netstat -ano -p tcp | Select-String ':8001\s'`
and look for the PID on the `LISTENING` row. If your DocIntel server is already
running and `/readyz` returns `ready`, use the existing endpoint. To restart it,
press Ctrl+C in its original terminal before launching it again.

For a second instance, choose a free port with `uv run docintel-mcp --transport http --port 8002`
and point the client to `http://127.0.0.1:8002/mcp`.

## IDS database startup

The default `DIMCP_ENABLED_DOMAINS=system` opens no database connections.
For database domains, provision the IDS B1 views and dedicated `docintel_mcp_ro`
login in IDS first. This server never creates tables, applies migrations or
changes grants. In development and test environments, database domains
without a verification key run startup checks only. Production deployments
with database domains enabled require a JWT public key and fail startup
if the key path is missing. To register the tools, use stateless HTTP and set
`DIMCP_JWT_PUBLIC_KEY_FILE` to the PEM public key corresponding to the IDS
signing key. Set `DIMCP_JWT_ISSUER` to the IDS issuer (default `ids`).
Only IDS needs the private key. Each chat document or retrieval call requires an RS256 bearer
token for `docintel-mcp` with `documents:read:v2`, a numeric user ID as subject, `document_grants`, issuance and expiry
times at most ten minutes apart, and resolved `clearance_levels`. An omitted
`target_doc_ids` permits any cleared document. An empty list permits none.

| Enabled domains | Required settings and startup checks |
| --- | --- |
| `system,archive_pages` | Same database requirements as documents plus `v1_archive_pages` and a dedicated `archive:pages` token for each call |
| `system,documents` | `DIMCP_DATABASE_URL` and the v1 document versions, chunks and parent chunks views |
| `system,retrieval` or `system,retrieval,documents` | Same plus the embedding views and an exact match between `DIMCP_EMBEDDING_MODEL` and one verified registration |

Inject the reader URL as a secret using `postgresql://` or `postgres://`.
For remote deployments configure verified TLS. The example in [`.env.example`](.env.example)
shows the single JSON setting for a synthetic model. Supply the intended query
model's verified configuration independently. The check includes the collection
name, provider, model ID, revision, dimension, normalization, both prefixes
(including whitespace) and cosine distance. It compares declarations only.
Startup makes no inference calls. If provenance is unresolved, omit
`retrieval` and use `system,documents`. Pin the model served by Ollama to
the registered revision. Set `DIMCP_RERANKER_PROVIDER` to `ollama` or
`disabled` to match IDS. Selecting `cloudflare` for either model requires
explicit credentials and permission to send queries or excerpts off-site.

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
