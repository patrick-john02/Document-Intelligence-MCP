# Document-Intelligence-MCP

A modular MCP server for AI agents, providing document processing, OCR, classification, metadata extraction, hybrid retrieval, and knowledge discovery tools through standardized Model Context Protocol interfaces.

> **Status: Phase 0 (foundation).** The server runs over stdio and streamable HTTP and exposes one diagnostic tool, `get_server_info`. Retrieval and the other domains arrive in later phases. See [`docs/architecture.md`](docs/architecture.md) and [`docs/tools.md`](docs/tools.md).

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

## Develop

```sh
uv run ruff check && uv run ruff format --check
uv run mypy
uv run lint-imports        # architecture layer contracts
uv run pytest              # unit + contract + integration
```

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
