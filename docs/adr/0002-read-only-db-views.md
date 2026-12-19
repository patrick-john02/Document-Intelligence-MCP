# ADR-0002: Read the IDS database through a read-only role and versioned SQL views

- **Status:** Accepted (implemented in Phase 1)
- **Date:** 2026-12-19

## Context

Documents, chunks and embeddings already live in the IDS PostgreSQL/pgvector database. IDS owns the schema, its Alembic migrations, ingestion (OCR → chunk → embed → classify → store) and all writes. This server needs to search and read that data, but two writers to one schema, or two migration histories, would make the data model impossible to evolve safely.

## Decision

- IDS creates, in **its own** Alembic migrations, a dedicated read-only role and versioned contract views (`v1_documents`, `v1_chunks`, plus an embedding-model metadata row).
- This server connects as that role, may `SELECT` only from the contract views, and never runs DDL or migrations.
- Views carry the access attributes needed to filter by user (see ADR-0003).
- The query embedder must match the ingest model exactly (model ID, revision, normalisation, dimension). This is checked at startup against the metadata row.

## Consequences

- IDS can refactor its base tables freely as long as the views keep their contract. Breaking changes ship as `v2_` views alongside `v1_`.
- This repo has no migrations and no write path, which shrinks its attack surface.
- Any schema change this server needs is a cross-repo change: an IDS migration first, then the code here.
- Statement timeouts and connection limits are set on the role.

## Reconsider when

- This server needs to own data of its own, such as job state or an audit log, in which case it gets a separate schema it owns.
- Read load on the primary justifies a read replica.
