# ADR-0003: Propagate end-user identity as a short-lived signed JWT

- **Status:** Accepted (implemented in Phases 1–2)
- **Date:** 2026-12-19

## Context

Per-user document access control is required. Every search and read must be filtered by what the end user is allowed to see. The LLM controls tool arguments, so any identity or filter passed as an argument can be forged by prompt injection (the confused-deputy problem).

## Decision

- IDS authenticates the user and mints a short-lived token (5–15 min) signed with RS256 and carrying `iss`, `aud=docintel-mcp`, `sub`, `exp`, scopes and access claims (for example roles, department, clearance).
- The orchestrator sends it as `Authorization: Bearer` on each MCP HTTP request. This server holds only the public key or JWKS.
- A `TokenVerifier` validates the signature, `iss`, `aud`, `exp` and scopes, then builds a `Principal`.
- **Tool level:** scopes such as `documents:read` are checked before a tool runs.
- **Data level:** every repository method requires an `AccessScope` built from the verified `Principal`, so a query without one cannot be written ("secure by construction").
- Identity, user IDs and access filters are **never** tool arguments.
- The stdio transport has no auth: the parent process is trusted, which is for development and local agents only.

## Consequences

- A revoked permission stays effective until the token expires. The token lifetime is the maximum stale-access window.
- The LangChain MCP client must send a per-request bearer token. This is a Phase 2 spike.
- Health routes skip auth, so they must never return sensitive data.

## Reconsider when

- An OIDC identity provider (for example Keycloak) is available, so the design can move to token exchange (RFC 8693).
- Audit requirements need a shorter stale-access window than the token lifetime allows, so the design adds Postgres row-level security or per-request permission checks.
