# ADR-0001: Use the official MCP Python SDK (`MCPServer`), not standalone FastMCP

- **Status:** Accepted
- **Date:** 2026-12-19

## Context

The server must expose document-intelligence capabilities to MCP clients: the Intelligent-Document-Search (IDS) LangGraph orchestrator, MCP Inspector, IDEs and other agents. Two server libraries were evaluated:

- the official `mcp` SDK 2.x, in which the former FastMCP API was renamed `mcp.server.mcpserver.MCPServer` (importing `mcp.server.fastmcp` raises an error in 2.x);
- standalone FastMCP (Prefect, 3.x), which adds composition/mounting, proxying, tool transforms and many auth providers on top of the SDK.

Everything this project needs is in the SDK: decorators, lifespan, middleware, OpenTelemetry spans, `TokenVerifier`-based resource-server auth, stateless streamable HTTP (protocol revision 2026-07-28), Host/Origin checks and an in-process `Client(server)` for tests.

## Decision

Depend on `mcp>=2.4,<3` and build on `MCPServer`. Pin the major version, because SDK majors break APIs.

## Consequences

- One less framework layer, which has itself had breaking majors.
- Clients interoperate over the protocol, not the server library, so LangChain's FastMCP-based client still works over stdio or HTTP.
- We write a little glue ourselves (domain registry, scope middleware later).
- LangChain-side in-process tests (`MCPAdapter(server)`) need a FastMCP instance, so those tests use localhost HTTP instead.

## Reconsider when

- We need to mount or proxy several MCP servers behind one endpoint.
- We need runtime tool transforms or namespacing.
- We need turnkey OAuth providers that the SDK does not offer.
