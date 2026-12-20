# Architecture

Document-Intelligence-MCP is an independent capability server. It exposes read-mostly, agent-facing document-intelligence capabilities over MCP to the Intelligent-Document-Search (IDS) orchestrator and to other MCP clients. IDS keeps orchestration, ingestion, writes and schema ownership.

## System context

```mermaid
flowchart LR
  subgraph IDS["Intelligent-Document-Search (existing repo)"]
    UI[Web UI] --> API[FastAPI]
    API --> LG[LangGraph orchestrator<br/>routing, memory, HITL]
    API --> ING[Celery ingestion pipeline<br/>OCR→chunk→embed→classify→store]
    ING --> PG[(PostgreSQL + pgvector<br/>owner: IDS, Alembic)]
    LG -->|MCP client| MCPGW
  end

  subgraph DIMCP["Document-Intelligence-MCP (this repo)"]
    MCPGW[Streamable HTTP / stdio<br/>MCPServer] --> MW[Auth + middleware<br/>scopes, logging, OTel]
    MW --> T[Tool / resource adapters]
    T --> S[Application services]
    S --> D[Domain: models, RRF, chunking, policies]
    S --> INF[Infrastructure adapters]
    INF -->|read-only role, views| PG
    INF --> M[Local models: RapidOCR,<br/>SetFit, embedder, reranker, BERTopic]
  end

  OTHER[Other MCP clients<br/>Claude, IDE, MCP Inspector] -.-> MCPGW
```

## Dependency direction

```mermaid
flowchart TB
  app[app.py / lifespan.py<br/>composition root] --> mcp_api
  app --> infra
  mcp_api[mcp_api/ adapters] --> services
  mcp_api --> schemas
  services --> domain
  schemas --> domain
  infra[infrastructure/] -->|implements ports| domain
```

Arrows point inward. `import-linter` enforces these contracts in CI (see `[tool.importlinter]` in `pyproject.toml`):

| Rule | Why |
|---|---|
| `mcp_api` → `services` → `domain` is a strict layering | Lower layers never import upper ones |
| `domain` may not import `mcp`, `mcp_types`, `sqlalchemy`, `starlette`, `langchain`, `langgraph` or `infrastructure` | Domain is pure: types, policies and algorithms, no I/O |
| `services` may not import `mcp`, `mcp_types`, `langchain` or `langgraph` | Use cases must not depend on a protocol or agent framework |
| `infrastructure` may not import `mcp_api` | Adapters don't know how they are exposed |

## Package responsibilities

| Path | Responsibility | Must not |
|---|---|---|
| `app.py` | Composition root: `create_server(settings)` builds the container, server, tool domains and health routes | Hold business logic |
| `lifespan.py`, `container.py` | Open and close long-lived resources, and drive readiness. `AppContainer` holds them, typed | Load models for disabled domains |
| `config.py` | Typed `DIMCP_*` settings, validated at startup | Be read anywhere except the entry point |
| `mcp_api/` | Translate MCP ⇄ services. `registry.py` maps domain names to `register(server)` functions | Run SQL, load models or hold rules |
| `mcp_api/context.py` | The only place that reads `ctx.request_context.lifespan_context` | — |
| `schemas/` | Agent-facing Pydantic contracts. Docstrings and field descriptions are published to agents | Import infrastructure |
| `services/` | Use cases: enforce access scope, call ports, apply limits | Import MCP or LangChain |
| `domain/` | Pure types, policies, algorithms | Do I/O |
| `infrastructure/` | Postgres views, model runtimes, file parsing | Know about MCP |
| `observability/` | Logging (stderr only) and, later, tracing | Log secrets |

## Conventions

- **No `print()`.** Under stdio, stdout is the JSON-RPC stream. Ruff rule `T20` enforces this.
- **No global singletons.** `create_server()` is called once per process or per test.
- **Explicit registration.** Adding a tool domain means adding one line to `mcp_api/registry.py`. There is no auto-discovery.
- **Lifespan scope.** The lifespan runs once per process under stdio and once per HTTP app under streamable HTTP, not per request.
- **Health routes** (`/healthz`, `/readyz`) bypass MCP auth and return only a status string.
- **Contract snapshot.** `tests/contract/snapshots/tools.json` is the agent-facing API. Diffs must be deliberate and noted in the PR.

## Decisions

See [`adr/`](adr/): 0001 official SDK, 0002 read-only DB views, 0003 identity propagation, 0004 [which IDS tools migrate and how](adr/0004-ids-tool-migration.md).
