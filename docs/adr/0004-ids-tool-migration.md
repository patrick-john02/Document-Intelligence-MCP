# ADR-0004: Which IDS agent tools move to this server, and how

- **Status:** Accepted (wave 1 implemented in Phases 1–2)
- **Date:** 2026-12-20
- **Extends:** ADR-0002 (read-only views), ADR-0003 (identity as a signed JWT)
- **Amended by:** [ADR-0005](0005-document-ownership.md) (ownership, `document_grants` and the scope in rule 2)

## Follow-up on 2026-12-22

The current IDS ingestion chain schedules archive review after indexing. The [opt-in page reader](../archive-pages.md)
adds a remote backend for the local `read_pages` wrapper. This narrows the original stay-in-IDS decision
for one operation only. The dossier, agent and other five wrappers stay local. The separate
`archive:pages` token binds one indexed version and cannot be used for chat retrieval.
Pre-index workflows remain local. No production cutover is implied.

## Context

The Intelligent-Document-Search (IDS) agents use LangChain `@tool`s from IDS's `tools/` package. They run inside the LangGraph process and read access control from request-scoped `ContextVar`s:

| ContextVar (IDS) | Set by | Meaning |
|---|---|---|
| `current_allowed_clearance` | `api/views/chat_view.py`, archiving runner | Clearance levels the user may read |
| `current_target_doc_ids` | `api/views/chat_view.py` | Documents the user @-targeted in this chat request. Content tools may read only these |
| `current_archive_version_id` | archiving runner | The single document version the archiving agent works on |

The architecture plan proposed a strangler-fig migration but did not inventory the real tools. This ADR records the inventory, what moves and what stays, and the rules that keep behaviour and access control identical across the boundary.

## Decision

### 1. Inventory

| IDS tool | IDS location | Decision |
|---|---|---|
| `search_documents` | `tools/documents/search.py` | **Move, wave 1** |
| `find_documents` | `tools/researcher/search.py` | **Move, wave 1** |
| `lookup_reference` | `tools/researcher/search.py` | **Move, wave 1** |
| `fetch_document_content` | `tools/documents/search.py` | **Move, wave 1.** Reads chunks only. IDS's fallback to the stored file on disk is dropped, because this server cannot read the IDS filesystem |
| `fetch_parent_context` | `tools/documents/search.py` | **Move, wave 1.** The IDS version has no clearance or @-target check and must be fixed in IDS before the migration |
| `compare_documents` | `tools/analysis/compare.py` | **Stays in IDS.** It fetches both documents through this server's `fetch_document_content`, and IDS's own LLM does the comparison. This server stays LLM-free |
| `detect_duplicates` | `tools/analysis/detect_duplicates.py` | **Stays for now.** Wave 2 candidate `find_duplicates(document_id)`. The archiving pipeline shares its checks, so it moves once, together with them |
| `get_document_overview`, `get_classification`, `read_pages`, `list_document_types`, `find_similar_archived`, `check_duplicates` | `tools/archiving/archive_tools.py` | **Stay in IDS.** They belong to the ingestion workflow, often run before a document is `indexed`, and depend on `current_archive_version_id` |
| `find_records`, `count_records`, `get_record_details`, `list_record_categories` | `tools/records/lookup.py` | **Stay in IDS.** They query IDS business data (categories, shelves, divisions) and uploader names (PII) |
| `archive_activity_summary`, `review_queue_status`, `list_attention_items` | `tools/reporting/reporting_tools.py` | **Stay in IDS.** They query IDS workflow state (review queues, proposals) |
| `ask_researcher`, `ask_doc_analyst`, `ask_records`, `ask_reporter` | `agents/supervisor_tools.py` | **Stay in IDS.** These are orchestration |

Wave 1 is the researcher agent's whole toolset plus the doc-analysis agent's two fetch tools.

### 2. Rules for migrated tools

1. **Same names and argument schemas** as in IDS during the parity period. Agent prompts and tool descriptions refer to tools by name (for example "use `lookup_reference` for an exact reference number"). Renames, if any, come after cutover as a deliberate contract change.
2. **ContextVars become verified JWT claims** (ADR-0003). IDS mints the token per chat request with:
   - `clearance_levels`: resolved by IDS. IDS stays the authority, and this server does not re-derive them from user records.
   - `target_doc_ids`: the @-targets, or absent. This is a claim and never a tool argument, so the LLM cannot widen it.
   - `sub`, `iss`, `aud=docintel-mcp`, `exp` (at most 10 minutes) and the scope `documents:read`.

   `domain/access.py` holds `AccessScope(clearance_levels, target_doc_ids)`. Every repository method requires one. `scope_to_targets` and the pre-retrieval "authorized version IDs" step are ported unchanged.
3. **Structured output plus identical text.** Each tool returns a Pydantic model with the results and a `sources` list (document ID, version ID, file name, page, chunk ID, score) as `structured_content`. The text content is rendered by a port of the IDS formatter, so the model sees the same text as before. IDS maps `structured_content.sources` to the LangChain `ToolMessage.artifact` list its UI already reads.
4. **Error semantics are preserved:**
   - When both dense and lexical retrieval fail, the tool returns IDS's "search is temporarily unavailable, do NOT say the document does not exist" message, not an empty result.
   - When one half fails, the tool returns degraded results and logs a warning.
   - "Not found" and "not allowed" return the same answer, so the tool never reveals that a document exists.
   - Output caps (search ~6,000 characters, parent section ~3,000, document ~6,000) and the unverified-OCR warning are kept.
5. **No LangChain in this server.**
   - IDS's `langchain_postgres.PGVector` becomes raw SQL using pgvector cosine distance (`<=>`, the PGVector default) on a view over `langchain_pg_embedding`.
   - The embedder and reranker are small `httpx` adapters for the providers IDS uses (Cloudflare Workers AI, or Ollama with nomic's `search_query: ` prefix).
   - Provider, model and dimension must match IDS's ingest configuration, and this is checked at startup (ADR-0002).
6. **Pure logic is copied with its tests, then deleted from IDS at cutover.** That covers reciprocal rank fusion, doc-type normalisation and aliases, reference-code extraction and patterns, snippet and header formatting, and the `DOC_TYPES` list. A contract test pins `DOC_TYPES`, so drift from IDS is caught.
7. **IDS rolls out behind a flag**, `TOOLS_SOURCE=local|mcp`, which can be set per agent. Rollback is flipping it back.

### 3. Contract views IDS must provide (wave 1)

These are created in an IDS Alembic migration and are read-only to the `docintel_mcp_ro` role:

- `v1_document_versions`: version and document identity, title, file name, department/order, series year, doc type, clearance level, current/indexed/deleted flags, OCR verification flags, version number
- `v1_chunks`: chunk text, `search_vector`, page, chunk index, parent chunk ID, metadata
- `v1_chunk_embeddings`: embedding and text from `langchain_pg_embedding`, with the `cmetadata` fields this server filters on cast to typed columns
- `v1_parent_chunks`: parent sections
- `v1_embedding_model`: provider, model ID, dimension

### 4. Order of work

1. IDS: fix `fetch_parent_context` access control and delete dead tool stubs (independent of this server).
2. IDS: contract views and the read-only role.
3. This server: `retrieval` and `documents` domains, JWT verifier and scope check, contract snapshot.
4. IDS: MCP client adapter, per-request token minting and the flag. A spike runs first to confirm per-request bearer headers, tool-name prefixing and how `structured_content` reaches the artifact.
5. Parity eval in `evals/retrieval/`: at least 30 golden queries, including reference codes and @-targeted queries. Targets are top-5 overlap ≥ 0.8, identical citations and p95 latency recorded. Then shadow mode, then cutover agent by agent, then delete the legacy code from IDS.

## Consequences

- The researcher agent's tools run outside the LangGraph process. A request gains a network hop and a token mint, and the parity eval measures that latency.
- Two copies of the retrieval logic exist until cutover. The parity eval is what keeps them aligned, and IDS's copy is deleted after cutover.
- The @-target restriction is enforced in this server from a claim, so IDS must mint a new token whenever the targets change. That means at least one token per chat request.
- `tools/access/permissions.py` stays in IDS because IDS's API views use it. This server has its own `AccessScope`, and the two must agree on clearance ordering, which the token makes explicit.
- Documents whose text exists only as a file on disk, with no chunks, become unreadable through `fetch_document_content`. The parity eval reports how many there are.
- Records, reporting and archiving tools stay as local LangChain tools. IDS agents use local and MCP tools side by side.

## Reconsider when

- Another client (not IDS) needs records or reporting queries. Then they move as a `records` domain backed by their own views.
- The archiving pipeline is rebuilt so that duplicate detection runs after indexing. Then `find_duplicates` and the archiving checks move together.
- A tool needs LLM reasoning that cannot stay in the client. Prefer MCP sampling over giving this server its own LLM credentials.
